"""Shared dependency injection, configuration resolution, and media utilities."""

from __future__ import annotations

import dataclasses
import io
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, Request, Response, UploadFile
from PIL import Image

from app.auth import (
    SESSION_COOKIE_NAME,
    SESSION_IDLE_TIMEOUT_SECONDS,
    generate_session_token,
)
from app.config import (
    DEFAULT_ACTOR_CONTEXT_SIZE,
    DEFAULT_CLERK_CONTEXT_SIZE,
    AgentDispatchMode,
    ModelProfile,
    ModelRoutingConfig,
    ModelRoutingRule,
    settings,
)
from app.db.repository import CantinaRepository
from app.providers.resolver import ProviderUnavailableError, attach_endpoint, resolve_endpoint
from app.schemas.auth import AuthSessionResponse, EffectiveWarning, UserProfile
from app.security.media_path import (
    PathTraversalError,
    safe_resolve_asset_file_path,
    safe_resolve_character_media_dir,
    safe_resolve_media_file_path,
    safe_resolve_persona_media_file_path,
    safe_resolve_public_character_media_file_path,
    safe_resolve_world_media_file_path,
)
from app.security.transport import resolve_client_ip, should_set_secure_cookie

logger = logging.getLogger("cybercantina.dependencies")


def get_repo() -> CantinaRepository:
    """Return a CantinaRepository instance configured with the active database and media paths."""
    return CantinaRepository(settings.db_path, media_dir=settings.media_dir)


def run_entity_pruner() -> dict[str, list[str] | int]:
    """Prune unreferenced pending_deletion characters/worlds and orphaned persona media files."""
    repo = get_repo()
    pruned_chars = repo.prune_pending_deletion_characters()
    pruned_worlds = repo.prune_pending_deletion_worlds()
    pruned_persona_media = repo.prune_orphaned_persona_media()
    if pruned_chars or pruned_worlds or pruned_persona_media:
        logger.info(
            "Pruned entities: %d characters, %d worlds, %d persona media files",
            len(pruned_chars),
            len(pruned_worlds),
            pruned_persona_media,
        )
    return {
        "pruned_characters": pruned_chars,
        "pruned_worlds": pruned_worlds,
        "pruned_persona_media": pruned_persona_media,
    }


@dataclass
class EffectiveModels:
    """Fully resolved model configuration for one user, plus reasons any override was not honored."""

    actor: ModelProfile
    clerk: ModelProfile
    working_memory_turns: int
    max_scene_flags: int
    clerk_mirrors_actor: bool
    warnings: list[EffectiveWarning] = field(default_factory=list)
    min_working_memory_turns: int = 4
    lod_summary_chunks: int = 6
    lod_importance_bonus: int = 2
    zone2_budget_share_pct: int = 45
    recall_budget_prose_tokens: int = 450
    recall_budget_cognition_tokens: int = 450
    gm_model_role: Literal["primary", "clerk"] = "primary"
    gm_temperature: float = 0.5
    gm_max_tokens: int = 1024
    gm_tools_enabled: bool = False
    chapter_max_tokens: int = 4096
    chapter_context_size: int | None = None
    chapter_temperature: float = 0.7
    has_recall_prose_override: bool = False
    model_routing: ModelRoutingConfig = field(default_factory=ModelRoutingConfig)


