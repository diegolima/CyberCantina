"""Health, Ollama status, runtime settings, and user model overrides router."""

from __future__ import annotations

import asyncio
import logging
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from app.auth import get_current_user, require_admin
from app.config import (
    DEFAULT_ACTOR_CONTEXT_SIZE,
    DEFAULT_CLERK_CONTEXT_SIZE,
    AppSettings,
    ModelProfile,
    ModelRoutingConfig,
    ModelRoutingRule,
    persist_settings,
    settings,
)
from app.db.vector_store import current_embedding_fingerprint
from app.dependencies import (
    _finalize_routing_config,
    get_effective_agent_dispatch_mode,
    get_effective_persona_disclosure_mode,
    get_repo,
    resolve_effective_models,
)
from app.engine.llm_client import ContentFilterBlockedError, OllamaStatusResponse, query_ollama_status
from app.engine.model_router import (
    classify_routing_standalone,
    get_llm_scorable_rules,
    match_fast_trigger,
    select_winning_rule,
)
from app.providers.local_relay import relay_tab_context, relay_user_context
from app.providers.probe import ProbeRateLimited, probe_service
from app.providers.resolver import ProviderUnavailableError, resolve_endpoint
from app.providers.settings_service import (
    CredentialPurgeRequiredError,
    apply_settings,
    reconcile_single_user_behavior_after_admin_save,
    strip_redundant_behavior_overrides,
)
from app.security.log_sanitize import sanitize_log_value
from app.security.url_policy import UrlBlockedError, assert_url_allowed, normalize_base_url
from app.schemas.auth import (
    EffectiveWarning,
    ProfileModelSettingsResponse,
    UserModelSettingsPayload,
    UserProfile,
)
from app.schemas.routing import (
    RoutingTestRequest,
    RoutingTestResponse,
    RuleClassificationScore,
)

logger = logging.getLogger("cybercantina.routers.settings")
router = APIRouter(tags=["settings"])


@router.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "cybercantina-backend"}


class SettingsUpdateResponse(AppSettings):
    """Settings echoed back after an admin save, with embedding-space change information."""

    embedding_reindex_required: bool = False
    stale_embedding_entries: int = 0


def _redacted_for_user(source: AppSettings) -> AppSettings:
    """Non-admin view: no filesystem paths and no endpoint URLs (credentials are never serialized)."""
    public = source.model_copy(deep=True)
    public.db_path = ""
    public.media_dir = ""
    for profile in (public.actor_profile, public.clerk_profile, public.embedding_profile):
        profile.base_url = ""
    if public.chapter_actor_profile is not None:
        public.chapter_actor_profile.base_url = ""
    if public.model_routing.classifier_profile is not None:
        public.model_routing.classifier_profile.base_url = ""
    for rule in public.model_routing.rules:
        rule.actor_profile.base_url = ""
        if rule.clerk_profile is not None:
            rule.clerk_profile.base_url = ""
    return public


