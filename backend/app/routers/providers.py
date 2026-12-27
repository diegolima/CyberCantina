"""Provider fleet API: tenant-scoped CRUD, probing, and policy enforcement."""

from __future__ import annotations

import logging
from datetime import datetime, UTC

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from app.auth import get_current_user
from app.config import settings
from app.db.provider_store import (
    ProviderStore,
    ProviderVersionConflictError,
)
from app.dependencies import get_repo
from app.providers.capability_cache import transport_capability_cache
from app.providers.local_relay import local_relay_hub
from app.providers.openai_compat import OPENAI_COMPAT_PROVIDERS
from app.providers.openrouter_catalog import openrouter_catalog_service
from app.providers.probe import ProbeRateLimited, probe_service
from app.providers.references import clear_user_overrides, find_references
from app.providers.resolver import visibility_problem
from app.providers.webgpu_catalog import get_webgpu_model_infos
from app.routers.error_boundary import http_error_boundary
from app.schemas.auth import UserProfile
from app.schemas.provider import (
    ClientProbeReport,
    ProviderCreatePayload,
    ProviderDeleteConflict,
    ProviderDraft,
    ProviderProbeResponse,
    ProviderRecord,
    ProviderResponse,
    ProviderUpdatePayload,
)
from app.security.log_sanitize import sanitize_log_value
from app.security.url_policy import (
    BROWSER_OLLAMA_DEFAULT_BASE_URL,
    WEBGPU_SENTINEL_URL,
    UrlBlockedError,
    assert_url_allowed,
    normalize_base_url,
)

_DEFAULT_URLS_BY_TYPE: dict[str, str] = {
    **{
        ptype: adapter.default_base_url
        for ptype, adapter in OPENAI_COMPAT_PROVIDERS.items()
        if adapter.default_base_url
    },
    "browser_ollama": BROWSER_OLLAMA_DEFAULT_BASE_URL,
    "webgpu": WEBGPU_SENTINEL_URL,
}
_REQUIRED_SERVER_KEY_LABELS: dict[str, str] = {
    ptype: adapter.display_name
    for ptype, adapter in OPENAI_COMPAT_PROVIDERS.items()
    if adapter.requires_server_api_key
}

logger = logging.getLogger("cybercantina.routers.providers")
router = APIRouter(prefix="/api/providers", tags=["providers"])


def _store() -> ProviderStore:
    return get_repo().providers


def _is_admin(user: UserProfile) -> bool:
    return user.role == "admin"


def _can_manage(record: ProviderRecord, user: UserProfile) -> bool:
    """Edit/delete rights: admins manage system providers; owners manage their personal ones."""
    if record.scope == "system":
        return _is_admin(user)
    return record.owner_id == user.id