def _finalize_profile(
    profile: ModelProfile,
    role: str,
    *,
    user_id: str | None,
    from_user: bool,
    default: ModelProfile,
    warnings: list[EffectiveWarning],
) -> ModelProfile:
    """Attach the resolved endpoint. Invalid *user* overrides fall back to the system default
    (with a warning); invalid *system* defaults are left unresolved and fail loudly at call time
    rather than being silently re-pointed to another provider."""
    if from_user and not profile.provider_id and default.provider_id:
        warnings.append(EffectiveWarning(role=role, code="missing_provider"))  # type: ignore[arg-type]
        return _finalize_profile(default, role, user_id=None, from_user=False, default=default, warnings=warnings)
    try:
        endpoint = resolve_endpoint(profile, user_id=user_id if from_user else None, role=role)
        if endpoint is not None and user_id is not None and endpoint.caller_user_id is None:
            endpoint = dataclasses.replace(endpoint, caller_user_id=user_id)
        return attach_endpoint(profile, endpoint)
    except ProviderUnavailableError as exc:
        if not from_user:
            logger.warning("System %s provider unavailable: %s", role, exc)
            return profile
        warnings.append(EffectiveWarning(role=role, code=exc.code, provider_id=exc.provider_id))  # type: ignore[arg-type]
        return _finalize_profile(default, role, user_id=None, from_user=False, default=default, warnings=warnings)


def _finalize_routing_profile(
    profile: ModelProfile,
    role: Literal["routing_classifier", "routing_actor", "routing_clerk"],
    *,
    user_id: str | None,
    from_user: bool,
    default_actor: ModelProfile,
    warnings: list[EffectiveWarning],
    detail: str | None = None,
) -> ModelProfile:
    """Resolve a routing rule or classifier profile without silently substituting Primary."""
    if from_user and not profile.provider_id and default_actor.provider_id:
        warnings.append(EffectiveWarning(role=role, code="missing_provider", detail=detail))
        return profile.model_copy(update={"resolved": None})
    try:
        endpoint = resolve_endpoint(profile, user_id=user_id if from_user else None, role=role)
        if endpoint is not None and user_id is not None and endpoint.caller_user_id is None:
            endpoint = dataclasses.replace(endpoint, caller_user_id=user_id)
        return attach_endpoint(profile, endpoint)
    except ProviderUnavailableError as exc:
        if not from_user:
            logger.warning("System %s provider unavailable: %s", role, exc)
        else:
            warnings.append(
                EffectiveWarning(
                    role=role,
                    code=exc.code,
                    provider_id=exc.provider_id,
                    detail=detail,
                )
            )
        return profile.model_copy(update={"resolved": None})


def _finalize_routing_config(
    routing_src: ModelRoutingConfig,
    *,
    user_id: str | None,
    from_user: bool,
    default_actor: ModelProfile,
    warnings: list[EffectiveWarning],
) -> ModelRoutingConfig:
    """Resolve all nested endpoints inside a ModelRoutingConfig."""
    classifier_prof = (
        _finalize_routing_profile(
            routing_src.classifier_profile,
            "routing_classifier",
            user_id=user_id,
            from_user=from_user,
            default_actor=default_actor,
            warnings=warnings,
            detail="Classifier",
        )
        if routing_src.classifier_profile is not None
        else None
    )
    resolved_rules: list[ModelRoutingRule] = []
    for rule in routing_src.rules:
        actor_prof = _finalize_routing_profile(
            rule.actor_profile,
            "routing_actor",
            user_id=user_id,
            from_user=from_user,
            default_actor=default_actor,
            warnings=warnings,
            detail=rule.name,
        )
        clerk_prof = (
            _finalize_routing_profile(
                rule.clerk_profile,
                "routing_clerk",
                user_id=user_id,
                from_user=from_user,
                default_actor=default_actor,
                warnings=warnings,
                detail=rule.name,
            )
            if rule.clerk_profile is not None
            else None
        )
        resolved_rules.append(
            rule.model_copy(update={"actor_profile": actor_prof, "clerk_profile": clerk_prof})
        )
    return routing_src.model_copy(
        update={
            "classifier_profile": classifier_prof,
            "rules": resolved_rules,
        }
    )


