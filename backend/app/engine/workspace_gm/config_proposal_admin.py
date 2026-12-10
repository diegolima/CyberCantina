"""Admin global configuration proposal builder and atomic applier."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException
from pydantic import ValidationError

from app.config import MAX_ROUTING_RULES, AppSettings, persist_settings
from app.db.repository import CantinaRepository
from app.engine.workspace_gm.config_proposal_common import (
    ADMIN_CHLOROMANCER_SPECS,
    ADMIN_GM_SPECS,
    ADMIN_MEMORY_SPECS,
    ADMIN_SERVER_POLICY_SPECS,
    PROFILE_SUBFIELD_SPECS,
    ScalarFieldSpec,
    compute_admin_section_snapshot_hash,
    parse_patch_entry,
    strip_secret_profile_dict,
    validate_provider_model_pair,
    validate_scalar_value,
)
from app.engine.workspace_gm.config_proposal_routing import (
    apply_routing_change,
    build_routing_change_item,
)
from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalForbiddenError,
    ProposalValidationError,
    merge_inline_edited_value,
)
from app.providers.settings_service import (
    apply_settings,
    reconcile_single_user_behavior_after_admin_save,
)
from app.schemas.auth import UserProfile
from app.schemas.workspace_gm import (
    MAX_CHANGES_PER_PROPOSAL,
    WorkspaceGmChangeItem,
    WorkspaceGmProposal,
    WorkspaceGmSourceRef,
)

ADMIN_WRITABLE_SECTIONS: frozenset[str] = frozenset(
    {
        "global_models",
        "gm_settings",
        "memory_config",
        "model_routing",
        "server_policies",
        "chloromancer_settings",
    }
)

_SECTION_LABELS: dict[str, str] = {
    "global_models": "Global Models & Chapter Defaults",
    "gm_settings": "Global Neuromancer Defaults",
    "memory_config": "Global Memory Tier Defaults",
    "model_routing": "Situational Model Routing",
    "server_policies": "Server Access & Upload Policies",
    "chloromancer_settings": "Chloromancer Housekeeping Schedule",
}

_ADMIN_CHAPTER_SPECS: dict[str, ScalarFieldSpec] = {
    "chapter_max_tokens": ScalarFieldSpec(
        "Chapter Max Tokens", "number", min_value=512, max_value=16384, is_int=True
    ),
    "chapter_context_size": ScalarFieldSpec(
        "Chapter Context Size",
        "number",
        min_value=4096,
        max_value=131072,
        nullable=True,
        is_int=True,
    ),
    "chapter_temperature": ScalarFieldSpec(
        "Chapter Temperature", "number", min_value=0.0, max_value=2.0
    ),
}

_ADMIN_PROFILE_ROLES = ("actor_profile", "clerk_profile", "chapter_actor_profile")


def _require_admin(user: UserProfile) -> None:
    if user.role != "admin":
        raise ProposalForbiddenError(
            "Administrator privileges are required to propose or apply server configuration changes."
        )


def _build_scalar_section_changes(
    *,
    patches: list[dict[str, Any]],
    specs: dict[str, ScalarFieldSpec],
    source_obj: Any,
    section_id: str,
) -> list[WorkspaceGmChangeItem]:
    changes: list[WorkspaceGmChangeItem] = []
    for patch in patches:
        field_path, op, raw_val, _target_id, rationale = parse_patch_entry(patch)
        if op != "set" or field_path not in specs:
            raise ProposalValidationError(
                f"Field '{field_path}' is not writable inside '{section_id}'."
            )
        spec = specs[field_path]
        clean_val = validate_scalar_value(spec, raw_val, field_label=spec.label)
        changes.append(
            WorkspaceGmChangeItem(
                change_id=f"chg_{uuid.uuid4().hex[:8]}",
                field_path=field_path,
                op="set",
                label=spec.label,
                value_kind=spec.value_kind,
                before=getattr(source_obj, field_path, None),
                after=clean_val,
                editable_inline=spec.editable_inline,
                allowed_values=list(spec.allowed_values) if spec.allowed_values else None,
                min_value=spec.min_value,
                max_value=spec.max_value,
                nullable=spec.nullable,
                rationale=rationale,
            )
        )
    return changes


def _build_global_models_changes(
    *,
    patches: list[dict[str, Any]],
    app_settings: AppSettings,
    repo: CantinaRepository,
) -> list[WorkspaceGmChangeItem]:
    changes: list[WorkspaceGmChangeItem] = []
    for patch in patches:
        field_path, op, raw_val, _target_id, rationale = parse_patch_entry(patch)
        if op != "set":
            raise ProposalValidationError(f"Field '{field_path}' only supports 'set'.")
        if field_path == "clerk_mirrors_actor":
            val = validate_scalar_value(
                ScalarFieldSpec("Clerk Mirrors Actor", "boolean"),
                raw_val,
                field_label="Clerk Mirrors Actor",
            )
            changes.append(
                WorkspaceGmChangeItem(
                    change_id=f"chg_{uuid.uuid4().hex[:8]}",
                    field_path=field_path,
                    op="set",
                    label="Clerk Mirrors Actor",
                    value_kind="boolean",
                    before=bool(app_settings.clerk_mirrors_actor),
                    after=val,
                    editable_inline=False,
                    rationale=rationale,
                )
            )
            continue
        if field_path in _ADMIN_CHAPTER_SPECS:
            spec = _ADMIN_CHAPTER_SPECS[field_path]
            val = validate_scalar_value(spec, raw_val, field_label=spec.label)
            changes.append(
                WorkspaceGmChangeItem(
                    change_id=f"chg_{uuid.uuid4().hex[:8]}",
                    field_path=field_path,
                    op="set",
                    label=spec.label,
                    value_kind=spec.value_kind,
                    before=getattr(app_settings, field_path, None),
                    after=val,
                    editable_inline=spec.editable_inline,
                    min_value=spec.min_value,
                    max_value=spec.max_value,
                    nullable=spec.nullable,
                    rationale=rationale,
                )
            )
            continue
        if field_path == "chapter_actor_profile" and raw_val is None:
            changes.append(
                WorkspaceGmChangeItem(
                    change_id=f"chg_{uuid.uuid4().hex[:8]}",
                    field_path=field_path,
                    op="set",
                    label="Chapter Novelization Model",
                    value_kind="object",
                    before=strip_secret_profile_dict(app_settings.chapter_actor_profile),
                    after=None,
                    editable_inline=False,
                    nullable=True,
                    rationale=rationale,
                )
            )
            continue
        parts = field_path.split(".")
        if len(parts) == 2 and parts[0] in _ADMIN_PROFILE_ROLES:
            role_key, sub = parts
            base_prof = getattr(app_settings, role_key, None)
            role_label = role_key.replace("_profile", "").replace("_", " ").title()
            if sub == "provider_model":
                pair = validate_provider_model_pair(
                    raw_val,
                    role=role_key.replace("_profile", ""),
                    user=None,
                    admin_system_only=True,
                    repo=repo,
                )
                before_pair = (
                    {"provider_id": base_prof.provider_id, "model": base_prof.model}
                    if base_prof
                    else None
                )
                changes.append(
                    WorkspaceGmChangeItem(
                        change_id=f"chg_{uuid.uuid4().hex[:8]}",
                        field_path=field_path,
                        op="set",
                        label=f"Global {role_label} Provider & Model",
                        value_kind="object",
                        before=before_pair,
                        after=pair,
                        editable_inline=False,
                        rationale=rationale,
                    )
                )
                continue
            if sub in PROFILE_SUBFIELD_SPECS:
                if base_prof is None and not any(
                    c.field_path == f"{role_key}.provider_model" for c in changes
                ):
                    raise ProposalValidationError(
                        f"Select '{role_key}.provider_model' before customizing '{field_path}'."
                    )
                spec = PROFILE_SUBFIELD_SPECS[sub]
                val = validate_scalar_value(
                    spec, raw_val, field_label=f"Global {role_label} {spec.label}"
                )
                changes.append(
                    WorkspaceGmChangeItem(
                        change_id=f"chg_{uuid.uuid4().hex[:8]}",
                        field_path=field_path,
                        op="set",
                        label=f"Global {role_label} {spec.label}",
                        value_kind=spec.value_kind,
                        before=getattr(base_prof, sub, None) if base_prof else None,
                        after=val,
                        editable_inline=spec.editable_inline,
                        allowed_values=list(spec.allowed_values) if spec.allowed_values else None,
                        min_value=spec.min_value,
                        max_value=spec.max_value,
                        nullable=spec.nullable,
                        rationale=rationale,
                    )
                )
                continue
        raise ProposalValidationError(
            f"Field '{field_path}' is not writable inside 'global_models'."
        )
    return changes


def build_admin_config_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    *,
    section_id: str,
    summary: str,
    patches: list[dict[str, Any]],
    app_settings: AppSettings,
) -> tuple[WorkspaceGmProposal, WorkspaceGmSourceRef]:
    """Validate and stage an admin configuration proposal with role & invariant checks."""
    _require_admin(user)
    if section_id not in ADMIN_WRITABLE_SECTIONS:
        raise ProposalValidationError(f"Configuration section '{section_id}' cannot be modified.")
    if not patches:
        raise ProposalValidationError("Provide at least one configuration patch.")
    if len(patches) > MAX_CHANGES_PER_PROPOSAL:
        raise ProposalValidationError(
            f"A single configuration proposal cannot exceed {MAX_CHANGES_PER_PROPOSAL} changes."
        )
    clean_summary = " ".join(str(summary or "").split()).strip()
    if not clean_summary:
        raise ProposalValidationError("Proposal summary is required.")

    if section_id == "global_models":
        changes = _build_global_models_changes(
            patches=patches, app_settings=app_settings, repo=repo
        )
    elif section_id == "gm_settings":
        changes = _build_scalar_section_changes(
            patches=patches, specs=ADMIN_GM_SPECS, source_obj=app_settings, section_id=section_id
        )
    elif section_id == "memory_config":
        changes = _build_scalar_section_changes(
            patches=patches,
            specs=ADMIN_MEMORY_SPECS,
            source_obj=app_settings.memory_config,
            section_id=section_id,
        )
        wm = app_settings.memory_config.working_memory_turns
        min_wm = app_settings.memory_config.min_working_memory_turns
        for chg in changes:
            if chg.field_path == "working_memory_turns":
                wm = int(chg.after)
            elif chg.field_path == "min_working_memory_turns":
                min_wm = int(chg.after)
        if min_wm > wm:
            raise ProposalValidationError(
                "Minimum working memory turns cannot exceed working memory turns."
            )
    elif section_id == "server_policies":
        changes = _build_scalar_section_changes(
            patches=patches,
            specs=ADMIN_SERVER_POLICY_SPECS,
            source_obj=app_settings,
            section_id=section_id,
        )
        eff_providers = app_settings.allow_user_providers
        eff_overrides = app_settings.allow_user_model_overrides
        for chg in changes:
            if chg.field_path == "allow_user_providers":
                eff_providers = bool(chg.after)
            elif chg.field_path == "allow_user_model_overrides":
                eff_overrides = bool(chg.after)
        if eff_providers and not eff_overrides:
            raise ProposalValidationError(
                "Enabling personal providers (allow_user_providers) requires allow_user_model_overrides to be enabled."
            )
    elif section_id == "chloromancer_settings":
        changes = _build_scalar_section_changes(
            patches=patches,
            specs=ADMIN_CHLOROMANCER_SPECS,
            source_obj=app_settings,
            section_id=section_id,
        )
    else:
        changes = []
        for patch in patches:
            field_path, op, raw_val, target_id, rationale = parse_patch_entry(patch)
            changes.append(
                build_routing_change_item(
                    field_path=field_path,
                    op=op,
                    raw_val=raw_val,
                    target_id=target_id,
                    rationale=rationale,
                    repo=repo,
                    user=None,
                    admin_system_only=True,
                    fallback_classifier=app_settings.clerk_profile,
                    app_settings=app_settings,
                    routing=app_settings.model_routing,
                )
            )
        added_rules = sum(
            1 for c in changes if c.field_path == "model_routing.rules" and c.op == "add_item"
        )
        removed_rules = sum(
            1 for c in changes if c.field_path == "model_routing.rules" and c.op == "remove_item"
        )
        if len(app_settings.model_routing.rules) + added_rules - removed_rules > MAX_ROUTING_RULES:
            raise ProposalValidationError(
                f"Situational routing cannot exceed {MAX_ROUTING_RULES} rules."
            )

    label = _SECTION_LABELS[section_id]
    snap_hash = compute_admin_section_snapshot_hash(section_id, app_settings)
    prop = WorkspaceGmProposal(
        proposal_id=f"prop_{uuid.uuid4().hex[:10]}",
        domain="config",
        target_kind="settings_section",
        operation="update",
        target_id=section_id,
        target_label=label,
        summary=clean_summary[:500],
        base_snapshot_hash=snap_hash,
        base_version=int(app_settings.settings_revision),
        changes=changes,
    )
    return prop, WorkspaceGmSourceRef(kind="settings_section", id=section_id, label=label)


def _apply_global_model_change(
    merged: AppSettings,
    *,
    chg: WorkspaceGmChangeItem,
    eff_val: Any,
    repo: CantinaRepository,
) -> None:
    if chg.field_path == "clerk_mirrors_actor":
        merged.clerk_mirrors_actor = validate_scalar_value(
            ScalarFieldSpec("Clerk Mirrors Actor", "boolean"),
            eff_val,
            field_label="Clerk Mirrors Actor",
        )
        return
    if chg.field_path in _ADMIN_CHAPTER_SPECS:
        spec = _ADMIN_CHAPTER_SPECS[chg.field_path]
        setattr(merged, chg.field_path, validate_scalar_value(spec, eff_val, field_label=spec.label))
        return
    if chg.field_path == "chapter_actor_profile" and eff_val is None:
        merged.chapter_actor_profile = None
        return
    parts = chg.field_path.split(".")
    if len(parts) != 2 or parts[0] not in _ADMIN_PROFILE_ROLES:
        raise ProposalValidationError(f"Unsupported global_models field '{chg.field_path}'.")
    role_key, sub = parts
    if sub == "provider_model":
        pair = validate_provider_model_pair(
            eff_val,
            role=role_key.replace("_profile", ""),
            user=None,
            admin_system_only=True,
            repo=repo,
        )
        prof = getattr(merged, role_key, None) or merged.actor_profile.model_copy(deep=True)
        setattr(merged, role_key, prof.model_copy(update=pair))
        return
    if sub in PROFILE_SUBFIELD_SPECS:
        spec = PROFILE_SUBFIELD_SPECS[sub]
        prof = getattr(merged, role_key, None)
        if prof is None:
            raise ProposalValidationError(
                f"Apply '{role_key}.provider_model' before customizing '{chg.field_path}'."
            )
        val = validate_scalar_value(spec, eff_val, field_label=spec.label)
        setattr(merged, role_key, prof.model_copy(update={sub: val}))
        return
    raise ProposalValidationError(f"Unsupported global_models field '{chg.field_path}'.")


def apply_admin_config_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    proposal: WorkspaceGmProposal,
    *,
    selected_items: list[WorkspaceGmChangeItem],
    edited_values: dict[str, Any],
    app_settings: AppSettings,
    persist_fn: Callable[[AppSettings], None] = persist_settings,
) -> tuple[bool, str, dict[str, Any]]:
    """Re-verify admin RBAC + exact revision CAS and persist via `apply_settings`."""
    _require_admin(user)
    section_id = proposal.target_id or ""
    if section_id not in ADMIN_WRITABLE_SECTIONS:
        raise ProposalValidationError("Unsupported admin configuration section.")

    if proposal.base_version is None or int(app_settings.settings_revision) != int(proposal.base_version):
        raise ProposalConflictError(
            "Global server settings changed since this proposal was staged. Ask Neuromancer to inspect again before applying."
        )
    current_hash = compute_admin_section_snapshot_hash(section_id, app_settings)
    if proposal.base_snapshot_hash and current_hash != proposal.base_snapshot_hash:
        raise ProposalConflictError(
            "Global settings section modified concurrently. Ask Neuromancer to re-check before applying."
        )

    merged = app_settings.model_copy(deep=True)
    for chg in selected_items:
        eff_val = merge_inline_edited_value(chg, edited_values)
        if section_id == "gm_settings":
            spec = ADMIN_GM_SPECS.get(chg.field_path)
            if spec is None:
                raise ProposalValidationError(f"Field '{chg.field_path}' is not writable.")
            setattr(merged, chg.field_path, validate_scalar_value(spec, eff_val, field_label=spec.label))
        elif section_id == "memory_config":
            spec = ADMIN_MEMORY_SPECS.get(chg.field_path)
            if spec is None:
                raise ProposalValidationError(f"Field '{chg.field_path}' is not writable.")
            setattr(
                merged.memory_config,
                chg.field_path,
                validate_scalar_value(spec, eff_val, field_label=spec.label),
            )
        elif section_id == "server_policies":
            spec = ADMIN_SERVER_POLICY_SPECS.get(chg.field_path)
            if spec is None:
                raise ProposalValidationError(f"Field '{chg.field_path}' is not writable.")
            setattr(merged, chg.field_path, validate_scalar_value(spec, eff_val, field_label=spec.label))
        elif section_id == "chloromancer_settings":
            spec = ADMIN_CHLOROMANCER_SPECS.get(chg.field_path)
            if spec is None:
                raise ProposalValidationError(f"Field '{chg.field_path}' is not writable.")
            setattr(merged, chg.field_path, validate_scalar_value(spec, eff_val, field_label=spec.label))
        elif section_id == "global_models":
            _apply_global_model_change(merged, chg=chg, eff_val=eff_val, repo=repo)
        elif section_id == "model_routing":
            apply_routing_change(
                merged.model_routing,
                chg=chg,
                eff_val=eff_val,
                repo=repo,
                user=None,
                admin_system_only=True,
                fallback_classifier=merged.clerk_profile,
                default_actor=merged.actor_profile,
                default_clerk=merged.clerk_profile,
            )

    if merged.memory_config.min_working_memory_turns > merged.memory_config.working_memory_turns:
        raise ProposalValidationError(
            "Minimum working memory turns cannot exceed working memory turns."
        )
    if merged.allow_user_providers and not merged.allow_user_model_overrides:
        raise ProposalValidationError(
            "Enabling personal providers (allow_user_providers) requires allow_user_model_overrides to be enabled."
        )

    try:
        validated = AppSettings.model_validate(merged.model_dump())
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError("Updated server settings failed validation.") from exc

    try:
        res = apply_settings(
            validated,
            repo.providers,
            persist=persist_fn,
            confirm_credential_purge=False,
            strict_revision=True,
        )
    except HTTPException as exc:
        if exc.status_code == 409:
            raise ProposalConflictError(
                "Global server settings were modified concurrently."
            ) from exc
        raise ProposalValidationError("Invalid server configuration values.") from exc

    reconcile_single_user_behavior_after_admin_save(repo, res.previous_settings, res.settings)

    return (
        False,
        section_id,
        {
            "section": section_id,
            "settings_revision": int(res.settings.settings_revision),
        },
    )
