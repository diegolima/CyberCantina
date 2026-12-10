"""Role-scoped configuration allowlist and secret/path/admin redaction for Workspace Neuromancer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from app.config import AppSettings, ModelProfile
from app.db.repository import CantinaRepository
from app.providers.resolver import visibility_problem
from app.schemas.auth import UserProfile

ConfigRole = Literal["user", "admin"]

# Hard security/structural blocklist enforced across BOTH read serialization and config proposals.
CONFIG_BLOCKLIST_FIELDS: frozenset[str] = frozenset(
    {
        "db_path",
        "media_dir",
        "base_url",
        "api_key",
        "resolved",
        "secret_enc",
        "bearer_token",
        "provider_credential_store",
        "embedding_profile",
        "active_theme_id",
        "active_prompt_preset_id",
        "username",
        "display_name",
        "role",
        "password",
        "passkeys",
        "single_user_mode",
    }
)


@dataclass(frozen=True)
class ConfigSectionSpec:
    """Declarative metadata for a configuration section exposed to Workspace Neuromancer."""

    id: str
    label: str
    min_role: ConfigRole
    writable: bool
    summary: str


CONFIG_SECTIONS: tuple[ConfigSectionSpec, ...] = (
    ConfigSectionSpec(
        id="profile_preferences",
        label="Profile Preferences",
        min_role="user",
        writable=True,
        summary="Account display identity, active theme ID, dispatch/disclosure modes, and GM Talk preferences.",
    ),
    ConfigSectionSpec(
        id="user_model_settings",
        label="User Model & Memory Settings",
        min_role="user",
        writable=True,
        summary="Effective Actor/Clerk/Chapter models, context sizes, and memory tier budgets.",
    ),
    ConfigSectionSpec(
        id="user_capabilities",
        label="Account Capabilities & Policies",
        min_role="user",
        writable=False,
        summary="User-visible policy flags (model overrides, BYOP, uploads, prompt categories).",
    ),
    ConfigSectionSpec(
        id="global_models",
        label="Global Models & Chapter Defaults",
        min_role="admin",
        writable=True,
        summary="Server-wide default Actor, Clerk, and Chapter Novelization model profiles and token limits.",
    ),
    ConfigSectionSpec(
        id="gm_settings",
        label="Global Neuromancer Defaults",
        min_role="admin",
        writable=True,
        summary="Server-wide default GM Talk / Workspace Neuromancer role, sampling, and tools flag.",
    ),
    ConfigSectionSpec(
        id="memory_config",
        label="Global Memory Tier Defaults",
        min_role="admin",
        writable=True,
        summary="Server-wide 3-tier memory thresholds and recall token budgets.",
    ),
    ConfigSectionSpec(
        id="model_routing",
        label="Situational Model Routing",
        min_role="admin",
        writable=True,
        summary="Ordered situational routing rules and classifier configuration (without endpoint URLs).",
    ),
    ConfigSectionSpec(
        id="server_policies",
        label="Server Access & Upload Policies",
        min_role="admin",
        writable=True,
        summary="Registration, BYOP, credential store, dispatch mode, media quotas, and prompt edit policies.",
    ),
    ConfigSectionSpec(
        id="chloromancer_settings",
        label="Chloromancer Housekeeping Schedule",
        min_role="admin",
        writable=True,
        summary="Background housekeeping cadence, inactive-user purge window, and recent run summary.",
    ),
    ConfigSectionSpec(
        id="embeddings_summary",
        label="Embeddings Configuration",
        min_role="admin",
        writable=False,
        summary="Active embedding backend, model, dimensions, and stale vector count.",
    ),
)

_SECTION_MAP: dict[str, ConfigSectionSpec] = {s.id: s for s in CONFIG_SECTIONS}


def list_visible_config_sections(*, is_admin: bool) -> list[ConfigSectionSpec]:
    """Return all config sections visible to the caller's role."""
    if is_admin:
        return list(CONFIG_SECTIONS)
    return [s for s in CONFIG_SECTIONS if s.min_role == "user"]


def list_writable_config_sections(*, is_admin: bool) -> list[ConfigSectionSpec]:
    """Return all writable config sections permitted for the caller's role."""
    return [
        s
        for s in CONFIG_SECTIONS
        if s.writable and (is_admin or s.min_role == "user")
    ]