def _normalize_host_url(url: str | None) -> str:
    """Normalize a base URL to scheme://host[:port] collapsing loopback aliases."""
    if not url:
        return ""
    cleaned = url.strip().lower().rstrip("/")
    for suffix in ("/v1", "/api"):
        if cleaned.endswith(suffix):
            cleaned = cleaned[: -len(suffix)].rstrip("/")
    for prefix in ("http://", "https://"):
        if cleaned.startswith(prefix):
            scheme = prefix
            rest = cleaned[len(prefix) :]
            host_port = rest.split("/")[0]
            host = host_port.split(":")[0]
            port = (":" + host_port.split(":")[1]) if ":" in host_port else ""
            if host in ("127.0.0.1", "localhost", "0.0.0.0", "host.docker.internal"):
                return f"{scheme}localhost{port}"
            return f"{scheme}{host_port}"
    return cleaned


def normalize_model_tag(model_name: str) -> str:
    """Normalize an LLM model identifier for robust identity comparison (stripping tags like ':latest', whitespace, case)."""
    cleaned = (model_name or "").strip().lower()
    if cleaned.endswith(":latest"):
        cleaned = cleaned[: -len(":latest")].strip()
    return cleaned


def is_separate_clerk_model(
    actor: ModelProfile, clerk: ModelProfile, clerk_mirrors_actor: bool
) -> bool:
    """Verify whether Clerk and Actor use genuinely separate models on their resolved endpoints."""
    if clerk_mirrors_actor:
        return False

    actor_tag = normalize_model_tag(actor.model)
    clerk_tag = normalize_model_tag(clerk.model)
    if actor_tag != clerk_tag:
        return True

    actor_endpoint = actor.resolved.root_url if actor.resolved else (actor.base_url or "")
    clerk_endpoint = clerk.resolved.root_url if clerk.resolved else (clerk.base_url or "")
    actor_host = _normalize_host_url(actor_endpoint)
    clerk_host = _normalize_host_url(clerk_endpoint)

    if actor_host and clerk_host and actor_host != clerk_host:
        return True

    return False