@router.get("/api/ollama/status", response_model=OllamaStatusResponse)
async def get_ollama_status(
    base_url: str | None = None,
    provider_id: str | None = None,
    current_user: UserProfile = Depends(get_current_user),
) -> OllamaStatusResponse:
    """Legacy status endpoint. Prefer ``/api/providers/{id}/probe``.

    * ``base_url`` (admin only, subject to the outbound URL policy) probes an arbitrary server.
    * ``provider_id`` probes a provider visible to the caller.
    * neither: status of the caller's effective Actor endpoint.
    """
    if base_url:
        if current_user.role != "admin":
            raise HTTPException(
                status_code=403,
                detail="Administrator privileges required to probe custom Ollama endpoints.",
            )
        try:
            await assert_url_allowed(normalize_base_url(base_url), allow_private=True)
        except UrlBlockedError as exc:
            logger.warning("Blocked Ollama probe URL: %s", sanitize_log_value(str(exc)))
            raise HTTPException(status_code=422, detail=exc.user_message) from exc
        return await query_ollama_status(base_url)
    if provider_id:
        record = get_repo().providers.get(provider_id)
        if record is None or (record.scope == "user" and record.owner_id != current_user.id):
            raise HTTPException(status_code=404, detail="Provider not found.")
        if record.scope == "system" and current_user.role != "admin":
            raise HTTPException(
                status_code=403,
                detail="Only administrators can check system providers.",
            )
        if current_user.role != "admin":
            try:
                probe_service.user_limiter.check(current_user.id)
            except ProbeRateLimited as exc:
                raise HTTPException(
                    status_code=429,
                    detail="Too many provider probe requests. Please wait and try again.",
                ) from exc
        probe_profile = ModelProfile(provider_id=provider_id)
        try:
            endpoint = resolve_endpoint(probe_profile, user_id=current_user.id, role="model")
        except ProviderUnavailableError as exc:
            logger.warning("Provider unavailable during probe: %s", sanitize_log_value(str(exc)))
            raise HTTPException(status_code=409, detail=exc.user_message) from exc
        assert endpoint is not None
        if record.type not in ("browser_ollama", "webgpu"):
            try:
                await assert_url_allowed(
                    normalize_base_url(endpoint.root_url, provider_type=record.type),
                    allow_private=(current_user.role == "admin" and not record.network_restricted),
                )
            except UrlBlockedError as exc:
                logger.warning("Blocked provider probe URL: %s", sanitize_log_value(str(exc)))
                raise HTTPException(status_code=422, detail=exc.user_message) from exc
        resp = await query_ollama_status(endpoint.root_url, bearer_token=endpoint.bearer_token)
        return resp if current_user.role == "admin" else resp.model_copy(update={"ollama_root_url": ""})
    if current_user.role != "admin":
        try:
            probe_service.user_limiter.check(current_user.id)
        except ProbeRateLimited as exc:
            raise HTTPException(
                status_code=429,
                detail="Too many provider probe requests. Please wait and try again.",
            ) from exc
    eff = resolve_effective_models(current_user.id)
    if eff.actor.resolved is not None:
        if eff.actor.resolved.type not in ("browser_ollama", "webgpu"):
            try:
                await assert_url_allowed(
                    normalize_base_url(
                        eff.actor.resolved.root_url,
                        provider_type=eff.actor.resolved.type,
                    ),
                    allow_private=(
                        current_user.role == "admin"
                        or not eff.actor.resolved.network_restricted
                    ),
                )
            except UrlBlockedError as exc:
                logger.warning("Blocked actor probe URL: %s", sanitize_log_value(str(exc)))
                raise HTTPException(status_code=422, detail=exc.user_message) from exc
        resp = await query_ollama_status(
            eff.actor.resolved.root_url, bearer_token=eff.actor.resolved.bearer_token
        )
    else:
        resp = await query_ollama_status(eff.actor.base_url if eff.actor.provider_id is None else None)
    return resp if current_user.role == "admin" else resp.model_copy(update={"ollama_root_url": ""})


@router.get("/api/settings", response_model=AppSettings)
def get_settings(
    user: UserProfile = Depends(get_current_user),
) -> AppSettings:
    return settings if user.role == "admin" else _redacted_for_user(settings)


@router.put("/api/settings", response_model=SettingsUpdateResponse)
async def update_settings(
    updated: AppSettings,
    confirm_credential_purge: bool = Query(default=False),
    _admin: UserProfile = Depends(require_admin),
) -> SettingsUpdateResponse | JSONResponse:
    repo = get_repo()
    try:
        result = apply_settings(
            updated,
            repo.providers,
            persist=persist_settings,
            confirm_credential_purge=confirm_credential_purge,
        )
    except CredentialPurgeRequiredError as exc:
        msg = (
            f"Enabling Browser Only will purge stored credentials from "
            f"{exc.affected_providers} personal provider(s) across {exc.affected_users} user(s)."
        )
        return JSONResponse(
            status_code=409,
            content={
                "detail": {
                    "code": "user_credentials_purge_required",
                    "message": msg,
                    "affected_providers": exc.affected_providers,
                    "affected_users": exc.affected_users,
                }
            },
        )
    except HTTPException:
        raise
    except OSError as exc:
        logger.error("Could not persist settings: %s", exc)
        raise HTTPException(status_code=500, detail="Settings could not be saved to disk.") from exc
    if result.purged_provider_ids:
        for pid in result.purged_provider_ids:
            probe_service.invalidate(pid)
        await asyncio.to_thread(repo.providers.compact_after_purge)
    reconcile_single_user_behavior_after_admin_save(
        repo, result.previous_settings, result.settings
    )
    logger.info("Updated global app settings")
    stale = repo.vector_store.count_stale_entries()
    payload = result.settings.model_dump()
    return SettingsUpdateResponse(
        **payload,
        embedding_reindex_required=stale > 0,
        stale_embedding_entries=stale,
    )


