"""Shared snapshot hashing, hard blocklist, and typed validators for Workspace Neuromancer config proposals."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.config import (
    MAX_ROUTING_RULES,
    AppSettings,
    ModelProfile,
    ModelRoutingConfig,
    ModelRoutingRule,
)
from app.db.provider_store import ProviderStore
from app.db.repository import CantinaRepository
from app.engine.workspace_gm.config_registry import CONFIG_BLOCKLIST_FIELDS
from app.engine.workspace_gm.proposals_common import ProposalValidationError
from app.providers.reasoning import REASONING_EFFORT_VALUES
from app.providers.resolver import ProviderUnavailableError, resolve_endpoint
from app.schemas.auth import UserModelSettingsPayload, UserProfile
from app.schemas.provider import ProviderRecord
from app.schemas.workspace_gm import WorkspaceGmChangeValueKind

_SECRET_SUBKEYS: frozenset[str] = frozenset(
    {
        "base_url",
        "api_key",
        "resolved",
        "secret_enc",
        "bearer_token",
        "provider_credential_store",
    }
)


@dataclass(frozen=True)
class ScalarFieldSpec:
    """Validation and UI metadata for one scalar configuration field."""

    label: str
    value_kind: WorkspaceGmChangeValueKind
    allowed_values: tuple[str, ...] | None = None
    min_value: float | None = None
    max_value: float | None = None
    nullable: bool = False
    is_int: bool = False

    @property
    def editable_inline(self) -> bool:
        return self.value_kind != "boolean"


PROFILE_PREFERENCE_SPECS: dict[str, ScalarFieldSpec] = {
    "agent_dispatch_mode": ScalarFieldSpec(
        "Agent Dispatch Mode", "string", allowed_values=("sequential", "parallel")
    ),
    "persona_disclosure_mode": ScalarFieldSpec(
        "Persona Disclosure Mode",
        "string",
        allowed_values=("llm_intent", "token_matching", "hybrid"),
    ),
    "gm_model_role": ScalarFieldSpec(
        "Neuromancer Model Role", "string", allowed_values=("primary", "clerk")
    ),
    "gm_temperature": ScalarFieldSpec(
        "Neuromancer Temperature", "number", min_value=0.0, max_value=2.0
    ),
    "gm_max_tokens": ScalarFieldSpec(
        "Neuromancer Max Tokens", "number", min_value=128, max_value=4096, is_int=True
    ),
    "gm_tools_enabled": ScalarFieldSpec("Neuromancer Native Tools", "boolean"),
    "gm_reasoning_effort": ScalarFieldSpec(
        "Neuromancer Reasoning Effort", "string", allowed_values=REASONING_EFFORT_VALUES
    ),
}

USER_BEHAVIOR_SPECS: dict[str, ScalarFieldSpec] = {
    "working_memory_turns": ScalarFieldSpec(
        "Working Memory Turns", "number", min_value=4, max_value=64, is_int=True
    ),
    "min_working_memory_turns": ScalarFieldSpec(
        "Min Working Memory Turns", "number", min_value=1, max_value=32, is_int=True
    ),
    "lod_summary_chunks": ScalarFieldSpec(
        "Episodic LOD Summary Chunks", "number", min_value=1, max_value=32, is_int=True
    ),
    "lod_importance_bonus": ScalarFieldSpec(
        "Salience Importance Bonus", "number", min_value=0, max_value=10, is_int=True
    ),
    "zone2_budget_share_pct": ScalarFieldSpec(
        "Zone 2 Budget Share (%)", "number", min_value=10, max_value=80, is_int=True
    ),
    "recall_budget_prose_tokens": ScalarFieldSpec(
        "Recall Budget (Prose Tokens)",
        "number",
        min_value=100,
        max_value=2000,
        is_int=True,
    ),
    "recall_budget_cognition_tokens": ScalarFieldSpec(
        "Recall Budget (Cognition Tokens)",
        "number",
        min_value=60,
        max_value=1000,
        is_int=True,
    ),
    "max_scene_flags": ScalarFieldSpec(
        "Max Scene Flags", "number", min_value=1, max_value=50, is_int=True
    ),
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

ADMIN_MEMORY_SPECS: dict[str, ScalarFieldSpec] = {
    "working_memory_turns": USER_BEHAVIOR_SPECS["working_memory_turns"],
    "episodic_chunk_size": ScalarFieldSpec(
        "Episodic Chunk Size", "number", min_value=2, max_value=32, is_int=True
    ),
    "rag_top_k": ScalarFieldSpec("RAG Top-K", "number", min_value=1, max_value=15, is_int=True),
    "ephemeral_memory_lifespan_turns": ScalarFieldSpec(
        "Ephemeral Memory Lifespan (Turns)",
        "number",
        min_value=4,
        max_value=200,
        is_int=True,
    ),
    "max_scene_flags": USER_BEHAVIOR_SPECS["max_scene_flags"],
    "min_working_memory_turns": USER_BEHAVIOR_SPECS["min_working_memory_turns"],
    "lod_summary_chunks": USER_BEHAVIOR_SPECS["lod_summary_chunks"],
    "lod_importance_bonus": USER_BEHAVIOR_SPECS["lod_importance_bonus"],
    "zone2_budget_share_pct": USER_BEHAVIOR_SPECS["zone2_budget_share_pct"],
    "recall_budget_prose_tokens": USER_BEHAVIOR_SPECS["recall_budget_prose_tokens"],
    "recall_budget_cognition_tokens": USER_BEHAVIOR_SPECS["recall_budget_cognition_tokens"],
}

ADMIN_GM_SPECS: dict[str, ScalarFieldSpec] = {
    "gm_model_role": PROFILE_PREFERENCE_SPECS["gm_model_role"],
    "gm_temperature": PROFILE_PREFERENCE_SPECS["gm_temperature"],
    "gm_max_tokens": PROFILE_PREFERENCE_SPECS["gm_max_tokens"],
    "gm_tools_enabled": PROFILE_PREFERENCE_SPECS["gm_tools_enabled"],
    "gm_reasoning_effort": PROFILE_PREFERENCE_SPECS["gm_reasoning_effort"],
}

ADMIN_SERVER_POLICY_SPECS: dict[str, ScalarFieldSpec] = {
    "allow_self_registration": ScalarFieldSpec("Allow Self-Registration", "boolean"),
    "allow_user_model_overrides": ScalarFieldSpec("Allow User Model Overrides", "boolean"),
    "allow_user_providers": ScalarFieldSpec("Allow User Providers (BYOP)", "boolean"),
    "agent_dispatch_mode": PROFILE_PREFERENCE_SPECS["agent_dispatch_mode"],
    "allow_offline_fallback": ScalarFieldSpec("Allow Offline Fallback", "boolean"),
    "allow_image_uploads": ScalarFieldSpec("Allow Image Uploads", "boolean"),
    "allow_video_uploads": ScalarFieldSpec("Allow Video Uploads", "boolean"),
    "max_video_upload_mb": ScalarFieldSpec(
        "Max Video Upload (MB)", "number", min_value=1.0, max_value=500.0
    ),
    "user_media_quota_mb": ScalarFieldSpec(
        "User Media Quota (MB)",
        "number",
        min_value=0.5,
        max_value=10240.0,
        nullable=True,
    ),
    "allow_user_prompt_storytelling": ScalarFieldSpec(
        "Allow User Storytelling Prompts", "boolean"
    ),
    "allow_user_prompt_cognition": ScalarFieldSpec(
        "Allow User Cognition Prompts", "boolean"
    ),
    "allow_user_prompt_wizards": ScalarFieldSpec("Allow User Wizard Prompts", "boolean"),
}

ADMIN_CHLOROMANCER_SPECS: dict[str, ScalarFieldSpec] = {
    "chloromancer_interval_minutes": ScalarFieldSpec(
        "Chloromancer Interval (Minutes)",
        "number",
        min_value=5,
        max_value=10080,
        is_int=True,
    ),
    "inactive_user_purge_days": ScalarFieldSpec(
        "Inactive User Purge (Days)",
        "number",
        min_value=1,
        max_value=3650,
        nullable=True,
        is_int=True,
    ),
}

PROFILE_SUBFIELD_SPECS: dict[str, ScalarFieldSpec] = {
    "temperature": ScalarFieldSpec("Temperature", "number", min_value=0.0, max_value=2.0),
    "max_tokens": ScalarFieldSpec(
        "Max Tokens", "number", min_value=64, max_value=8192, is_int=True
    ),
    "context_size": ScalarFieldSpec(
        "Context Size",
        "number",
        min_value=4096,
        max_value=262144,
        nullable=True,
        is_int=True,
    ),
    "run_on_cpu": ScalarFieldSpec("Run on CPU", "boolean"),
    "keep_alive_minutes": ScalarFieldSpec(
        "Keep Alive (Minutes)", "number", min_value=-1, max_value=1440, is_int=True
    ),
    "reasoning_effort": ScalarFieldSpec(
        "Reasoning Effort", "string", allowed_values=REASONING_EFFORT_VALUES
    ),
}


def strip_secret_profile_dict(profile: ModelProfile | None) -> dict[str, Any] | None:
    """Serialize a ModelProfile strictly without connection secrets or runtime endpoints."""
    if profile is None:
        return None
    return {
        "provider_id": profile.provider_id,
        "model": profile.model,
        "temperature": profile.temperature,
        "max_tokens": profile.max_tokens,
        "context_size": profile.context_size,
        "run_on_cpu": profile.run_on_cpu,
        "keep_alive_minutes": profile.keep_alive_minutes,
        "reasoning_effort": profile.reasoning_effort,
        "samplers": profile.samplers.model_dump(exclude_none=True) if profile.samplers else None,
    }


def strip_secret_routing_dict(cfg: ModelRoutingConfig | None) -> dict[str, Any] | None:
    """Serialize a ModelRoutingConfig cleanly for hashing without secrets."""
    if cfg is None:
        return None
    return {
        "enabled": bool(cfg.enabled),
        "fallback_rule_id": cfg.fallback_rule_id,
        "classifier_profile": strip_secret_profile_dict(cfg.classifier_profile),
        "rules": [
            {
                "id": r.id,
                "name": r.name,
                "enabled": bool(r.enabled),
                "condition": r.condition,
                "confidence_threshold": r.confidence_threshold,
                "fast_trigger_keywords": list(r.fast_trigger_keywords),
                "fast_trigger_narrative_modes": list(r.fast_trigger_narrative_modes),
                "scope": r.scope,
                "cooldown_turns": r.cooldown_turns,
                "prompt_addendum": r.prompt_addendum,
                "strict_no_primary_fallback": bool(r.strict_no_primary_fallback),
                "actor_profile": strip_secret_profile_dict(r.actor_profile),
                "clerk_profile": strip_secret_profile_dict(r.clerk_profile),
            }
            for r in cfg.rules
        ],
    }


def _canonical_hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _scan_nested_forbidden_keys(val: Any) -> None:
    if isinstance(val, dict):
        for k, v in val.items():
            if str(k).strip().casefold() in CONFIG_BLOCKLIST_FIELDS:
                raise ProposalValidationError(
                    f"Field '{k}' is restricted and cannot be modified via Workspace Neuromancer."
                )
            _scan_nested_forbidden_keys(v)
    elif isinstance(val, list):
        for item in val:
            _scan_nested_forbidden_keys(item)


def reject_blocklisted_patch(field_path: str, value: Any = None) -> None:
    """Reject any patch referencing security-restricted, credential, URL, or account fields."""
    segments = [seg.strip().casefold() for seg in field_path.split(".") if seg.strip()]
    if not segments:
        raise ProposalValidationError("Configuration patch is missing a valid field path.")
    for seg in segments:
        if seg in CONFIG_BLOCKLIST_FIELDS or seg in _SECRET_SUBKEYS:
            raise ProposalValidationError(
                f"Field '{field_path}' is security-restricted and cannot be edited by Neuromancer."
            )
    _scan_nested_forbidden_keys(value)


def validate_scalar_value(spec: ScalarFieldSpec, raw_val: Any, *, field_label: str) -> Any:
    """Validate and coerce one scalar value against its declarative ScalarFieldSpec."""
    if spec.value_kind == "boolean":
        if not isinstance(raw_val, bool):
            raise ProposalValidationError(f"'{field_label}' must be true or false.")
        return raw_val
    if spec.value_kind == "string":
        if raw_val is None and spec.nullable:
            return None
        if not isinstance(raw_val, str):
            raise ProposalValidationError(f"'{field_label}' must be text.")
        cleaned = raw_val.strip()
        if spec.allowed_values and cleaned not in spec.allowed_values:
            opts = ", ".join(spec.allowed_values)
            raise ProposalValidationError(f"'{field_label}' must be one of: {opts}.")
        return cleaned
    if spec.value_kind == "number":
        if raw_val is None:
            if spec.nullable:
                return None
            raise ProposalValidationError(f"'{field_label}' cannot be empty.")
        if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)):
            raise ProposalValidationError(f"'{field_label}' must be a valid number.")
        num = float(raw_val)
        if not math.isfinite(num):
            raise ProposalValidationError(f"'{field_label}' must be a finite number.")
        if spec.is_int and not num.is_integer():
            raise ProposalValidationError(f"'{field_label}' must be a whole integer.")
        if spec.min_value is not None and num < spec.min_value:
            raise ProposalValidationError(f"'{field_label}' must be at least {spec.min_value}.")
        if spec.max_value is not None and num > spec.max_value:
            raise ProposalValidationError(f"'{field_label}' cannot exceed {spec.max_value}.")
        return int(num) if spec.is_int else float(num)
    raise ProposalValidationError(f"Unsupported scalar value kind for '{field_label}'.")


def _require_enabled_system_provider(
    store: ProviderStore, provider_id: str, role: str
) -> ProviderRecord:
    rec = store.get(provider_id)
    if rec is None or rec.scope != "system":
        raise ProposalValidationError(
            f"The {role} provider must reference an existing system provider."
        )
    if not rec.is_enabled:
        raise ProposalValidationError(f"The selected system provider for {role} is disabled.")
    return rec


def validate_provider_model_pair(
    raw: Any,
    *,
    role: str,
    user: UserProfile | None,
    admin_system_only: bool,
    repo: CantinaRepository,
    app_settings: AppSettings | None = None,
) -> dict[str, str]:
    """Validate an atomic `{provider_id, model}` object patch without connection secrets."""
    if not isinstance(raw, dict):
        raise ProposalValidationError(
            f"Changing {role} requires an object with 'provider_id' and 'model'."
        )
    _scan_nested_forbidden_keys(raw)
    extra_keys = set(raw.keys()) - {"provider_id", "model"}
    if extra_keys:
        raise ProposalValidationError(
            f"{role} provider_model only accepts 'provider_id' and 'model'."
        )
    provider_id = str(raw.get("provider_id") or "").strip()
    model = str(raw.get("model") or "").strip()
    if not provider_id or not model:
        raise ProposalValidationError(
            f"Both 'provider_id' and 'model' are required when setting {role}."
        )
    if admin_system_only:
        _require_enabled_system_provider(repo.providers, provider_id, role)
    else:
        probe_profile = ModelProfile(provider_id=provider_id, model=model)
        try:
            resolve_endpoint(
                probe_profile,
                user_id=user.id if user is not None else None,
                role=role,
                store=repo.providers,
                app_settings=app_settings,
            )
        except ProviderUnavailableError as exc:
            raise ProposalValidationError(exc.user_message) from exc
    return {"provider_id": provider_id, "model": model}


def _clean_nested_routing_profile(
    raw: Any,
    *,
    role: str,
    user: UserProfile | None,
    admin_system_only: bool,
    repo: CantinaRepository,
    app_settings: AppSettings | None,
    fallback_profile: ModelProfile,
    require_provider: bool,
) -> ModelProfile:
    if not isinstance(raw, dict):
        raise ProposalValidationError(f"{role} must be a structured profile object.")
    _scan_nested_forbidden_keys(raw)
    clean_dict = dict(raw)
    if "reasoning_effort" in raw and raw["reasoning_effort"] is not None:
        clean_dict["reasoning_effort"] = validate_scalar_value(
            PROFILE_SUBFIELD_SPECS["reasoning_effort"],
            raw["reasoning_effort"],
            field_label="Reasoning Effort",
        )
    clean_dict["base_url"] = fallback_profile.base_url
    clean_dict["api_key"] = fallback_profile.api_key
    clean_dict["resolved"] = None
    try:
        prof = ModelProfile.model_validate(clean_dict)
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError(f"{role} parameters are outside valid bounds.") from exc
    if prof.provider_id:
        validate_provider_model_pair(
            {"provider_id": prof.provider_id, "model": prof.model},
            role=role,
            user=user,
            admin_system_only=admin_system_only,
            repo=repo,
            app_settings=app_settings,
        )
    elif require_provider:
        raise ProposalValidationError(f"{role} must specify a valid provider_id and model.")
    return prof


def validate_routing_rule_patch(
    *,
    raw_val: Any,
    existing_rule: ModelRoutingRule | None,
    user: UserProfile | None,
    admin_system_only: bool,
    repo: CantinaRepository,
    default_actor: ModelProfile,
    default_clerk: ModelProfile,
    app_settings: AppSettings | None = None,
) -> ModelRoutingRule:
    """Shared validation for situational ModelRoutingRule add/update across user & admin scopes."""
    if not isinstance(raw_val, dict):
        raise ProposalValidationError("Routing rule value must be a structured rule object.")
    _scan_nested_forbidden_keys(raw_val)
    _stripped_profile_keys = {"base_url", "api_key", "resolved"}
    merged: dict[str, Any] = {}
    if existing_rule is not None:
        merged = existing_rule.model_dump()
        for prof_key in ("actor_profile", "clerk_profile"):
            if isinstance(merged.get(prof_key), dict):
                merged[prof_key] = {
                    pk: pv for pk, pv in merged[prof_key].items() if pk not in _stripped_profile_keys
                }
    allowed_keys = {
        "name",
        "enabled",
        "condition",
        "confidence_threshold",
        "fast_trigger_keywords",
        "fast_trigger_narrative_modes",
        "scope",
        "cooldown_turns",
        "prompt_addendum",
        "strict_no_primary_fallback",
        "actor_profile",
        "clerk_profile",
    }
    for k, v in raw_val.items():
        if k not in allowed_keys:
            continue
        if existing_rule is not None and k == "actor_profile":
            if v is None:
                raise ProposalValidationError("Routing actor_profile cannot be null.")
            if isinstance(v, dict):
                base_actor = {
                    pk: pv
                    for pk, pv in existing_rule.actor_profile.model_dump().items()
                    if pk not in _stripped_profile_keys
                }
                merged["actor_profile"] = {**base_actor, **v}
            else:
                merged["actor_profile"] = v
        elif existing_rule is not None and k == "clerk_profile":
            if isinstance(v, dict) and existing_rule.clerk_profile is not None:
                base_clerk = {
                    pk: pv
                    for pk, pv in existing_rule.clerk_profile.model_dump().items()
                    if pk not in _stripped_profile_keys
                }
                merged["clerk_profile"] = {**base_clerk, **v}
            else:
                merged["clerk_profile"] = v
        else:
            merged[k] = v
    if existing_rule is not None:
        merged["id"] = existing_rule.id
    actor_raw = merged.get("actor_profile")
    if actor_raw is None:
        raise ProposalValidationError(
            "Routing rule requires an 'actor_profile' with 'provider_id' and 'model'."
        )
    merged["actor_profile"] = _clean_nested_routing_profile(
        actor_raw,
        role="routing actor",
        user=user,
        admin_system_only=admin_system_only,
        repo=repo,
        app_settings=app_settings,
        fallback_profile=default_actor,
        require_provider=True,
    ).model_dump()
    clerk_raw = merged.get("clerk_profile")
    if clerk_raw is not None:
        merged["clerk_profile"] = _clean_nested_routing_profile(
            clerk_raw,
            role="routing clerk",
            user=user,
            admin_system_only=admin_system_only,
            repo=repo,
            app_settings=app_settings,
            fallback_profile=default_clerk,
            require_provider=True,
        ).model_dump()
    try:
        rule = ModelRoutingRule.model_validate(merged)
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError("Routing rule parameters failed validation.") from exc
    if len(rule.name.strip()) < 1:
        raise ProposalValidationError("Routing rule name cannot be empty.")
    return rule


def validate_routing_rule_count(rules: list[ModelRoutingRule]) -> None:
    if len(rules) > MAX_ROUTING_RULES:
        raise ProposalValidationError(
            f"Situational routing cannot exceed {MAX_ROUTING_RULES} rules."
        )


def parse_patch_entry(patch: Any) -> tuple[str, str, Any, str | None, str]:
    """Validate and normalize one patch dict from `propose_config_changes`."""
    if not isinstance(patch, dict):
        raise ProposalValidationError("Each configuration patch must be an object.")
    field_path = str(patch.get("field") or "").strip()
    op = str(patch.get("op") or "set").strip().lower()
    if op not in ("set", "add_item", "update_item", "remove_item"):
        raise ProposalValidationError(f"Unsupported patch operation '{op}'.")
    rationale = str(patch.get("rationale") or "").strip()
    target_id = (
        str(patch["target_id"]).strip() if patch.get("target_id") is not None else None
    )
    value = patch.get("value")
    reject_blocklisted_patch(field_path, value)
    return field_path, op, value, target_id, rationale


def compute_admin_section_snapshot_hash(section_id: str, app_settings: AppSettings) -> str:
    """Compute canonical SHA-256 over the editable fields + revision of one admin section."""
    rev = int(app_settings.settings_revision)
    if section_id == "global_models":
        snap: Any = {
            "revision": rev,
            "clerk_mirrors_actor": bool(app_settings.clerk_mirrors_actor),
            "actor_profile": strip_secret_profile_dict(app_settings.actor_profile),
            "clerk_profile": strip_secret_profile_dict(app_settings.clerk_profile),
            "chapter_actor_profile": strip_secret_profile_dict(
                app_settings.chapter_actor_profile
            ),
            "chapter_max_tokens": int(app_settings.chapter_max_tokens),
            "chapter_context_size": app_settings.chapter_context_size,
            "chapter_temperature": float(app_settings.chapter_temperature),
        }
    elif section_id == "gm_settings":
        snap = {
            "revision": rev,
            "gm_model_role": app_settings.gm_model_role,
            "gm_temperature": float(app_settings.gm_temperature),
            "gm_max_tokens": int(app_settings.gm_max_tokens),
            "gm_tools_enabled": bool(app_settings.gm_tools_enabled),
            "gm_reasoning_effort": app_settings.gm_reasoning_effort,
        }
    elif section_id == "memory_config":
        snap = {"revision": rev, **app_settings.memory_config.model_dump()}
    elif section_id == "model_routing":
        snap = {"revision": rev, **(strip_secret_routing_dict(app_settings.model_routing) or {})}
    elif section_id == "server_policies":
        snap = {
            "revision": rev,
            "allow_self_registration": bool(app_settings.allow_self_registration),
            "allow_user_model_overrides": bool(app_settings.allow_user_model_overrides),
            "allow_user_providers": bool(app_settings.allow_user_providers),
            "agent_dispatch_mode": app_settings.agent_dispatch_mode,
            "allow_offline_fallback": bool(app_settings.allow_offline_fallback),
            "allow_image_uploads": bool(app_settings.allow_image_uploads),
            "allow_video_uploads": bool(app_settings.allow_video_uploads),
            "max_video_upload_mb": float(app_settings.max_video_upload_mb),
            "user_media_quota_mb": app_settings.user_media_quota_mb,
            "allow_user_prompt_storytelling": bool(app_settings.allow_user_prompt_storytelling),
            "allow_user_prompt_cognition": bool(app_settings.allow_user_prompt_cognition),
            "allow_user_prompt_wizards": bool(app_settings.allow_user_prompt_wizards),
        }
    elif section_id == "chloromancer_settings":
        snap = {
            "revision": rev,
            "chloromancer_interval_minutes": int(app_settings.chloromancer_interval_minutes),
            "inactive_user_purge_days": app_settings.inactive_user_purge_days,
        }
    else:
        raise ProposalValidationError(f"Configuration section '{section_id}' is not writable.")
    return _canonical_hash(snap)


def compute_user_section_snapshot_hash(
    section_id: str,
    *,
    payload: UserModelSettingsPayload | None,
    updated_at: str | None,
    effective_dispatch_mode: str,
    effective_disclosure_mode: str,
    eff: Any,
) -> str:
    """Compute canonical SHA-256 over one user settings section plus persisted updated_at."""
    if section_id == "profile_preferences":
        snap: Any = {
            "updated_at": updated_at,
            "agent_dispatch_mode": payload.agent_dispatch_mode if payload and payload.agent_dispatch_mode else effective_dispatch_mode,
            "persona_disclosure_mode": payload.persona_disclosure_mode if payload and payload.persona_disclosure_mode else effective_disclosure_mode,
            "gm_model_role": payload.gm_model_role if payload and payload.gm_model_role else getattr(eff, "gm_model_role", "primary"),
            "gm_temperature": payload.gm_temperature if payload and payload.gm_temperature is not None else getattr(eff, "gm_temperature", 0.5),
            "gm_max_tokens": payload.gm_max_tokens if payload and payload.gm_max_tokens is not None else getattr(eff, "gm_max_tokens", 1024),
            "gm_tools_enabled": payload.gm_tools_enabled if payload and payload.gm_tools_enabled is not None else bool(getattr(eff, "gm_tools_enabled", False)),
            "gm_reasoning_effort": payload.gm_reasoning_effort if payload and payload.gm_reasoning_effort else getattr(eff, "gm_reasoning_effort", "auto"),
        }
        return _canonical_hash(snap)
    if section_id == "user_model_settings":
        p = payload or UserModelSettingsPayload()
        snap = {
            "updated_at": updated_at,
            "actor_profile": strip_secret_profile_dict(p.actor_profile),
            "clerk_profile": strip_secret_profile_dict(p.clerk_profile),
            "chapter_actor_profile": strip_secret_profile_dict(p.chapter_actor_profile),
            "clerk_mirrors_actor": p.clerk_mirrors_actor,
            "working_memory_turns": p.working_memory_turns,
            "min_working_memory_turns": p.min_working_memory_turns,
            "lod_summary_chunks": p.lod_summary_chunks,
            "lod_importance_bonus": p.lod_importance_bonus,
            "zone2_budget_share_pct": p.zone2_budget_share_pct,
            "recall_budget_prose_tokens": p.recall_budget_prose_tokens,
            "recall_budget_cognition_tokens": p.recall_budget_cognition_tokens,
            "max_scene_flags": p.max_scene_flags,
            "chapter_max_tokens": p.chapter_max_tokens,
            "chapter_context_size": p.chapter_context_size,
            "chapter_temperature": p.chapter_temperature,
            "model_routing": strip_secret_routing_dict(p.model_routing),
        }
        return _canonical_hash(snap)
    raise ProposalValidationError(f"Configuration section '{section_id}' is not writable.")