def resolve_effective_models(user_id: str | None) -> EffectiveModels:
    """Resolve effective models for a user: overrides (when allowed), clerk mirroring, endpoints."""
    default_actor = settings.actor_profile
    default_clerk = settings.clerk_profile
    wm_turns = settings.memory_config.working_memory_turns
    max_flags = settings.memory_config.max_scene_flags
    mirror = settings.clerk_mirrors_actor
    min_wm_turns = settings.memory_config.min_working_memory_turns
    lod_chunks = settings.memory_config.lod_summary_chunks
    lod_bonus = settings.memory_config.lod_importance_bonus
    z2_share = settings.memory_config.zone2_budget_share_pct
    recall_prose = settings.memory_config.recall_budget_prose_tokens
    recall_cog = settings.memory_config.recall_budget_cognition_tokens
    gm_role: Literal["primary", "clerk"] = settings.gm_model_role
    gm_temp = settings.gm_temperature
    gm_tokens = settings.gm_max_tokens
    gm_tools = settings.gm_tools_enabled
    chap_tokens = settings.chapter_max_tokens
    chap_ctx = settings.chapter_context_size
    chap_temp = settings.chapter_temperature

    if user_id:
        repo = get_repo()
        single_user = repo.is_single_user_passwordless_mode()
        user_settings = (
            repo.get_user_model_settings(user_id)
            if (single_user or settings.allow_user_model_overrides or settings.allow_user_providers)
            else None
        )
    else:
        single_user = False
        user_settings = None
    actor_src, clerk_src = default_actor, default_clerk
    routing_src = settings.model_routing
    actor_from_user = clerk_from_user = routing_from_user = False
    has_recall_prose_override = False
    if user_settings:
        if not single_user:
            if user_settings.actor_profile is not None:
                actor_src, actor_from_user = user_settings.actor_profile, True
            if user_settings.clerk_profile is not None:
                clerk_src, clerk_from_user = user_settings.clerk_profile, True
            if user_settings.model_routing is not None:
                routing_src, routing_from_user = user_settings.model_routing, True
            if user_settings.clerk_mirrors_actor is not None:
                mirror = user_settings.clerk_mirrors_actor
        if user_settings.working_memory_turns is not None:
            wm_turns = user_settings.working_memory_turns
        if user_settings.max_scene_flags is not None:
            max_flags = user_settings.max_scene_flags
        if user_settings.min_working_memory_turns is not None:
            min_wm_turns = user_settings.min_working_memory_turns
        if user_settings.lod_summary_chunks is not None:
            lod_chunks = user_settings.lod_summary_chunks
        if user_settings.lod_importance_bonus is not None:
            lod_bonus = user_settings.lod_importance_bonus
        if user_settings.zone2_budget_share_pct is not None:
            z2_share = user_settings.zone2_budget_share_pct
        if user_settings.recall_budget_prose_tokens is not None:
            recall_prose = user_settings.recall_budget_prose_tokens
            has_recall_prose_override = True
        if user_settings.recall_budget_cognition_tokens is not None:
            recall_cog = user_settings.recall_budget_cognition_tokens
        if user_settings.gm_model_role in ("primary", "clerk"):
            gm_role = user_settings.gm_model_role
        if user_settings.gm_temperature is not None:
            gm_temp = user_settings.gm_temperature
        if user_settings.gm_max_tokens is not None:
            gm_tokens = user_settings.gm_max_tokens
        if user_settings.gm_tools_enabled is not None:
            gm_tools = user_settings.gm_tools_enabled
        if user_settings.chapter_max_tokens is not None:
            chap_tokens = user_settings.chapter_max_tokens
        if user_settings.chapter_context_size is not None:
            chap_ctx = user_settings.chapter_context_size
        if user_settings.chapter_temperature is not None:
            chap_temp = user_settings.chapter_temperature

    warnings: list[EffectiveWarning] = []
    actor = _finalize_profile(
        actor_src, "actor", user_id=user_id, from_user=actor_from_user, default=default_actor, warnings=warnings
    )
    default_actor_ctx = default_actor.context_size or DEFAULT_ACTOR_CONTEXT_SIZE
    if actor.context_size is None:
        actor = actor.model_copy(update={"context_size": default_actor_ctx})

    if mirror:
        # Mirroring shares provider, model, and Ollama context window to avoid runner reload thrashing.
        clerk = clerk_src.model_copy(
            update={
                "provider_id": actor.provider_id,
                "model": actor.model,
                "base_url": actor.base_url,
                "api_key": actor.api_key,
                "resolved": actor.resolved,
                "run_on_cpu": False,
                "context_size": actor.context_size,
            }
        )
    else:
        clerk = _finalize_profile(
            clerk_src, "clerk", user_id=user_id, from_user=clerk_from_user, default=default_clerk, warnings=warnings
        )
        default_clerk_ctx = default_clerk.context_size or DEFAULT_CLERK_CONTEXT_SIZE
        if clerk.context_size is None:
            clerk = clerk.model_copy(update={"context_size": default_clerk_ctx})
        if not is_separate_clerk_model(actor, clerk, mirror):
            clerk = clerk.model_copy(
                update={
                    "run_on_cpu": False,
                    "context_size": actor.context_size,
                }
            )
    effective_routing = _finalize_routing_config(
        routing_src,
        user_id=user_id,
        from_user=routing_from_user,
        default_actor=default_actor,
        warnings=warnings,
    )
    return EffectiveModels(
        actor,
        clerk,
        wm_turns,
        max_flags,
        mirror,
        warnings,
        min_working_memory_turns=min_wm_turns,
        lod_summary_chunks=lod_chunks,
        lod_importance_bonus=lod_bonus,
        zone2_budget_share_pct=z2_share,
        recall_budget_prose_tokens=recall_prose,
        recall_budget_cognition_tokens=recall_cog,
        gm_model_role=gm_role,
        gm_temperature=gm_temp,
        gm_max_tokens=gm_tokens,
        gm_tools_enabled=gm_tools,
        chapter_max_tokens=chap_tokens,
        chapter_context_size=chap_ctx,
        chapter_temperature=chap_temp,
        has_recall_prose_override=has_recall_prose_override,
        model_routing=effective_routing,
    )