@router.get("/api/admin/embeddings/status")
def embedding_status(_admin: UserProfile = Depends(require_admin)) -> dict[str, object]:
    """Active embedding fingerprint and how many stored vectors belong to a different space."""
    return {
        "fingerprint": current_embedding_fingerprint(),
        "stale_entries": get_repo().vector_store.count_stale_entries(),
    }


@router.post("/api/admin/embeddings/reindex")
async def reindex_embeddings(_admin: UserProfile = Depends(require_admin)) -> dict[str, int]:
    """Re-embed all vectors not in the active embedding space."""
    updated = await get_repo().vector_store.reindex()
    return {"reindexed": updated}


def _with_role_context_default(profile: ModelProfile, fallback_ctx: int) -> ModelProfile:
    if profile.context_size is not None:
        return profile
    return profile.model_copy(update={"context_size": fallback_ctx})


def _public_profile(
    profile: ModelProfile, user: UserProfile, *, fallback_ctx: int | None = None
) -> ModelProfile:
    """Endpoint URLs are only for admins; everyone else identifies the endpoint by provider_id."""
    resolved = _with_role_context_default(profile, fallback_ctx) if fallback_ctx is not None else profile
    if user.role == "admin":
        return resolved
    return resolved.model_copy(update={"base_url": "", "resolved": None})


def _sanitize_user_profile(
    profile: ModelProfile,
    role: str,
    user: UserProfile,
    default: ModelProfile,
    *,
    preserve_none_context: bool = False,
    require_provider: bool = False,
) -> ModelProfile:
    """Users choose provider + model + sampling only, never URLs or keys.

    Legacy connection fields are overwritten with the system defaults (closing a direct-URL SSRF
    path), a missing provider inherits the system default's unless ``require_provider`` is True,
    and the provider must be visible to the caller right now.
    """
    fallback_ctx = (
        default.context_size
        or (DEFAULT_ACTOR_CONTEXT_SIZE if role == "actor" else DEFAULT_CLERK_CONTEXT_SIZE)
    )
    resolved_provider_id = profile.provider_id if require_provider else (profile.provider_id or default.provider_id)
    if require_provider and not resolved_provider_id:
        raise HTTPException(
            status_code=422,
            detail=f"Please select a provider for {role}.",
        )
    if require_provider and not profile.model.strip():
        raise HTTPException(
            status_code=422,
            detail=f"Please select a model for {role}.",
        )
    resolved_ctx = (
        profile.context_size
        if (preserve_none_context or profile.context_size is not None)
        else fallback_ctx
    )
    clean = profile.model_copy(
        update={
            "base_url": default.base_url,
            "api_key": default.api_key,
            "resolved": None,
            "provider_id": resolved_provider_id,
            "context_size": resolved_ctx,
        }
    )
    if clean.provider_id:
        try:
            resolve_endpoint(clean, user_id=user.id, role=role)
        except ProviderUnavailableError as exc:
            raise HTTPException(
                status_code=422,
                detail=f"The selected {role} provider is not available to you ({exc.code}).",
            ) from exc
    return clean


def _public_routing_config(
    config: ModelRoutingConfig, user: UserProfile
) -> ModelRoutingConfig:
    """Redact endpoint URLs on all nested routing profiles for non-admin responses."""
    classifier_pub = (
        _public_profile(
            config.classifier_profile,
            user,
            fallback_ctx=settings.clerk_profile.context_size or DEFAULT_CLERK_CONTEXT_SIZE,
        )
        if config.classifier_profile is not None
        else None
    )
    rules_pub: list[ModelRoutingRule] = []
    for rule in config.rules:
        actor_pub = _public_profile(
            rule.actor_profile,
            user,
            fallback_ctx=settings.actor_profile.context_size or DEFAULT_ACTOR_CONTEXT_SIZE,
        )
        clerk_pub = (
            _public_profile(
                rule.clerk_profile,
                user,
                fallback_ctx=settings.clerk_profile.context_size or DEFAULT_CLERK_CONTEXT_SIZE,
            )
            if rule.clerk_profile is not None
            else None
        )
        rules_pub.append(
            rule.model_copy(update={"actor_profile": actor_pub, "clerk_profile": clerk_pub})
        )
    return config.model_copy(
        update={"classifier_profile": classifier_pub, "rules": rules_pub}
    )