def _to_response(record: ProviderRecord, user: UserProfile) -> ProviderResponse:
    problem = visibility_problem(record, record.owner_id if record.scope == "user" else None)
    show_url = _is_admin(user) or record.owner_id == user.id
    cached_models = (
        openrouter_catalog_service.get_cached_models_sync() or record.cached_models
        if record.type == "openrouter"
        else record.cached_models
    )
    return ProviderResponse(
        id=record.id,
        name=record.name,
        type=record.type,  # type: ignore[arg-type]
        scope=record.scope,  # type: ignore[arg-type]
        owner_id=record.owner_id if record.owner_id == user.id else None,
        color=record.color,  # type: ignore[arg-type]
        is_enabled=record.is_enabled,
        base_url=record.base_url if show_url else None,
        has_bearer_token=bool(record.secret_enc),
        credential_storage=record.credential_storage,
        prompt_cache_ttl=record.prompt_cache_ttl,
        usable=problem is None,
        unusable_reason=problem if problem in ("disabled", "byop_disabled", "browser_storage_disabled") else None,  # type: ignore[arg-type]
        cached_models=cached_models,
        last_probed_at=record.last_probed_at,
        last_error_code=record.last_error_code,  # type: ignore[arg-type]
        version=record.version,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _visible_or_404(store: ProviderStore, provider_id: str, user: UserProfile) -> ProviderRecord:
    """System providers are visible to all; personal ones only to their owner (404, never 403)."""
    record = store.get(provider_id)
    if record is None or (record.scope == "user" and record.owner_id != user.id):
        raise HTTPException(status_code=404, detail="Provider not found.")
    return record


_BROWSER_PROVIDER_TYPES = frozenset({"browser_ollama", "webgpu"})


def _is_browser_provider(provider_type: str) -> bool:
    return provider_type in _BROWSER_PROVIDER_TYPES


def _validate_url(raw: str | None, *, provider_type: str = "ollama", allow_private: bool):
    try:
        url = normalize_base_url(raw or "", provider_type=provider_type)
    except UrlBlockedError as exc:
        logger.warning("Rejected invalid provider URL: %s", sanitize_log_value(str(exc)))
        raise HTTPException(
            status_code=422, detail={"code": exc.code, "message": exc.user_message}
        ) from exc
    return url


async def _check_url_policy(url, *, provider_type: str = "ollama", allow_private: bool) -> None:
    if _is_browser_provider(provider_type):
        return
    try:
        await assert_url_allowed(url, allow_private=allow_private)
    except UrlBlockedError as exc:
        logger.warning("Blocked provider URL by policy: %s", sanitize_log_value(str(exc)))
        raise HTTPException(
            status_code=422, detail={"code": exc.code, "message": exc.user_message}
        ) from exc


@router.get("", response_model=list[ProviderResponse])
def list_providers(user: UserProfile = Depends(get_current_user)) -> list[ProviderResponse]:
    """System providers plus the caller's own personal providers (admins never see other users')."""
    store = _store()
    records = [*store.list_system(), *store.list_for_owner(user.id)]
    return [_to_response(r, user) for r in records]


@router.post("", response_model=ProviderResponse, status_code=201)
async def create_provider(
    payload: ProviderCreatePayload, user: UserProfile = Depends(get_current_user)
) -> ProviderResponse:
    if payload.scope == "system":
        if not _is_admin(user):
            raise HTTPException(status_code=403, detail="Administrator privileges required to create system providers.")
    elif not settings.allow_user_providers:
        raise HTTPException(status_code=403, detail="Personal providers are disabled by the administrator.")
    allow_private = _is_admin(user)

    raw_token = (payload.settings.bearer_token or "").strip()
    storage = payload.credential_storage
    if payload.scope == "system":
        if storage == "browser":
            raise HTTPException(
                status_code=422,
                detail="Shared system providers must store credentials on the server.",
            )
    elif _is_browser_provider(payload.type):
        storage = "server"
    else:
        policy = settings.provider_credential_store
        if policy == "server_only" and storage == "browser":
            raise HTTPException(
                status_code=422,
                detail="Browser-stored provider credentials are disabled by the administrator.",
            )
        if policy == "browser_only" and (storage != "browser" or raw_token):
            raise HTTPException(
                status_code=422,
                detail="Personal provider credentials must be stored in your browser.",
            )
        if storage == "browser" and raw_token:
            raise HTTPException(
                status_code=422,
                detail="Browser-stored credentials cannot be sent to the server.",
            )

    if payload.type in _REQUIRED_SERVER_KEY_LABELS and storage == "server" and not raw_token:
        raise HTTPException(
            status_code=422,
            detail=f"{_REQUIRED_SERVER_KEY_LABELS[payload.type]} requires an API key (Bearer token).",
        )
    if payload.type == "webgpu":
        raw_url = WEBGPU_SENTINEL_URL
        raw_token = ""
    elif payload.type == "browser_ollama":
        raw_url = (payload.settings.base_url or "").strip() or BROWSER_OLLAMA_DEFAULT_BASE_URL
        raw_token = ""
    else:
        raw_url = (payload.settings.base_url or "").strip() or _DEFAULT_URLS_BY_TYPE.get(payload.type, "")

    url = _validate_url(raw_url, provider_type=payload.type, allow_private=allow_private)
    await _check_url_policy(url, provider_type=payload.type, allow_private=allow_private)
    store = _store()
    with http_error_boundary(
        bad_request_detail="Invalid provider configuration.",
        value_error_status=422,
    ):
        record = store.create(
            name=payload.name,
            type=payload.type,
            scope=payload.scope,
            owner_id=user.id if payload.scope == "user" else None,
            color=payload.color,
            is_enabled=payload.is_enabled,
            base_url=url.root,
            bearer_token=raw_token or None,
            network_restricted=not allow_private,
            credential_storage=storage,
            prompt_cache_ttl=payload.settings.prompt_cache_ttl,
        )
        if payload.type == "webgpu":
            store.record_probe(
                record.id,
                models=get_webgpu_model_infos(),
                error_code=None,
                probed_at=datetime.now(UTC).isoformat(),
            )
            record = store.get(record.id) or record
    return _to_response(record, user)


def _origin_tuple(url) -> tuple[str, str, int]:
    return (url.scheme, url.host, url.port)


@router.put("/{provider_id}", response_model=ProviderResponse)
async def update_provider(
    provider_id: str, payload: ProviderUpdatePayload, user: UserProfile = Depends(get_current_user)
):
    store = _store()
    record = _visible_or_404(store, provider_id, user)
    if not _can_manage(record, user):
        raise HTTPException(status_code=403, detail="You are not allowed to modify this provider.")
    if record.scope == "user" and not settings.allow_user_providers:
        raise HTTPException(status_code=403, detail="Personal providers are disabled by the administrator.")

    new_url: str | None = None
    if payload.base_url is not None and record.type != "webgpu":
        allow_private = _is_admin(user) and not record.network_restricted
        url = _validate_url(payload.base_url, provider_type=record.type, allow_private=allow_private)
        await _check_url_policy(url, provider_type=record.type, allow_private=allow_private)
        new_url = url.root
        old_origin = (
            _origin_tuple(normalize_base_url(record.base_url, provider_type=record.type))
            if record.base_url
            else None
        )
        if (
            _origin_tuple(url) != old_origin
            and record.secret_enc
            and not payload.bearer_token
            and not payload.clear_bearer_token
        ):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "token_required_on_url_change",
                    "message": "The server host changed: supply the bearer token again or clear it.",
                },
            )

    if payload.is_enabled is False and record.scope == "system":
        refs = [r for r in find_references(record.id, store, settings) if r.kind != "user_override"]
        if refs:
            raise HTTPException(
                status_code=409,
                detail=ProviderDeleteConflict(
                    detail="This provider is used by system roles. Reassign them before disabling it.",
                    referenced_by=refs,
                ).model_dump(),
            )

    raw_token = (payload.bearer_token or "").strip()
    next_storage: str | None = payload.credential_storage
    clear_token = payload.clear_bearer_token

    if record.scope == "system":
        if next_storage == "browser":
            raise HTTPException(
                status_code=422,
                detail="Shared system providers must store credentials on the server.",
            )
        next_storage = "server" if next_storage is not None else None
    elif _is_browser_provider(record.type):
        next_storage = "server" if next_storage is not None else None
        raw_token = ""
        clear_token = False
    else:
        policy = settings.provider_credential_store
        if policy == "browser_only":
            if next_storage == "server" or raw_token:
                raise HTTPException(
                    status_code=422,
                    detail="Personal provider credentials must be stored in your browser.",
                )
            next_storage = "browser"
            clear_token = True
        elif policy == "server_only":
            if next_storage == "browser":
                raise HTTPException(
                    status_code=422,
                    detail="Browser-stored provider credentials are disabled by the administrator.",
                )
            if record.credential_storage == "browser":
                if raw_token:
                    next_storage = "server"
                elif next_storage == "server":
                    if record.type in _REQUIRED_SERVER_KEY_LABELS:
                        raise HTTPException(
                            status_code=422,
                            detail=f"{_REQUIRED_SERVER_KEY_LABELS[record.type]} requires an API key (Bearer token).",
                        )
                    next_storage = "server"
        else:
            effective_storage = next_storage or record.credential_storage
            if effective_storage == "browser":
                if raw_token:
                    raise HTTPException(
                        status_code=422,
                        detail="Browser-stored credentials cannot be sent to the server.",
                    )
                clear_token = True
            elif record.credential_storage == "browser" and effective_storage == "server":
                if record.type in _REQUIRED_SERVER_KEY_LABELS and not raw_token:
                    raise HTTPException(
                        status_code=422,
                        detail=f"{_REQUIRED_SERVER_KEY_LABELS[record.type]} requires an API key (Bearer token).",
                    )

    try:
        with http_error_boundary(
            not_found_detail="Provider not found.",
            bad_request_detail="Invalid provider configuration.",
            value_error_status=422,
        ):
            updated = store.update(
                provider_id,
                expected_version=payload.expected_version,
                name=payload.name,
                color=payload.color,
                is_enabled=payload.is_enabled,
                base_url=new_url,
                bearer_token=raw_token or None,
                clear_bearer_token=clear_token,
                credential_storage=next_storage,
                prompt_cache_ttl=payload.prompt_cache_ttl,
            )
    except ProviderVersionConflictError as exc:
        raise HTTPException(
            status_code=409, detail="This provider was changed elsewhere. Reload and try again."
        ) from exc
    probe_service.invalidate(provider_id)
    return _to_response(updated, user)