def resolve_gm_profile(eff: EffectiveModels) -> tuple[ModelProfile, Literal["primary", "clerk"]]:
    """Select the effective Actor or Clerk profile for GM Talk, overriding only temperature and max_tokens."""
    if eff.gm_model_role == "clerk" and not eff.clerk_mirrors_actor:
        base = eff.clerk
        effective_role: Literal["primary", "clerk"] = "clerk"
    else:
        base = eff.actor
        effective_role = "primary"
    return (
        base.model_copy(
            update={
                "temperature": eff.gm_temperature,
                "max_tokens": eff.gm_max_tokens,
            }
        ),
        effective_role,
    )


def resolve_chapter_profile(
    eff: EffectiveModels,
    *,
    actor_override: ModelProfile | None = None,
) -> ModelProfile:
    """Build the Actor (Prose) ModelProfile configured with dedicated chapter novelization limits."""
    base = actor_override or eff.actor
    ctx = eff.chapter_context_size if eff.chapter_context_size is not None else base.context_size
    return base.model_copy(
        update={
            "max_tokens": eff.chapter_max_tokens,
            "temperature": eff.chapter_temperature,
            "context_size": ctx,
        }
    )


def get_effective_user_model_settings(
    user_id: str | None,
) -> tuple[ModelProfile, ModelProfile, int, int]:
    """Resolve effective (actor_profile, clerk_profile, working_memory_turns, max_scene_flags) for a user.

    Thin adapter over :func:`resolve_effective_models` kept for existing call sites. Profiles
    returned here carry their resolved provider endpoint (when provider-backed).
    """
    eff = resolve_effective_models(user_id)
    return eff.actor, eff.clerk, eff.working_memory_turns, eff.max_scene_flags


def get_effective_agent_dispatch_mode(user_id: str | None) -> AgentDispatchMode:
    """Resolve effective agent_dispatch_mode ('sequential' or 'parallel') for a user."""
    default_mode = settings.agent_dispatch_mode
    if not user_id:
        return default_mode
    repo = get_repo()
    if not settings.allow_user_model_overrides and not repo.is_single_user_passwordless_mode():
        return default_mode
    user_settings = repo.get_user_model_settings(user_id)
    if user_settings and user_settings.agent_dispatch_mode in ("sequential", "parallel"):
        return user_settings.agent_dispatch_mode
    return default_mode


def get_effective_persona_disclosure_mode(user_id: str | None) -> str:
    """Resolve effective persona_disclosure_mode ('llm_intent' or 'token_matching') for a user."""
    default_mode = "llm_intent"
    if not user_id:
        return default_mode
    repo = get_repo()
    if not settings.allow_user_model_overrides and not repo.is_single_user_passwordless_mode():
        return default_mode
    user_settings = repo.get_user_model_settings(user_id)
    if user_settings and user_settings.persona_disclosure_mode in ("llm_intent", "token_matching", "hybrid"):
        return user_settings.persona_disclosure_mode
    return default_mode


def cookie_secure_for_request(request: Request) -> bool:
    """Return True when the session cookie should carry the Secure attribute for ``request``."""
    client_host = request.client.host if request.client else None
    return should_set_secure_cookie(request.url.scheme, request.headers, client_host)


def clear_session_cookie(response: Response, request: Request) -> None:
    """Clear the session cookie with matching attributes so HTTPS browsers expire it reliably."""
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=cookie_secure_for_request(request),
    )


async def read_upload_bytes_bounded(
    file: UploadFile, max_bytes: int = 20 * 1024 * 1024
) -> bytes:
    """Stream an UploadFile in 64 KB chunks, raising HTTP 413 as soon as ``max_bytes`` is exceeded."""
    buf = bytearray()
    while True:
        chunk = await file.read(65536)
        if not chunk:
            break
        if len(buf) + len(chunk) > max_bytes:
            max_mb = max_bytes / (1024 * 1024)
            raise HTTPException(
                status_code=413,
                detail=f"Uploaded file exceeds maximum allowed size ({max_mb:.0f} MB).",
            )
        buf.extend(chunk)
    return bytes(buf)