def _sanitize_user_routing_config(
    config: ModelRoutingConfig, user: UserProfile
) -> ModelRoutingConfig:
    """Sanitize all nested profiles inside a user-supplied or draft ModelRoutingConfig."""
    classifier_clean = (
        _sanitize_user_profile(
            config.classifier_profile,
            "routing_classifier",
            user,
            settings.clerk_profile,
        )
        if config.classifier_profile is not None
        else None
    )
    cleaned_rules: list[ModelRoutingRule] = []
    for rule in config.rules:
        actor_clean = _sanitize_user_profile(
            rule.actor_profile,
            "routing_actor",
            user,
            settings.actor_profile,
        )
        clerk_clean = (
            _sanitize_user_profile(
                rule.clerk_profile,
                "routing_clerk",
                user,
                settings.clerk_profile,
            )
            if rule.clerk_profile is not None
            else None
        )
        cleaned_rules.append(
            rule.model_copy(
                update={
                    "actor_profile": actor_clean,
                    "clerk_profile": clerk_clean,
                }
            )
        )
    return config.model_copy(
        update={
            "classifier_profile": classifier_clean,
            "rules": cleaned_rules,
        }
    )


@router.get("/api/profile/models", response_model=ProfileModelSettingsResponse)
def get_profile_models(
    current_user: UserProfile = Depends(get_current_user),
) -> ProfileModelSettingsResponse:
    repo = get_repo()
    single_user = repo.is_single_user_passwordless_mode()
    user_override = repo.get_user_model_settings(current_user.id)
    eff = resolve_effective_models(current_user.id)
    eff_dispatch = get_effective_agent_dispatch_mode(current_user.id)
    eff_pdm = get_effective_persona_disclosure_mode(current_user.id)
    has_override = user_override is not None and (
        (not single_user and user_override.actor_profile is not None)
        or (not single_user and user_override.clerk_profile is not None)
        or user_override.working_memory_turns is not None
        or user_override.active_prompt_preset_id is not None
        or user_override.max_scene_flags is not None
        or user_override.agent_dispatch_mode is not None
        or user_override.persona_disclosure_mode not in (None, "llm_intent")
        or (not single_user and user_override.clerk_mirrors_actor is not None)
        or user_override.min_working_memory_turns is not None
        or user_override.lod_summary_chunks is not None
        or user_override.lod_importance_bonus is not None
        or user_override.zone2_budget_share_pct is not None
        or user_override.recall_budget_prose_tokens is not None
        or user_override.recall_budget_cognition_tokens is not None
        or user_override.gm_model_role is not None
        or user_override.gm_temperature is not None
        or user_override.gm_max_tokens is not None
        or user_override.gm_tools_enabled is not None
        or user_override.gm_reasoning_effort is not None
        or user_override.chapter_max_tokens is not None
        or user_override.chapter_context_size is not None
        or user_override.chapter_temperature is not None
        or (not single_user and user_override.chapter_actor_profile is not None)
        or (not single_user and user_override.model_routing is not None)
    )
    actor_ctx_fallback = settings.actor_profile.context_size or DEFAULT_ACTOR_CONTEXT_SIZE
    clerk_ctx_fallback = settings.clerk_profile.context_size or DEFAULT_CLERK_CONTEXT_SIZE
    return ProfileModelSettingsResponse(
        allow_user_model_overrides=settings.allow_user_model_overrides,
        allow_user_providers=settings.allow_user_providers,
        provider_credential_store=settings.provider_credential_store,
        warnings=eff.warnings,
        has_override=has_override,
        effective_actor_profile=_public_profile(eff.actor, current_user, fallback_ctx=actor_ctx_fallback),
        effective_clerk_profile=_public_profile(eff.clerk, current_user, fallback_ctx=clerk_ctx_fallback),
        effective_working_memory_turns=eff.working_memory_turns,
        effective_max_scene_flags=eff.max_scene_flags,
        effective_agent_dispatch_mode=eff_dispatch,
        effective_persona_disclosure_mode=eff_pdm,
        effective_clerk_mirrors_actor=eff.clerk_mirrors_actor,
        effective_min_working_memory_turns=eff.min_working_memory_turns,
        effective_lod_summary_chunks=eff.lod_summary_chunks,
        effective_lod_importance_bonus=eff.lod_importance_bonus,
        effective_zone2_budget_share_pct=eff.zone2_budget_share_pct,
        effective_recall_budget_prose_tokens=eff.recall_budget_prose_tokens,
        effective_recall_budget_cognition_tokens=eff.recall_budget_cognition_tokens,
        effective_gm_model_role=eff.gm_model_role,
        effective_gm_temperature=eff.gm_temperature,
        effective_gm_max_tokens=eff.gm_max_tokens,
        effective_gm_tools_enabled=eff.gm_tools_enabled,
        effective_gm_reasoning_effort=eff.gm_reasoning_effort,
        effective_chapter_actor_profile=(
            _public_profile(eff.chapter_actor_profile, current_user)
            if eff.chapter_actor_profile is not None
            else None
        ),
        effective_chapter_max_tokens=eff.chapter_max_tokens,
        effective_chapter_context_size=eff.chapter_context_size,
        effective_chapter_temperature=eff.chapter_temperature,
        effective_model_routing=_public_routing_config(eff.model_routing, current_user),
        user_actor_profile=(
            _public_profile(user_override.actor_profile, current_user, fallback_ctx=actor_ctx_fallback)
            if not single_user and user_override and user_override.actor_profile
            else None
        ),
        user_clerk_profile=(
            _public_profile(user_override.clerk_profile, current_user, fallback_ctx=clerk_ctx_fallback)
            if not single_user and user_override and user_override.clerk_profile
            else None
        ),
        user_working_memory_turns=user_override.working_memory_turns if user_override else None,
        user_max_scene_flags=user_override.max_scene_flags if user_override else None,
        user_agent_dispatch_mode=user_override.agent_dispatch_mode if user_override else None,
        user_persona_disclosure_mode=(
            user_override.persona_disclosure_mode
            if (user_override and user_override.persona_disclosure_mode not in (None, "llm_intent"))
            else None
        ),
        user_clerk_mirrors_actor=(
            user_override.clerk_mirrors_actor if not single_user and user_override else None
        ),
        user_min_working_memory_turns=user_override.min_working_memory_turns if user_override else None,
        user_lod_summary_chunks=user_override.lod_summary_chunks if user_override else None,
        user_lod_importance_bonus=user_override.lod_importance_bonus if user_override else None,
        user_zone2_budget_share_pct=user_override.zone2_budget_share_pct if user_override else None,
        user_recall_budget_prose_tokens=user_override.recall_budget_prose_tokens if user_override else None,
        user_recall_budget_cognition_tokens=user_override.recall_budget_cognition_tokens if user_override else None,
        user_gm_model_role=user_override.gm_model_role if user_override else None,
        user_gm_temperature=user_override.gm_temperature if user_override else None,
        user_gm_max_tokens=user_override.gm_max_tokens if user_override else None,
        user_gm_tools_enabled=user_override.gm_tools_enabled if user_override else None,
        user_gm_reasoning_effort=user_override.gm_reasoning_effort if user_override else None,
        user_chapter_actor_profile=(
            _public_profile(user_override.chapter_actor_profile, current_user)
            if not single_user and user_override and user_override.chapter_actor_profile is not None
            else None
        ),
        user_chapter_max_tokens=user_override.chapter_max_tokens if user_override else None,
        user_chapter_context_size=user_override.chapter_context_size if user_override else None,
        user_chapter_temperature=user_override.chapter_temperature if user_override else None,
        user_model_routing=(
            _public_routing_config(user_override.model_routing, current_user)
            if not single_user and user_override and user_override.model_routing is not None
            else None
        ),
        active_prompt_preset_id=user_override.active_prompt_preset_id if user_override else None,
        default_actor_profile=_public_profile(settings.actor_profile, current_user, fallback_ctx=actor_ctx_fallback),
        default_clerk_profile=_public_profile(settings.clerk_profile, current_user, fallback_ctx=clerk_ctx_fallback),
        default_working_memory_turns=settings.memory_config.working_memory_turns,
        default_max_scene_flags=settings.memory_config.max_scene_flags,
        default_agent_dispatch_mode=settings.agent_dispatch_mode,
        default_persona_disclosure_mode="llm_intent",
        default_clerk_mirrors_actor=settings.clerk_mirrors_actor,
        default_min_working_memory_turns=settings.memory_config.min_working_memory_turns,
        default_lod_summary_chunks=settings.memory_config.lod_summary_chunks,
        default_lod_importance_bonus=settings.memory_config.lod_importance_bonus,
        default_zone2_budget_share_pct=settings.memory_config.zone2_budget_share_pct,
        default_recall_budget_prose_tokens=settings.memory_config.recall_budget_prose_tokens,
        default_recall_budget_cognition_tokens=settings.memory_config.recall_budget_cognition_tokens,
        default_gm_model_role=settings.gm_model_role,
        default_gm_temperature=settings.gm_temperature,
        default_gm_max_tokens=settings.gm_max_tokens,
        default_gm_tools_enabled=settings.gm_tools_enabled,
        default_gm_reasoning_effort=settings.gm_reasoning_effort,
        default_chapter_actor_profile=(
            _public_profile(settings.chapter_actor_profile, current_user)
            if settings.chapter_actor_profile is not None
            else None
        ),
        default_chapter_max_tokens=settings.chapter_max_tokens,
        default_chapter_context_size=settings.chapter_context_size,
        default_chapter_temperature=settings.chapter_temperature,
        default_model_routing=_public_routing_config(settings.model_routing, current_user),
        default_embedding_profile=(
            settings.embedding_profile
            if current_user.role == "admin"
            else settings.embedding_profile.model_copy(update={"base_url": ""})
        ),
    )