def get_config_section_spec(section_id: str) -> ConfigSectionSpec | None:
    """Look up a config section specification by ID."""
    return _SECTION_MAP.get(section_id.strip())


def _safe_available_providers(
    repo: CantinaRepository,
    *,
    user: UserProfile | None,
    admin_system_only: bool,
    app_settings: AppSettings | None = None,
) -> list[dict[str, Any]]:
    """Serialize enabled visible providers strictly without secrets or base URLs."""
    records = list(repo.providers.list_system())
    if not admin_system_only and user is not None:
        records.extend(repo.providers.list_for_owner(user.id))
    out: list[dict[str, Any]] = []
    for rec in records:
        if not rec.is_enabled:
            continue
        if admin_system_only:
            if rec.scope != "system":
                continue
        elif (
            user is not None
            and visibility_problem(rec, user.id, app_settings=app_settings) is not None
        ):
            continue
        out.append(
            {
                "id": rec.id,
                "name": rec.name,
                "type": rec.type,
                "scope": rec.scope,
                "is_enabled": bool(rec.is_enabled),
                "models": [m.name for m in rec.cached_models[:20]],
            }
        )
    return out


def _safe_routing_summary(cfg: Any, repo: CantinaRepository) -> dict[str, Any]:
    """Serialize a ModelRoutingConfig cleanly without endpoint URLs or secrets."""
    if cfg is None:
        return {
            "enabled": False,
            "fallback_rule_id": None,
            "classifier_profile": None,
            "rules": [],
        }
    return {
        "enabled": bool(cfg.enabled),
        "fallback_rule_id": cfg.fallback_rule_id,
        "classifier_profile": _safe_profile_summary(cfg.classifier_profile, repo),
        "rules": [
            {
                "id": rule.id,
                "name": rule.name,
                "enabled": bool(rule.enabled),
                "condition": rule.condition,
                "confidence_threshold": rule.confidence_threshold,
                "fast_trigger_keywords": list(rule.fast_trigger_keywords),
                "fast_trigger_narrative_modes": list(rule.fast_trigger_narrative_modes),
                "scope": rule.scope,
                "cooldown_turns": rule.cooldown_turns,
                "strict_no_primary_fallback": bool(rule.strict_no_primary_fallback),
                "actor_profile": _safe_profile_summary(rule.actor_profile, repo),
                "clerk_profile": _safe_profile_summary(rule.clerk_profile, repo),
            }
            for rule in cfg.rules
        ],
    }


def _safe_profile_summary(
    profile: ModelProfile | None,
    repo: CantinaRepository,
) -> dict[str, Any] | None:
    """Serialize a ModelProfile strictly without base_url, api_key, or resolved credentials."""
    if profile is None:
        return None
    provider_name: str | None = None
    provider_type: str | None = None
    if profile.provider_id:
        rec = repo.providers.get(profile.provider_id)
        if rec is not None:
            provider_name = rec.name
            provider_type = rec.type
    return {
        "provider_id": profile.provider_id,
        "provider_name": provider_name,
        "provider_type": provider_type,
        "model": profile.model,
        "temperature": profile.temperature,
        "max_tokens": profile.max_tokens,
        "context_size": profile.context_size,
        "run_on_cpu": profile.run_on_cpu,
        "keep_alive_minutes": profile.keep_alive_minutes,
        "reasoning_effort": profile.reasoning_effort,
        "samplers": profile.samplers.model_dump(exclude_none=True) if profile.samplers else None,
    }


def _read_profile_preferences(
    *,
    user: UserProfile,
    eff: Any,
    repo: CantinaRepository,
    effective_dispatch_mode: str,
    effective_disclosure_mode: str,
) -> dict[str, Any]:
    return {
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "active_theme_id": user.active_theme_id,
        "single_user_mode": repo.is_single_user_passwordless_mode(),
        "effective_agent_dispatch_mode": effective_dispatch_mode,
        "effective_persona_disclosure_mode": effective_disclosure_mode,
        "effective_gm_model_role": getattr(eff, "gm_model_role", "primary"),
        "effective_gm_temperature": getattr(eff, "gm_temperature", 0.5),
        "effective_gm_max_tokens": getattr(eff, "gm_max_tokens", 1024),
        "effective_gm_tools_enabled": bool(getattr(eff, "gm_tools_enabled", False)),
        "effective_gm_reasoning_effort": getattr(eff, "gm_reasoning_effort", "auto"),
    }