def issue_session_response(
    repo: CantinaRepository,
    user: UserProfile,
    request: Request,
    response: Response,
) -> AuthSessionResponse:
    """Issue a new session token, set the HttpOnly cookie, and return AuthSessionResponse."""
    raw_token, token_hash = generate_session_token()
    ua = request.headers.get("user-agent", "")
    peer_host = request.client.host if request.client else None
    ip = resolve_client_ip(request.headers, peer_host)
    repo.create_session(
        session_id_hash=token_hash,
        user_id=user.id,
        user_agent=ua,
        ip_address=ip,
    )
    repo.touch_user_login(user.id)
    refreshed_user = attach_user_media_stats(repo, repo.get_user_by_id(user.id))
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=cookie_secure_for_request(request),
        max_age=SESSION_IDLE_TIMEOUT_SECONDS * 30,
        path="/",
    )
    return AuthSessionResponse(
        token=raw_token,
        user=refreshed_user,
        single_user_mode=repo.is_single_user_passwordless_mode(),
    )


def safe_resolve_media_path(
    character_id: str,
    category: str,
    filename: str,
    *,
    media_dir: str | Path | None = None,
) -> Path:
    """Safely validate and resolve a media file path to prevent directory traversal."""
    base_dir = media_dir if media_dir is not None else settings.media_dir
    try:
        return safe_resolve_media_file_path(base_dir, character_id, category, filename)
    except PathTraversalError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def safe_resolve_persona_media_path(
    persona_id: str,
    category: str,
    filename: str,
    *,
    media_dir: str | Path | None = None,
) -> Path:
    """Safely validate and resolve a persona media file path to prevent directory traversal."""
    base_dir = media_dir if media_dir is not None else settings.media_dir
    try:
        return safe_resolve_persona_media_file_path(base_dir, persona_id, category, filename)
    except PathTraversalError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def safe_resolve_world_media_path(
    category: str,
    filename: str,
    *,
    media_dir: str | Path | None = None,
) -> Path:
    """Safely validate and resolve a world media file path to prevent directory traversal."""
    base_dir = media_dir if media_dir is not None else settings.media_dir
    try:
        return safe_resolve_world_media_file_path(base_dir, category, filename)
    except PathTraversalError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def safe_resolve_asset_path(
    category: str,
    filename: str,
    *,
    media_dir: str | Path | None = None,
) -> Path:
    """Safely validate and resolve an asset path within media_dir/assets/{category}."""
    base_dir = media_dir if media_dir is not None else settings.media_dir
    try:
        return safe_resolve_asset_file_path(base_dir, category, filename)
    except PathTraversalError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def enforce_upload_policy(user: UserProfile, category: str) -> None:
    """Enforce admin-configured image/video upload toggles (administrator accounts are exempt)."""
    if user.role == "admin":
        return
    if category == "image" and not settings.allow_image_uploads:
        raise HTTPException(
            status_code=403,
            detail="Image uploads are currently disabled by the server administrator.",
        )
    if category == "video" and not settings.allow_video_uploads:
        raise HTTPException(
            status_code=403,
            detail="Video uploads are currently disabled by the server administrator.",
        )


def safe_resolve_public_character_media_path(
    version_tag: str,
    seed_slug: str,
    category: str,
    filename: str,
    *,
    media_dir: str | Path | None = None,
) -> Path:
    """Safely validate and resolve a shared public character media file path."""
    base_dir = media_dir if media_dir is not None else settings.media_dir
    try:
        return safe_resolve_public_character_media_file_path(
            base_dir, version_tag, seed_slug, category, filename
        )
    except PathTraversalError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