@router.put("/api/profile/models", response_model=ProfileModelSettingsResponse)
def update_profile_models(
    payload: UserModelSettingsPayload,
    current_user: UserProfile = Depends(get_current_user),
) -> ProfileModelSettingsResponse:
    if not settings.allow_user_model_overrides and not settings.allow_user_providers and current_user.role != "admin":
        if (
            payload.actor_profile is not None
            or payload.clerk_profile is not None
            or payload.chapter_actor_profile is not None
            or payload.model_routing is not None
        ):
            raise HTTPException(
                status_code=403,
                detail="Per-user model overrides are currently disabled by the system administrator.",
            )
    repo = get_repo()
    if payload.active_prompt_preset_id:
        preset = repo.get_prompt_preset(payload.active_prompt_preset_id)
        if not preset or (
            not preset.is_builtin
            and preset.owner_id
            and preset.owner_id != current_user.id
        ):
            raise HTTPException(
                status_code=404,
                detail=f"Preset '{payload.active_prompt_preset_id}' not found or access denied.",
            )
    if repo.is_single_user_passwordless_mode():
        # In single-user mode, global AppSettings is the sole authority for model roles and routing.
        payload.actor_profile = None
        payload.clerk_profile = None
        payload.chapter_actor_profile = None
        payload.clerk_mirrors_actor = None
        payload.model_routing = None
    if payload.actor_profile is not None:
        payload.actor_profile = _sanitize_user_profile(
            payload.actor_profile, "actor", current_user, settings.actor_profile
        )
    if payload.clerk_profile is not None:
        payload.clerk_profile = _sanitize_user_profile(
            payload.clerk_profile, "clerk", current_user, settings.clerk_profile
        )
    if payload.chapter_actor_profile is not None:
        payload.chapter_actor_profile = _sanitize_user_profile(
            payload.chapter_actor_profile,
            "chapter_actor",
            current_user,
            settings.actor_profile,
            preserve_none_context=True,
            require_provider=True,
        )
    if payload.model_routing is not None:
        payload.model_routing = _sanitize_user_routing_config(
            payload.model_routing, current_user
        )
    if payload.active_prompt_preset_id is None:
        existing = repo.get_user_model_settings(current_user.id)
        if existing and existing.active_prompt_preset_id:
            payload.active_prompt_preset_id = existing.active_prompt_preset_id
    payload = strip_redundant_behavior_overrides(payload, settings)
    repo.save_user_model_settings(current_user.id, payload)
    return get_profile_models(current_user=current_user)


