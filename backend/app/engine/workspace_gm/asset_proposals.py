"""Facade dispatching World, Character, and Persona proposals and atomic applies."""

from __future__ import annotations

from typing import Any

from app.db.repository import CantinaRepository
from app.engine.workspace_gm.character_proposals import (
    apply_character_proposal,
    build_character_proposal,
)
from app.engine.workspace_gm.persona_proposals import (
    apply_persona_proposal,
    build_persona_proposal,
)
from app.engine.workspace_gm.proposals_common import ProposalValidationError
from app.engine.workspace_gm.world_cast_create_proposals import apply_world_cast_create_proposal
from app.engine.workspace_gm.world_proposals import (
    apply_world_proposal,
    build_world_proposal,
)
from app.schemas.auth import UserProfile
from app.schemas.workspace_gm import (
    WorkspaceGmChangeItem,
    WorkspaceGmProposal,
    WorkspaceGmSourceRef,
)


def build_asset_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    *,
    kind: str,
    id_or_name: str,
    summary: str,
    patches: list[dict[str, Any]],
    world_id: str | None = None,
) -> tuple[WorkspaceGmProposal, WorkspaceGmSourceRef]:
    """Validate and build a Batched Checklist Proposal for a saved World, Character, or Persona."""
    norm_kind = kind.strip().lower()
    if norm_kind == "world":
        return build_world_proposal(repo, user, id_or_name=id_or_name, summary=summary, patches=patches)
    if norm_kind == "character":
        return build_character_proposal(
            repo, user, id_or_name=id_or_name, summary=summary, patches=patches, world_id=world_id
        )
    if norm_kind == "persona":
        return build_persona_proposal(repo, user, id_or_name=id_or_name, summary=summary, patches=patches)
    raise ProposalValidationError("Asset kind must be 'world', 'character', or 'persona'.")


async def apply_asset_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    proposal: WorkspaceGmProposal,
    *,
    selected_items: list[WorkspaceGmChangeItem],
    edited_values: dict[str, Any],
) -> tuple[bool, str, dict[str, Any]]:
    """Atomically apply selected proposal changes to the target World, Character, or Persona."""
    if proposal.target_kind == "world":
        return await apply_world_proposal(
            repo, user, proposal, selected_items=selected_items, edited_values=edited_values
        )
    if proposal.target_kind == "character":
        if proposal.operation == "create":
            return await apply_world_cast_create_proposal(
                repo, user, proposal, selected_items=selected_items, edited_values=edited_values
            )
        return await apply_character_proposal(
            repo, user, proposal, selected_items=selected_items, edited_values=edited_values
        )
    if proposal.target_kind == "persona":
        return apply_persona_proposal(
            repo, user, proposal, selected_items=selected_items, edited_values=edited_values
        )
    raise ProposalValidationError("Unsupported asset proposal target.")