_USER_MEDIA_LOCKS: dict[str, threading.Lock] = {}
_USER_MEDIA_LOCKS_GUARD = threading.Lock()


def get_user_media_lock(user_id: str) -> threading.Lock:
    """Return a per-user mutex serializing media quota checks and disk writes."""
    with _USER_MEDIA_LOCKS_GUARD:
        lock = _USER_MEDIA_LOCKS.get(user_id)
        if lock is None:
            lock = threading.Lock()
            _USER_MEDIA_LOCKS[user_id] = lock
        return lock


def get_character_media_bytes(media_dir: str, character_id: str) -> int:
    """Sum persisted file bytes inside a character's confined media directory."""
    try:
        c_dir = safe_resolve_character_media_dir(media_dir, character_id)
    except (PathTraversalError, ValueError):
        return 0
    if not c_dir.is_dir():
        return 0
    total = 0
    for item in c_dir.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                continue
    return total


def get_world_media_bytes(repo: CantinaRepository, user_id: str) -> int:
    """Sum persisted world media file bytes owned by ``user_id`` without double-counting CoW forks."""
    total = 0
    for category, filename in repo.list_user_world_media_files(user_id):
        try:
            fpath = safe_resolve_world_media_file_path(repo.media_dir, category, filename)
            if fpath.is_file():
                total += fpath.stat().st_size
        except (PathTraversalError, ValueError, OSError):
            continue
    return total


def get_persona_media_bytes(repo: CantinaRepository, user_id: str) -> int:
    """Sum persisted persona media file bytes owned via personas or campaign snapshots."""
    total = 0
    for persona_id, category, filename in repo.list_user_persona_media_files(user_id):
        try:
            fpath = safe_resolve_persona_media_file_path(
                repo.media_dir, persona_id, category, filename
            )
            if fpath.is_file():
                total += fpath.stat().st_size
        except (PathTraversalError, ValueError, OSError):
            continue
    return total


def get_user_media_usage_bytes(repo: CantinaRepository, user_id: str) -> int:
    """Compute total persisted private media bytes across unified media_assets (and legacy dirs) without CoW double-counting."""
    total = 0
    seen_paths: set[Path] = set()
    for asset in repo.list_user_private_media_assets(user_id):
        try:
            fpath = repo.resolve_asset_disk_path(asset)
            if fpath.is_file() and fpath not in seen_paths:
                seen_paths.add(fpath)
                total += fpath.stat().st_size
        except (PathTraversalError, ValueError, OSError):
            continue
    for cid in repo.list_user_media_character_ids(user_id):
        try:
            c_dir = safe_resolve_character_media_dir(repo.media_dir, cid)
            if c_dir.is_dir():
                for item in c_dir.rglob("*"):
                    if item.is_file() and item not in seen_paths:
                        seen_paths.add(item)
                        total += item.stat().st_size
        except (PathTraversalError, ValueError, OSError):
            continue
    for persona_id, category, filename in repo.list_user_persona_media_files(user_id):
        try:
            fpath = safe_resolve_persona_media_file_path(
                repo.media_dir, persona_id, category, filename
            )
            if fpath.is_file() and fpath not in seen_paths:
                seen_paths.add(fpath)
                total += fpath.stat().st_size
        except (PathTraversalError, ValueError, OSError):
            continue
    return total


def get_user_quota_bytes(user: UserProfile) -> int | None:
    """Return the active media byte limit for ``user``, or None when unlimited / exempt (admin)."""
    if user.role == "admin":
        return None
    quota_mb = settings.user_media_quota_mb
    if quota_mb is None or quota_mb <= 0:
        return None
    return int(round(float(quota_mb) * 1024 * 1024))


def attach_user_media_stats(repo: CantinaRepository, user: UserProfile) -> UserProfile:
    """Return a copy of ``user`` enriched with current media usage and quota bytes."""
    used = get_user_media_usage_bytes(repo, user.id)
    quota = get_user_quota_bytes(user)
    return user.model_copy(update={"media_bytes_used": used, "media_quota_bytes": quota})