def _read_user_model_settings(
    *,
    user: UserProfile,
    eff: Any,
    app_settings: AppSettings,
    repo: CantinaRepository,
) -> dict[str, Any]:
    single_user = repo.is_single_user_passwordless_mode()
    user_override = repo.get_user_model_settings(user.id)
    return {
        "allow_user_model_overrides": bool(app_settings.allow_user_model_overrides or single_user),
        "allow_user_providers": bool(app_settings.allow_user_providers or single_user),
        "has_user_override": user_override is not None,
        "effective_actor": _safe_profile_summary(getattr(eff, "actor", None), repo),
        "effective_clerk": _safe_profile_summary(getattr(eff, "clerk", None), repo),
        "effective_chapter_actor": _safe_profile_summary(
            getattr(eff, "chapter_actor_profile", None), repo
        ),
        "clerk_mirrors_actor": bool(getattr(eff, "clerk_mirrors_actor", False)),
        "working_memory_turns": getattr(eff, "working_memory_turns", 12),
        "min_working_memory_turns": getattr(eff, "min_working_memory_turns", 4),
        "lod_summary_chunks": getattr(eff, "lod_summary_chunks", 6),
        "lod_importance_bonus": getattr(eff, "lod_importance_bonus", 2),
        "zone2_budget_share_pct": getattr(eff, "zone2_budget_share_pct", 45),
        "recall_budget_prose_tokens": getattr(eff, "recall_budget_prose_tokens", 450),
        "recall_budget_cognition_tokens": getattr(eff, "recall_budget_cognition_tokens", 450),
        "max_scene_flags": getattr(eff, "max_scene_flags", 10),
        "chapter_max_tokens": getattr(eff, "chapter_max_tokens", 4096),
        "chapter_context_size": getattr(eff, "chapter_context_size", None),
        "chapter_temperature": getattr(eff, "chapter_temperature", 0.7),
        "model_routing": _safe_routing_summary(getattr(eff, "model_routing", None), repo),
        "available_providers": _safe_available_providers(
            repo,
            user=user,
            admin_system_only=False,
            app_settings=app_settings,
        ),
    }


def _read_user_capabilities(
    *,
    user: UserProfile,
    app_settings: AppSettings,
    repo: CantinaRepository,
) -> dict[str, Any]:
    is_admin = user.role == "admin"
    single_user = repo.is_single_user_passwordless_mode()
    return {
        "allow_user_model_overrides": bool(app_settings.allow_user_model_overrides or single_user or is_admin),
        "allow_user_providers": bool(app_settings.allow_user_providers or single_user or is_admin),
        "provider_credential_store": app_settings.provider_credential_store,
        "allow_image_uploads": True if is_admin else bool(app_settings.allow_image_uploads),
        "allow_video_uploads": True if is_admin else bool(app_settings.allow_video_uploads),
        "max_video_upload_mb": app_settings.max_video_upload_mb,
        "user_media_quota_mb": None if is_admin else app_settings.user_media_quota_mb,
        "prompt_edit_permissions": app_settings.get_prompt_edit_permissions(is_admin=is_admin),
        "workspace_neuromancer_requires_live_provider": True,
    }