@router.delete("/api/profile/models", response_model=ProfileModelSettingsResponse)
def reset_profile_models(
    current_user: UserProfile = Depends(get_current_user),
) -> ProfileModelSettingsResponse:
    repo = get_repo()
    repo.delete_user_model_settings(current_user.id)
    return get_profile_models(current_user=current_user)


@router.post("/api/routing/test", response_model=RoutingTestResponse)
async def test_model_routing(
    payload: RoutingTestRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> RoutingTestResponse:
    """Dry-run situational model routing against effective or draft rules."""
    eff = resolve_effective_models(current_user.id)
    if payload.draft_config is not None:
        if (
            not settings.allow_user_model_overrides
            and not settings.allow_user_providers
            and current_user.role != "admin"
        ):
            raise HTTPException(
                status_code=403,
                detail="Per-user model overrides are currently disabled by the system administrator.",
            )
        sanitized = _sanitize_user_routing_config(payload.draft_config, current_user)
        draft_warnings: list[EffectiveWarning] = []
        routing_config = _finalize_routing_config(
            sanitized,
            user_id=current_user.id,
            from_user=True,
            default_actor=settings.actor_profile,
            warnings=draft_warnings,
        )
    else:
        routing_config = eff.model_routing

    if not any(r.enabled for r in routing_config.rules):
        return RoutingTestResponse(
            winning_rule_id=None,
            winning_rule_name=None,
            source="primary",
            scores=[],
            latency_ms=0,
            classifier_model=(
                routing_config.classifier_profile.model
                if routing_config.classifier_profile is not None
                else eff.clerk.model
            ),
            warning="No enabled routing rules configured.",
        )

    fast_match = match_fast_trigger(
        routing_config.rules,
        user_message=payload.user_message,
        narrative_mode=payload.narrative_mode,
    )
    if fast_match is not None:
        rule, reason = fast_match
        return RoutingTestResponse(
            winning_rule_id=rule.id,
            winning_rule_name=rule.name,
            source="fast_trigger",
            scores=[
                RuleClassificationScore(rule_id=rule.id, confidence=1.0, reason=reason[:200])
            ],
            latency_ms=0,
            classifier_model="fast-trigger",
        )

    scorable = get_llm_scorable_rules(routing_config.rules)
    classifier_prof = routing_config.classifier_profile or eff.clerk
    if not scorable:
        return RoutingTestResponse(
            winning_rule_id=None,
            winning_rule_name=None,
            source="primary",
            scores=[],
            latency_ms=0,
            classifier_model=classifier_prof.model,
            warning="Enabled rules have no natural-language conditions; only fast-triggers apply.",
        )

    repo = get_repo()
    effective_prompts = repo.resolve_effective_prompts(user_id=current_user.id)
    tab_id = relay_tab_context.get()
    user_tok = relay_user_context.set(current_user.id)
    tab_tok = relay_tab_context.set(tab_id)
    try:
        try:
            scores, latency_ms, clf_warning = await classify_routing_standalone(
                user_message=payload.user_message,
                rules=scorable,
                classifier_profile=classifier_prof,
                recent_turns_excerpt=payload.recent_turns_excerpt,
                narrative_mode=payload.narrative_mode,
                prompt_template=effective_prompts.get("routing_classifier_system"),
            )
        except ContentFilterBlockedError:
            return RoutingTestResponse(
                winning_rule_id=None,
                winning_rule_name=None,
                source="primary",
                scores=[],
                latency_ms=0,
                classifier_model=classifier_prof.model,
                warning="The classifier model's safety filter blocked the sample input.",
            )
    finally:
        relay_tab_context.reset(tab_tok)
        relay_user_context.reset(user_tok)

    winning_rule, _winning_score = select_winning_rule(routing_config.rules, scores)
    return RoutingTestResponse(
        winning_rule_id=winning_rule.id if winning_rule is not None else None,
        winning_rule_name=winning_rule.name if winning_rule is not None else None,
        source="classifier_standalone" if winning_rule is not None else "primary",
        scores=scores,
        latency_ms=latency_ms,
        classifier_model=classifier_prof.model,
        warning=clf_warning,
    )