def render_webp_bytes(
    file_bytes: bytes, square_crop: bool = False, max_size: int = 512
) -> bytes:
    """Validate, format-normalize to WebP, optionally square-crop, and return encoded bytes."""
    if len(file_bytes) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Image exceeds 20MB limit.")
    try:
        with Image.open(io.BytesIO(file_bytes)) as img:
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                img = img.convert("RGBA")
            else:
                img = img.convert("RGB")

            if square_crop:
                w, h = img.size
                min_dim = min(w, h)
                left = (w - min_dim) // 2
                top = (h - min_dim) // 2
                img = img.crop((left, top, left + min_dim, top + min_dim))
                if min_dim > max_size:
                    img = img.resize((max_size, max_size), Image.Resampling.LANCZOS)
            else:
                w, h = img.size
                if w > max_size or h > max_size:
                    img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)

            buf = io.BytesIO()
            img.save(buf, format="WEBP", quality=85)
            return buf.getvalue()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid image format: {exc}") from exc


def format_mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def remove_character_media_dir(media_dir: str, character_id: str) -> None:
    """Safely remove all persisted media files for a character directory."""
    import shutil

    try:
        c_dir = safe_resolve_character_media_dir(media_dir, character_id)
    except (PathTraversalError, ValueError):
        return
    if c_dir.is_dir():
        shutil.rmtree(c_dir, ignore_errors=True)


def enforce_quota_and_write_webp(
    repo: CantinaRepository,
    user: UserProfile,
    webp_bytes: bytes,
    target_path: Path,
    *,
    replacing_path: Path | None = None,
    replaced_bytes: int = 0,
) -> None:
    """Enforce per-user media storage quota atomically and write WebP bytes to ``target_path``."""
    with get_user_media_lock(user.id):
        quota = get_user_quota_bytes(user)
        if quota is not None:
            used = get_user_media_usage_bytes(repo, user.id)
            replaced = (
                replacing_path.stat().st_size
                if (replacing_path is not None and replacing_path.is_file())
                else max(0, int(replaced_bytes))
            )
            net_added = len(webp_bytes) - replaced
            if net_added > 0 and (used + net_added) > quota:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        f"Media storage quota exceeded ({format_mb(used)} / {format_mb(quota)} used). "
                        "Delete existing character, persona, or world media files to free space."
                    ),
                )
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(webp_bytes)


def enforce_quota_and_commit_staged_files(
    repo: CantinaRepository,
    user: UserProfile,
    staged_moves: list[tuple[Path, Path]],
    *,
    replaced_bytes: int = 0,
) -> None:
    """Atomically check per-user media quota (net of replaced_bytes) and move staged files into active storage."""
    import os

    with get_user_media_lock(user.id):
        quota = get_user_quota_bytes(user)
        added = sum(src.stat().st_size for src, _ in staged_moves)
        if quota is not None:
            used = get_user_media_usage_bytes(repo, user.id)
            net_added = added - max(0, int(replaced_bytes))
            if net_added > 0 and (used + net_added) > quota:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        f"Media storage quota exceeded ({format_mb(used)} / {format_mb(quota)} used). "
                        "Delete existing character, persona, or world media files to free space."
                    ),
                )
        moved_targets: list[Path] = []
        try:
            for src, dst in staged_moves:
                dst.parent.mkdir(parents=True, exist_ok=True)
                os.replace(src, dst)
                moved_targets.append(dst)
        except Exception:
            for dst in moved_targets:
                try:
                    dst.unlink(missing_ok=True)
                except OSError:
                    pass
            raise


def process_and_save_image(
    file_bytes: bytes, target_path: Path, square_crop: bool = False, max_size: int = 512
) -> None:
    """Validate, format-normalize to WebP, optionally square-crop, and write to disk."""
    webp_bytes = render_webp_bytes(file_bytes, square_crop=square_crop, max_size=max_size)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_bytes(webp_bytes)