def _read_admin_section(
    section_id: str,
    *,
    app_settings: AppSettings,
    repo: CantinaRepository,
) -> dict[str, Any]:
    if section_id == "global_models":
        return {
            "clerk_mirrors_actor": app_settings.clerk_mirrors_actor,
            "actor_profile": _safe_profile_summary(app_settings.actor_profile, repo),
            "clerk_profile": _safe_profile_summary(app_settings.clerk_profile, repo),
            "chapter_actor_profile": _safe_profile_summary(
                app_settings.chapter_actor_profile, repo
            ),
            "chapter_max_tokens": app_settings.chapter_max_tokens,
            "chapter_context_size": app_settings.chapter_context_size,
            "chapter_temperature": app_settings.chapter_temperature,
            "available_providers": _safe_available_providers(
                repo, user=None, admin_system_only=True
            ),
        }
    if section_id == "gm_settings":
        return {
            "gm_model_role": app_settings.gm_model_role,
            "gm_temperature": app_settings.gm_temperature,
            "gm_max_tokens": app_settings.gm_max_tokens,
            "gm_tools_enabled": app_settings.gm_tools_enabled,
            "gm_reasoning_effort": app_settings.gm_reasoning_effort,
        }
    if section_id == "memory_config":
        return app_settings.memory_config.model_dump()
    if section_id == "model_routing":
        summary = _safe_routing_summary(app_settings.model_routing, repo)
        summary["available_providers"] = _safe_available_providers(
            repo, user=None, admin_system_only=True, app_settings=app_settings
        )
        return summary
    if section_id == "server_policies":
        return {
            "allow_self_registration": app_settings.allow_self_registration,
            "allow_user_model_overrides": app_settings.allow_user_model_overrides,
            "allow_user_providers": app_settings.allow_user_providers,
            "provider_credential_store": app_settings.provider_credential_store,
            "clerk_mirrors_actor": app_settings.clerk_mirrors_actor,
            "agent_dispatch_mode": app_settings.agent_dispatch_mode,
            "allow_offline_fallback": app_settings.allow_offline_fallback,
            "allow_image_uploads": app_settings.allow_image_uploads,
            "allow_video_uploads": app_settings.allow_video_uploads,
            "max_video_upload_mb": app_settings.max_video_upload_mb,
            "user_media_quota_mb": app_settings.user_media_quota_mb,
            "allow_user_prompt_storytelling": app_settings.allow_user_prompt_storytelling,
            "allow_user_prompt_cognition": app_settings.allow_user_prompt_cognition,
            "allow_user_prompt_wizards": app_settings.allow_user_prompt_wizards,
            "settings_revision": app_settings.settings_revision,
        }
    if section_id == "chloromancer_settings":
        recent_runs = repo.list_chloromancer_runs(limit=5)
        return {
            "chloromancer_interval_minutes": app_settings.chloromancer_interval_minutes,
            "inactive_user_purge_days": app_settings.inactive_user_purge_days,
            "recent_runs": [
                {
                    "job_id": r.get("job_id"),
                    "trigger": r.get("trigger"),
                    "status": r.get("status"),
                    "items_affected": r.get("items_affected"),
                    "started_at": r.get("started_at"),
                    "finished_at": r.get("finished_at"),
                }
                for r in recent_runs
            ],
        }
    if section_id == "embeddings_summary":
        emb = app_settings.embedding_profile
        return {
            "mode": emb.mode,
            "model": emb.model,
            "dimensions": emb.dimensions,
            "provider_id": emb.provider_id,
            "stale_entries": repo.vector_store.count_stale_entries(),
        }
    raise KeyError(f"Unknown config section '{section_id}'.")


def read_config_section(
    section_id: str,
    *,
    user: UserProfile,
    eff: Any,
    app_settings: AppSettings,
    repo: CantinaRepository,
    effective_dispatch_mode: str = "sequential",
    effective_disclosure_mode: str = "llm_intent",
) -> dict[str, Any]:
    """Read an allowlisted config section strictly enforced against caller role."""
    cleaned = section_id.strip()
    spec = get_config_section_spec(cleaned)
    if spec is None:
        raise KeyError(f"Unknown configuration section '{cleaned}'.")
    is_admin = user.role == "admin"
    if spec.min_role == "admin" and not is_admin:
        raise PermissionError("Administrator privileges are required to inspect this configuration section.")

    if cleaned == "profile_preferences":
        data = _read_profile_preferences(
            user=user,
            eff=eff,
            repo=repo,
            effective_dispatch_mode=effective_dispatch_mode,
            effective_disclosure_mode=effective_disclosure_mode,
        )
    elif cleaned == "user_model_settings":
        data = _read_user_model_settings(
            user=user,
            eff=eff,
            app_settings=app_settings,
            repo=repo,
        )
    elif cleaned == "user_capabilities":
        data = _read_user_capabilities(
            user=user,
            app_settings=app_settings,
            repo=repo,
        )
    else:
        data = _read_admin_section(
            cleaned,
            app_settings=app_settings,
            repo=repo,
        )

    return {
        "section": spec.id,
        "label": spec.label,
        "summary": spec.summary,
        "data": data,
    }
