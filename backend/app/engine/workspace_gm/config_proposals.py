"""Unified facade dispatching user and admin configuration proposals and atomic applies."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.config import AppSettings, persist_settings
from app.db.repository import CantinaRepository
from app.engine.workspace_gm.config_proposal_admin import (
    ADMIN_WRITABLE_SECTIONS,
    apply_admin_config_proposal,
    build_admin_config_proposal,
)
from app.engine.workspace_gm.config_proposal_user import (
    apply_user_config_proposal,
    build_user_config_proposal,
)
from app.engine.workspace_gm.config_registry import get_config_section_spec
from app.engine.workspace_gm.proposals_common import (
    ProposalForbiddenError,
    ProposalValidationError,
)
from app.schemas.auth import UserProfile
from app.schemas.workspace_gm import (
    WorkspaceGmChangeItem,
    WorkspaceGmProposal,
    WorkspaceGmSourceRef,
)

USER_WRITABLE_SECTIONS: frozenset[str] = frozenset(
    {"profile_preferences", "user_model_settings"}
)


def build_config_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    *,
    section_id: str,
    summary: str,
    patches: list[dict[str, Any]],
    eff: Any,
    app_settings: AppSettings,
    effective_dispatch_mode: str = "sequential",
    effective_disclosure_mode: str = "llm_intent",
) -> tuple[WorkspaceGmProposal, WorkspaceGmSourceRef]:
    """Validate role & field invariants and build a batched config change proposal."""
    cleaned = str(section_id or "").strip()
    spec = get_config_section_spec(cleaned)
    if spec is None:
        raise ProposalValidationError(f"Unknown configuration section '{cleaned}'.")
    if spec.min_role == "admin" and user.role != "admin":
        raise ProposalForbiddenError(
            "Administrator privileges are required to modify this configuration section."
        )
    if not spec.writable:
        raise ProposalValidationError(
            f"Configuration section '{cleaned}' is read-only and cannot be modified."
        )
    if cleaned in USER_WRITABLE_SECTIONS:
        return build_user_config_proposal(
            repo,
            user,
            section_id=cleaned,
            summary=summary,
            patches=patches,
            eff=eff,
            app_settings=app_settings,
            effective_dispatch_mode=effective_dispatch_mode,
            effective_disclosure_mode=effective_disclosure_mode,
        )
    if cleaned in ADMIN_WRITABLE_SECTIONS:
        return build_admin_config_proposal(
            repo,
            user,
            section_id=cleaned,
            summary=summary,
            patches=patches,
            app_settings=app_settings,
        )
    raise ProposalValidationError(f"Configuration section '{cleaned}' is not writable.")


def apply_config_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    proposal: WorkspaceGmProposal,
    *,
    selected_items: list[WorkspaceGmChangeItem],
    edited_values: dict[str, Any],
    eff: Any,
    app_settings: AppSettings,
    effective_dispatch_mode: str = "sequential",
    effective_disclosure_mode: str = "llm_intent",
    persist_fn: Callable[[AppSettings], None] = persist_settings,
) -> tuple[bool, str, dict[str, Any]]:
    """Atomically validate RBAC + optimistic concurrency + apply selected config changes."""
    cleaned = str(proposal.target_id or "").strip()
    if cleaned in USER_WRITABLE_SECTIONS:
        return apply_user_config_proposal(
            repo,
            user,
            proposal,
            selected_items=selected_items,
            edited_values=edited_values,
            eff=eff,
            app_settings=app_settings,
            effective_dispatch_mode=effective_dispatch_mode,
            effective_disclosure_mode=effective_disclosure_mode,
        )
    if cleaned in ADMIN_WRITABLE_SECTIONS:
        return apply_admin_config_proposal(
            repo,
            user,
            proposal,
            selected_items=selected_items,
            edited_values=edited_values,
            app_settings=app_settings,
            persist_fn=persist_fn,
        )
    raise ProposalValidationError("Unsupported configuration proposal target.")
