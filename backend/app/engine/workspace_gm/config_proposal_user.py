"""User settings (`profile_preferences` & `user_model_settings`) proposal builder and atomic applier."""

from __future__ import annotations

import copy
import uuid
from typing import Any

from pydantic import ValidationError

from app.config import (
    MAX_ROUTING_RULES,
    AppSettings,
    ModelProfile,
    ModelRoutingConfig,
    ModelRoutingRule,
)
from app.db.repository import CantinaRepository
from app.engine.workspace_gm.config_proposal_common import (
    PROFILE_PREFERENCE_SPECS,
    PROFILE_SUBFIELD_SPECS,
    USER_BEHAVIOR_SPECS,
    ScalarFieldSpec,
    compute_user_section_snapshot_hash,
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
from app.providers.settings_service import strip_redundant_behavior_overrides
from app.schemas.auth import UserModelSettingsPayload, UserProfile
from app.schemas.workspace_gm import (
    MAX_CHANGES_PER_PROPOSAL,
    WorkspaceGmChangeItem,
    WorkspaceGmProposal,
    WorkspaceGmSourceRef,
)

_USER_PROFILE_ROLES = ("actor_profile", "clerk_profile", "chapter_actor_profile")


def _check_override_authority(
    repo: CantinaRepository,
    user: UserProfile,
    app_settings: AppSettings,
    *,
    field_path: str,
) -> None:
    if repo.is_single_user_passwordless_mode():
        raise ProposalValidationError(
            f"In single-user mode, '{field_path}' is controlled by global settings ('global_models' or 'model_routing')."
        )
    if (
        not app_settings.allow_user_model_overrides
        and not app_settings.allow_user_providers
        and user.role != "admin"
    ):
        raise ProposalForbiddenError(
            "Per-user model and routing overrides are currently disabled by the system administrator."
        )


def _clone_clean_profile(src: ModelProfile, template: ModelProfile) -> ModelProfile:
    return src.model_copy(
        update={
            "base_url": template.base_url,
            "api_key": template.api_key,
            "resolved": None,
        }
    )


def _clone_clean_routing(src: ModelRoutingConfig, app_settings: AppSettings) -> ModelRoutingConfig:
    cls_prof = (
        _clone_clean_profile(src.classifier_profile, app_settings.clerk_profile)
        if src.classifier_profile is not None
        else None
    )
    rules: list[ModelRoutingRule] = []
    for r in src.rules:
        act = _clone_clean_profile(r.actor_profile, app_settings.actor_profile)
        clk = (
            _clone_clean_profile(r.clerk_profile, app_settings.clerk_profile)
            if r.clerk_profile is not None
            else None
        )
        rules.append(r.model_copy(update={"actor_profile": act, "clerk_profile": clk}))
    return src.model_copy(update={"classifier_profile": cls_prof, "rules": rules})


def _resolve_eff_profile(eff: Any, role: str) -> ModelProfile | None:
    if role == "actor_profile":
        return getattr(eff, "actor", None)
    if role == "clerk_profile":
        return getattr(eff, "clerk", None)
    if role == "chapter_actor_profile":
        return getattr(eff, "chapter_actor_profile", None)
    return None


def _resolve_user_role_profile(
    base: UserModelSettingsPayload | None, eff: Any, role: str
) -> ModelProfile | None:
    if base is not None:
        owned = getattr(base, role, None)
        if owned is not None:
            return owned
    return _resolve_eff_profile(eff, role)


def _build_profile_preferences_changes(
    *,
    patches: list[dict[str, Any]],
    existing: UserModelSettingsPayload | None,
    eff: Any,
    effective_dispatch_mode: str,
    effective_disclosure_mode: str,
) -> list[WorkspaceGmChangeItem]:
    changes: list[WorkspaceGmChangeItem] = []
    current_map: dict[str, Any] = {
        "agent_dispatch_mode": (
            existing.agent_dispatch_mode if existing and existing.agent_dispatch_mode else effective_dispatch_mode
        ),
        "persona_disclosure_mode": (
            existing.persona_disclosure_mode if existing and existing.persona_disclosure_mode else effective_disclosure_mode
        ),
        "gm_model_role": (
            existing.gm_model_role if existing and existing.gm_model_role else getattr(eff, "gm_model_role", "primary")
        ),
        "gm_temperature": (
            existing.gm_temperature if existing and existing.gm_temperature is not None else getattr(eff, "gm_temperature", 0.5)
        ),
        "gm_max_tokens": (
            existing.gm_max_tokens if existing and existing.gm_max_tokens is not None else getattr(eff, "gm_max_tokens", 1024)
        ),
        "gm_tools_enabled": (
            existing.gm_tools_enabled if existing and existing.gm_tools_enabled is not None else bool(getattr(eff, "gm_tools_enabled", False))
        ),
        "gm_reasoning_effort": (
            existing.gm_reasoning_effort if existing and existing.gm_reasoning_effort else getattr(eff, "gm_reasoning_effort", "auto")
        ),
    }
    for patch in patches:
        field_path, op, raw_val, _target_id, rationale = parse_patch_entry(patch)
        if op != "set" or field_path not in PROFILE_PREFERENCE_SPECS:
            raise ProposalValidationError(
                f"Field '{field_path}' cannot be changed inside profile_preferences."
            )
        spec = PROFILE_PREFERENCE_SPECS[field_path]
        clean_val = validate_scalar_value(spec, raw_val, field_label=spec.label)
        changes.append(
            WorkspaceGmChangeItem(
                change_id=f"chg_{uuid.uuid4().hex[:8]}",
                field_path=field_path,
                op="set",
                label=spec.label,
                value_kind=spec.value_kind,
                before=current_map.get(field_path),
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


def _build_role_subfield_change(
    *,
    field_path: str,
    raw_val: Any,
    rationale: str,
    repo: CantinaRepository,
    user: UserProfile,
    eff: Any,
    app_settings: AppSettings,
    existing: UserModelSettingsPayload | None,
    staged_changes: list[WorkspaceGmChangeItem],
) -> WorkspaceGmChangeItem:
    role_key, sub = field_path.split(".", 1)
    base_prof = _resolve_user_role_profile(existing, eff, role_key)
    role_label = role_key.replace("_profile", "").replace("_", " ").title()
    if sub == "provider_model":
        pair = validate_provider_model_pair(
            raw_val,
            role=role_key.replace("_profile", ""),
            user=user,
            admin_system_only=False,
            repo=repo,
            app_settings=app_settings,
        )
        before_pair = (
            {"provider_id": base_prof.provider_id, "model": base_prof.model}
            if base_prof
            else None
        )
        return WorkspaceGmChangeItem(
            change_id=f"chg_{uuid.uuid4().hex[:8]}",
            field_path=field_path,
            op="set",
            label=f"{role_label} Provider & Model",
            value_kind="object",
            before=before_pair,
            after=pair,
            editable_inline=False,
            rationale=rationale,
        )
    if sub not in PROFILE_SUBFIELD_SPECS:
        raise ProposalValidationError(
            f"Field '{field_path}' is not an editable profile subfield."
        )
    if base_prof is None and not any(
        c.field_path == f"{role_key}.provider_model" for c in staged_changes
    ):
        raise ProposalValidationError(
            f"Select '{role_key}.provider_model' before editing '{field_path}'."
        )
    spec = PROFILE_SUBFIELD_SPECS[sub]
    val = validate_scalar_value(spec, raw_val, field_label=f"{role_label} {spec.label}")
    return WorkspaceGmChangeItem(
        change_id=f"chg_{uuid.uuid4().hex[:8]}",
        field_path=field_path,
        op="set",
        label=f"{role_label} {spec.label}",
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


def _build_user_model_changes(
    *,
    patches: list[dict[str, Any]],
    repo: CantinaRepository,
    user: UserProfile,
    eff: Any,
    app_settings: AppSettings,
    existing: UserModelSettingsPayload | None,
) -> list[WorkspaceGmChangeItem]:
    changes: list[WorkspaceGmChangeItem] = []
    routing_ctx = (
        existing.model_routing
        if existing and existing.model_routing is not None
        else getattr(eff, "model_routing", ModelRoutingConfig())
    )
    fallback_cls = getattr(eff, "clerk", app_settings.clerk_profile)
    for patch in patches:
        field_path, op, raw_val, target_id, rationale = parse_patch_entry(patch)
        if field_path in USER_BEHAVIOR_SPECS:
            if op != "set":
                raise ProposalValidationError(f"Field '{field_path}' only supports 'set'.")
            spec = USER_BEHAVIOR_SPECS[field_path]
            val = validate_scalar_value(spec, raw_val, field_label=spec.label)
            before_val = getattr(existing, field_path, None) if existing is not None else None
            if before_val is None:
                before_val = getattr(eff, field_path, None)
            changes.append(
                WorkspaceGmChangeItem(
                    change_id=f"chg_{uuid.uuid4().hex[:8]}",
                    field_path=field_path,
                    op="set",
                    label=spec.label,
                    value_kind=spec.value_kind,
                    before=before_val,
                    after=val,
                    editable_inline=spec.editable_inline,
                    min_value=spec.min_value,
                    max_value=spec.max_value,
                    nullable=spec.nullable,
                    rationale=rationale,
                )
            )
            continue

        _check_override_authority(repo, user, app_settings, field_path=field_path)

        if field_path == "clerk_mirrors_actor" and op == "set":
            val = validate_scalar_value(
                ScalarFieldSpec("Clerk Mirrors Actor", "boolean"),
                raw_val,
                field_label="Clerk Mirrors Actor",
            )
            before_val = (
                existing.clerk_mirrors_actor
                if existing and existing.clerk_mirrors_actor is not None
                else bool(getattr(eff, "clerk_mirrors_actor", False))
            )
            changes.append(
                WorkspaceGmChangeItem(
                    change_id=f"chg_{uuid.uuid4().hex[:8]}",
                    field_path=field_path,
                    op="set",
                    label="Clerk Mirrors Actor",
                    value_kind="boolean",
                    before=before_val,
                    after=val,
                    editable_inline=False,
                    rationale=rationale,
                )
            )
            continue

        if field_path == "chapter_actor_profile" and op == "set" and raw_val is None:
            before_prof = _resolve_user_role_profile(existing, eff, "chapter_actor_profile")
            changes.append(
                WorkspaceGmChangeItem(
                    change_id=f"chg_{uuid.uuid4().hex[:8]}",
                    field_path=field_path,
                    op="set",
                    label="Chapter Novelization Model Override",
                    value_kind="object",
                    before=strip_secret_profile_dict(before_prof),
                    after=None,
                    editable_inline=False,
                    nullable=True,
                    rationale=rationale,
                )
            )
            continue

        parts = field_path.split(".")
        if len(parts) == 2 and parts[0] in _USER_PROFILE_ROLES and op == "set":
            changes.append(
                _build_role_subfield_change(
                    field_path=field_path,
                    raw_val=raw_val,
                    rationale=rationale,
                    repo=repo,
                    user=user,
                    eff=eff,
                    app_settings=app_settings,
                    existing=existing,
                    staged_changes=changes,
                )
            )
            continue

        if field_path.startswith("model_routing."):
            changes.append(
                build_routing_change_item(
                    field_path=field_path,
                    op=op,
                    raw_val=raw_val,
                    target_id=target_id,
                    rationale=rationale,
                    repo=repo,
                    user=user,
                    admin_system_only=False,
                    fallback_classifier=fallback_cls,
                    app_settings=app_settings,
                    routing=routing_ctx,
                )
            )
            continue

        raise ProposalValidationError(
            f"Field '{field_path}' is not an editable field in 'user_model_settings'."
        )
    return changes


def build_user_config_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    *,
    section_id: str,
    summary: str,
    patches: list[dict[str, Any]],
    eff: Any,
    app_settings: AppSettings,
    effective_dispatch_mode: str,
    effective_disclosure_mode: str,
) -> tuple[WorkspaceGmProposal, WorkspaceGmSourceRef]:
    """Validate and stage a user config proposal for `profile_preferences` or `user_model_settings`."""
    if not patches:
        raise ProposalValidationError("Provide at least one configuration patch.")
    if len(patches) > MAX_CHANGES_PER_PROPOSAL:
        raise ProposalValidationError(
            f"A single configuration proposal cannot exceed {MAX_CHANGES_PER_PROPOSAL} changes."
        )
    clean_summary = " ".join(str(summary or "").split()).strip()
    if not clean_summary:
        raise ProposalValidationError("Proposal summary is required.")

    existing, updated_at = repo.get_user_model_settings_with_meta(user.id)
    if section_id == "profile_preferences":
        changes = _build_profile_preferences_changes(
            patches=patches,
            existing=existing,
            eff=eff,
            effective_dispatch_mode=effective_dispatch_mode,
            effective_disclosure_mode=effective_disclosure_mode,
        )
        label = "Profile Preferences"
    elif section_id == "user_model_settings":
        changes = _build_user_model_changes(
            patches=patches,
            repo=repo,
            user=user,
            eff=eff,
            app_settings=app_settings,
            existing=existing,
        )
        eff_wm = getattr(eff, "working_memory_turns", 12)
        eff_min = getattr(eff, "min_working_memory_turns", 4)
        for chg in changes:
            if chg.field_path == "working_memory_turns" and isinstance(chg.after, int):
                eff_wm = chg.after
            elif chg.field_path == "min_working_memory_turns" and isinstance(chg.after, int):
                eff_min = chg.after
        if eff_min > eff_wm:
            raise ProposalValidationError(
                "Minimum working memory turns cannot exceed working memory turns."
            )
        base_routing = (
            existing.model_routing
            if existing and existing.model_routing is not None
            else getattr(eff, "model_routing", ModelRoutingConfig())
        )
        added_rules = sum(
            1 for c in changes if c.field_path == "model_routing.rules" and c.op == "add_item"
        )
        removed_rules = sum(
            1 for c in changes if c.field_path == "model_routing.rules" and c.op == "remove_item"
        )
        if len(base_routing.rules) + added_rules - removed_rules > MAX_ROUTING_RULES:
            raise ProposalValidationError(
                f"Situational routing cannot exceed {MAX_ROUTING_RULES} rules."
            )
        label = "User Model & Memory Settings"
    else:
        raise ProposalValidationError(f"Unsupported user config section '{section_id}'.")

    snap_hash = compute_user_section_snapshot_hash(
        section_id,
        payload=existing,
        updated_at=updated_at,
        effective_dispatch_mode=effective_dispatch_mode,
        effective_disclosure_mode=effective_disclosure_mode,
        eff=eff,
    )
    prop = WorkspaceGmProposal(
        proposal_id=f"prop_{uuid.uuid4().hex[:10]}",
        domain="config",
        target_kind="settings_section",
        operation="update",
        target_id=section_id,
        target_label=label,
        summary=clean_summary[:500],
        base_snapshot_hash=snap_hash,
        base_updated_at=updated_at,
        changes=changes,
    )
    return prop, WorkspaceGmSourceRef(kind="settings_section", id=section_id, label=label)


def _ensure_role_profile_on_payload(
    merged: UserModelSettingsPayload,
    *,
    role_key: str,
    eff: Any,
    app_settings: AppSettings,
) -> ModelProfile:
    existing_prof = getattr(merged, role_key, None)
    template = app_settings.clerk_profile if role_key == "clerk_profile" else app_settings.actor_profile
    if existing_prof is not None:
        return _clone_clean_profile(existing_prof, template)
    eff_prof = _resolve_eff_profile(eff, role_key)
    if eff_prof is not None:
        return _clone_clean_profile(eff_prof, template)
    return _clone_clean_profile(template, template)


def apply_user_config_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    proposal: WorkspaceGmProposal,
    *,
    selected_items: list[WorkspaceGmChangeItem],
    edited_values: dict[str, Any],
    eff: Any,
    app_settings: AppSettings,
    effective_dispatch_mode: str,
    effective_disclosure_mode: str,
) -> tuple[bool, str, dict[str, Any]]:
    """Atomically validate & commit selected user config changes preserving untouched fields."""
    section_id = proposal.target_id or ""
    if section_id not in ("profile_preferences", "user_model_settings"):
        raise ProposalValidationError("Unsupported user configuration section.")

    existing, current_updated_at = repo.get_user_model_settings_with_meta(user.id)
    if current_updated_at != proposal.base_updated_at:
        raise ProposalConflictError(
            "User settings were modified after this proposal was created. Ask Neuromancer to inspect and propose again."
        )
    current_hash = compute_user_section_snapshot_hash(
        section_id,
        payload=existing,
        updated_at=current_updated_at,
        effective_dispatch_mode=effective_dispatch_mode,
        effective_disclosure_mode=effective_disclosure_mode,
        eff=eff,
    )
    if proposal.base_snapshot_hash and current_hash != proposal.base_snapshot_hash:
        raise ProposalConflictError(
            "User settings changed since this proposal was staged. Ask Neuromancer to re-check before applying."
        )

    merged = (
        copy.deepcopy(existing)
        if existing is not None
        else UserModelSettingsPayload()
    )
    fallback_cls = getattr(eff, "clerk", app_settings.clerk_profile)

    for chg in selected_items:
        eff_val = merge_inline_edited_value(chg, edited_values)
        if section_id == "profile_preferences":
            spec = PROFILE_PREFERENCE_SPECS.get(chg.field_path)
            if spec is None:
                raise ProposalValidationError(f"Field '{chg.field_path}' is not writable here.")
            val = validate_scalar_value(spec, eff_val, field_label=spec.label)
            setattr(merged, chg.field_path, val)
            continue

        if chg.field_path in USER_BEHAVIOR_SPECS:
            spec = USER_BEHAVIOR_SPECS[chg.field_path]
            val = validate_scalar_value(spec, eff_val, field_label=spec.label)
            setattr(merged, chg.field_path, val)
            continue

        _check_override_authority(repo, user, app_settings, field_path=chg.field_path)

        if chg.field_path == "clerk_mirrors_actor":
            merged.clerk_mirrors_actor = validate_scalar_value(
                ScalarFieldSpec("Clerk Mirrors Actor", "boolean"),
                eff_val,
                field_label="Clerk Mirrors Actor",
            )
            continue
        if chg.field_path == "chapter_actor_profile" and eff_val is None:
            merged.chapter_actor_profile = None
            continue
        parts = chg.field_path.split(".")
        if len(parts) == 2 and parts[0] in _USER_PROFILE_ROLES:
            role_key, sub = parts
            if sub == "provider_model":
                pair = validate_provider_model_pair(
                    eff_val,
                    role=role_key.replace("_profile", ""),
                    user=user,
                    admin_system_only=False,
                    repo=repo,
                    app_settings=app_settings,
                )
                prof = _ensure_role_profile_on_payload(
                    merged, role_key=role_key, eff=eff, app_settings=app_settings
                )
                setattr(merged, role_key, prof.model_copy(update=pair))
                continue
            if sub in PROFILE_SUBFIELD_SPECS:
                spec = PROFILE_SUBFIELD_SPECS[sub]
                val = validate_scalar_value(spec, eff_val, field_label=spec.label)
                if role_key == "chapter_actor_profile" and merged.chapter_actor_profile is None and getattr(eff, "chapter_actor_profile", None) is None:
                    raise ProposalValidationError(
                        "Apply a Chapter provider & model before customizing chapter sampling parameters."
                    )
                prof = _ensure_role_profile_on_payload(
                    merged, role_key=role_key, eff=eff, app_settings=app_settings
                )
                setattr(merged, role_key, prof.model_copy(update={sub: val}))
                continue
        if chg.field_path.startswith("model_routing."):
            if merged.model_routing is None:
                eff_routing = getattr(eff, "model_routing", None) or ModelRoutingConfig()
                merged.model_routing = _clone_clean_routing(eff_routing, app_settings)
            apply_routing_change(
                merged.model_routing,
                chg=chg,
                eff_val=eff_val,
                repo=repo,
                user=user,
                admin_system_only=False,
                fallback_classifier=fallback_cls,
                default_actor=app_settings.actor_profile,
                default_clerk=app_settings.clerk_profile,
                app_settings=app_settings,
            )
            continue
        raise ProposalValidationError(f"Unsupported field '{chg.field_path}'.")

    if section_id == "user_model_settings":
        eff_wm = (
            merged.working_memory_turns
            if merged.working_memory_turns is not None
            else getattr(eff, "working_memory_turns", 12)
        )
        eff_min = (
            merged.min_working_memory_turns
            if merged.min_working_memory_turns is not None
            else getattr(eff, "min_working_memory_turns", 4)
        )
        if int(eff_min) > int(eff_wm):
            raise ProposalValidationError(
                "Minimum working memory turns cannot exceed working memory turns."
            )

    try:
        validated = UserModelSettingsPayload.model_validate(merged.model_dump())
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError("Updated user model settings failed validation.") from exc

    validated = strip_redundant_behavior_overrides(validated, app_settings)
    repo.save_user_model_settings(user.id, validated)
    _fresh_payload, new_ts = repo.get_user_model_settings_with_meta(user.id)
    return (
        False,
        section_id,
        {
            "section": section_id,
            "updated_at": new_ts,
        },
    )