@router.delete("/{provider_id}")
def delete_provider(provider_id: str, user: UserProfile = Depends(get_current_user)):
    store = _store()
    record = _visible_or_404(store, provider_id, user)
    if not _can_manage(record, user):
        raise HTTPException(status_code=403, detail="You are not allowed to delete this provider.")
    owner_scope = record.owner_id if record.scope == "user" else None
    refs = find_references(record.id, store, settings, owner_id=owner_scope)
    blocking = [r for r in refs if r.kind in ("system_role", "embedding")]
    if blocking:
        return JSONResponse(
            status_code=409,
            content=ProviderDeleteConflict(
                detail="This provider is used by system roles. Reassign them before deleting it.",
                referenced_by=blocking,
            ).model_dump(),
        )
    reset_users = clear_user_overrides(record.id, store, owner_id=owner_scope)
    store.delete(provider_id)
    probe_service.invalidate(provider_id)
    return {"status": "deleted", "id": provider_id, "reset_user_overrides": reset_users}


def _public_probe(resp: ProviderProbeResponse, *, privileged: bool) -> ProviderProbeResponse:
    return resp if privileged else resp.model_copy(update={"error": None})


@router.post("/{provider_id}/probe", response_model=ProviderProbeResponse)
async def probe_provider(
    provider_id: str,
    force: bool = Query(default=False),
    user: UserProfile = Depends(get_current_user),
) -> ProviderProbeResponse:
    store = _store()
    record = _visible_or_404(store, provider_id, user)
    if record.scope == "system" and not _is_admin(user):
        # Users only see the last server-side status; they cannot trigger connections to system providers.
        raise HTTPException(status_code=403, detail="Only administrators can check system providers.")
    if record.scope == "user":
        prob = visibility_problem(record, user.id)
        if prob == "byop_disabled":
            raise HTTPException(status_code=403, detail="Personal providers are disabled by the administrator.")
        if prob == "browser_storage_disabled":
            raise HTTPException(
                status_code=403,
                detail="Browser-stored provider credentials are disabled by the administrator.",
            )
    if not _is_admin(user):
        try:
            probe_service.user_limiter.check(user.id)
        except ProbeRateLimited:
            return ProviderProbeResponse(
                provider_id=provider_id,
                reachable=False,
                error_code="rate_limited",
                config_version=record.version,
                probed_at="",
            )
    if _is_browser_provider(record.type) or record.credential_storage == "browser":
        transport_capability_cache.invalidate_provider(record.id)
        probed_at = datetime.now(UTC).isoformat()
        resp = await local_relay_hub.probe(
            user_id=user.id,
            provider_id=record.id,
            driver=record.type,  # type: ignore[arg-type]
            base_url=record.base_url,
            config_version=record.version,
            probed_at=probed_at,
        )
        if resp.reachable:
            persist_models = None if record.type == "openrouter" else resp.models
            store.record_probe(record.id, models=persist_models, error_code=None, probed_at=probed_at)
        elif resp.error_code and resp.error_code != "relay_offline":
            store.record_probe(record.id, models=None, error_code=resp.error_code, probed_at=probed_at)
        return _public_probe(resp, privileged=_can_manage(record, user))
    resp = await probe_service.probe(record, store, force=force)
    return _public_probe(resp, privileged=_can_manage(record, user))


@router.post("/{provider_id}/client-probe", response_model=ProviderProbeResponse)
def report_client_probe(
    provider_id: str,
    report: ClientProbeReport,
    user: UserProfile = Depends(get_current_user),
) -> ProviderProbeResponse:
    """Persist a client-executed probe for a browser-local or browser-credentialed provider."""
    store = _store()
    record = _visible_or_404(store, provider_id, user)
    if not _can_manage(record, user):
        raise HTTPException(status_code=403, detail="You are not allowed to update this provider.")
    if not _is_browser_provider(record.type) and record.credential_storage != "browser":
        raise HTTPException(
            status_code=422,
            detail="Client probes are only valid for browser-local or browser-credentialed providers.",
        )
    if record.scope == "user":
        prob = visibility_problem(record, user.id)
        if prob == "byop_disabled":
            raise HTTPException(status_code=403, detail="Personal providers are disabled by the administrator.")
        if prob == "browser_storage_disabled":
            raise HTTPException(
                status_code=403,
                detail="Browser-stored provider credentials are disabled by the administrator.",
            )
    transport_capability_cache.invalidate_provider(record.id)
    probed_at = datetime.now(UTC).isoformat()
    models = get_webgpu_model_infos() if (record.type == "webgpu" and report.reachable and not report.models) else report.models
    if report.reachable:
        persist_models = None if (record.type == "openrouter" and not models) else models
        store.record_probe(record.id, models=persist_models, error_code=None, probed_at=probed_at)
        if record.type == "openrouter" and not models:
            models = openrouter_catalog_service.get_cached_models_sync() or record.cached_models
    else:
        store.record_probe(record.id, models=None, error_code=report.error_code or "unknown", probed_at=probed_at)
    return ProviderProbeResponse(
        provider_id=record.id,
        reachable=report.reachable,
        protocol=report.protocol,
        models=models,
        chat_models=[m.name for m in models if not m.is_embedding],
        embedding_models=[m.name for m in models if m.is_embedding],
        error_code=None if report.reachable else (report.error_code or "unknown"),
        error=None if report.reachable else report.error,
        config_version=record.version,
        probed_at=probed_at,
    )


@router.post("/probe-draft", response_model=ProviderProbeResponse)
async def probe_draft(draft: ProviderDraft, user: UserProfile = Depends(get_current_user)) -> ProviderProbeResponse:
    """Test an unsaved configuration (admins, or users when BYOP is on)."""
    if not _is_admin(user) and not settings.allow_user_providers:
        raise HTTPException(status_code=403, detail="Personal providers are disabled by the administrator.")
    if not _is_admin(user):
        try:
            probe_service.user_limiter.check(user.id)
        except ProbeRateLimited:
            return ProviderProbeResponse(reachable=False, error_code="rate_limited", probed_at="")
    store = _store()
    token = (draft.bearer_token or "").strip() or None
    if not _is_admin(user) and settings.provider_credential_store == "browser_only" and token:
        raise HTTPException(
            status_code=422,
            detail="Personal provider credentials must be stored and tested in your browser.",
        )
    restricted = not _is_admin(user)
    default_draft_url = _DEFAULT_URLS_BY_TYPE.get(draft.type, "")
    draft_url = draft.base_url or default_draft_url
    try:
        url = normalize_base_url(draft_url, provider_type=draft.type)
    except UrlBlockedError as exc:
        logger.warning("Rejected invalid draft probe URL: %s", sanitize_log_value(str(exc)))
        return ProviderProbeResponse(
            provider_id=draft.provider_id,
            reachable=False,
            error_code="invalid_url",
            error=exc.user_message,
            probed_at="",
        )
    if _is_browser_provider(draft.type):
        return await local_relay_hub.probe(
            user_id=user.id,
            provider_id=draft.provider_id,
            driver=draft.type,  # type: ignore[arg-type]
            base_url=url.root,
            config_version=0,
            probed_at=datetime.now(UTC).isoformat(),
        )
    if draft.provider_id:
        record = _visible_or_404(store, draft.provider_id, user)
        if not _can_manage(record, user):
            raise HTTPException(status_code=403, detail="You are not allowed to test this provider.")
        restricted = restricted or record.network_restricted
        # Reuse the stored token only for the exact same origin (scheme, host, port).
        if (
            token is None
            and record.secret_enc
            and _origin_tuple(url)
            == _origin_tuple(normalize_base_url(record.base_url, provider_type=record.type))
        ):
            token = store.bearer_token(record)
    resp = await probe_service.probe_draft(draft.model_copy(update={"base_url": url.root}), store, restricted=restricted, token=token)
    return _public_probe(resp, privileged=True)
