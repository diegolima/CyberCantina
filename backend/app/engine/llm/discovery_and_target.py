"""Call target resolution, URL normalization, and Ollama discovery/auto-config."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.config import ModelProfile, persist_settings, settings
from app.engine.llm.facade_lookup import resolve_llm_facade_attr
from app.providers.models import parse_aihorde_models, parse_ollama_tags
from app.providers.openai_compat import OPENAI_COMPAT_PROVIDER_TYPES, get_openai_compat_provider
from app.providers.probe import bearer_headers
from app.providers.resolver import ProviderUnavailableError, resolve_system_profile
from app.providers.samplers import OLLAMA_SAMPLER_KEYS
from app.security.log_sanitize import sanitize_log_value
from app.security.url_policy import UrlBlockedError, assert_url_allowed, normalize_base_url

logger = logging.getLogger("cybercantina.llm")

_EMBED_MODEL_KEYWORDS = ("embed", "minilm", "bge-", "nomic-embed", "mxbai-embed", "arctic-embed")
_CLOUD_OPENAI_PROVIDER_TYPES = OPENAI_COMPAT_PROVIDER_TYPES


async def _get_aihorde_fallback_model(
    client: httpx.AsyncClient, root_url: str, headers: dict[str, str], exclude_model: str
) -> str | None:
    """Fetch active models from AI Horde and return the top-ranked alternative model."""
    try:
        models_url = f"{root_url.rstrip('/')}/models"
        resp = await client.get(models_url, headers=headers, timeout=5.0)
        if resp.status_code == 200:
            parsed = parse_aihorde_models(resp.json())
            for m in parsed:
                if m.name != exclude_model:
                    return m.name
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to fetch AI Horde fallback models: %s", sanitize_log_value(exc))
    return None


class OllamaModelInfo(BaseModel):
    """Metadata for a locally installed Ollama model from /api/tags."""

    name: str
    size_mb: int = 0
    parameter_size: str = ""
    quantization_level: str = ""
    family: str = ""
    is_embedding: bool = False


class OllamaStatusResponse(BaseModel):
    """Live connection status and available models from the Ollama server."""

    reachable: bool
    ollama_root_url: str
    error: str | None = None
    models: list[OllamaModelInfo] = Field(default_factory=list)
    chat_models: list[str] = Field(default_factory=list)
    embedding_models: list[str] = Field(default_factory=list)
    active_actor_model: str
    active_clerk_model: str


def get_ollama_root_url(base_url: str) -> str:
    """Normalize 'http://localhost:11434/v1' or 'http://localhost:11434/' to 'http://localhost:11434'."""
    cleaned = base_url.strip().rstrip("/")
    if cleaned.endswith("/v1"):
        cleaned = cleaned[: -len("/v1")].rstrip("/")
    if cleaned.endswith("/api"):
        cleaned = cleaned[: -len("/api")].rstrip("/")
    return cleaned


def get_openai_v1_url(base_url: str) -> str:
    """Normalize a base URL so it ends with '/v1' for OpenAI-compatible routes."""
    cleaned = base_url.strip().rstrip("/")
    if not cleaned.endswith("/v1"):
        cleaned = f"{cleaned}/v1"
    return cleaned


def format_ollama_keep_alive(minutes: int | None) -> str | int:
    """Format minutes into Ollama's keep_alive format ('30m', '-1', or 0)."""
    if minutes is None:
        return "30m"
    if minutes < 0:
        return "-1"
    if minutes == 0:
        return 0
    return f"{minutes}m"


def _build_ollama_options(
    profile: ModelProfile,
    *,
    temperature: float,
    num_predict: int,
    samplers: dict[str, int | float] | None = None,
) -> dict[str, Any]:
    """Build native Ollama options dict, injecting num_ctx, num_gpu, and allowed samplers when configured."""
    opts: dict[str, Any] = {
        "temperature": temperature,
        "num_predict": num_predict,
    }
    if samplers:
        for key, val in samplers.items():
            if key in OLLAMA_SAMPLER_KEYS:
                opts[key] = val
    ctx = getattr(profile, "context_size", None)
    if ctx is not None:
        opts["num_ctx"] = int(ctx)
    if getattr(profile, "run_on_cpu", False):
        opts["num_gpu"] = 0
    return opts


@dataclass(frozen=True)
class CallTarget:
    """Everything needed to call one role's endpoint, with auth applied on every request."""

    root_url: str
    native_headers: dict[str, str]
    openai_headers: dict[str, str]
    provider_type: str = "ollama"
    owner_id: str | None = None
    caller_user_id: str | None = None
    provider_id: str | None = None
    credential_storage: str = "server"
    prompt_cache_ttl: str = "off"
    provider_name: str | None = None
    provider_color: str | None = None
    supported_parameters: tuple[str, ...] | None = None
    reasoning_supported_efforts: tuple[str, ...] | None = None


def _public_referer_url() -> str:
    """Return configured public referer URL for external cloud LLM providers."""
    return (
        os.environ.get("CYBERCANTINA_PUBLIC_URL", "https://cybercantina.io").strip()
        or "https://cybercantina.io"
    )


def get_chat_completions_url(target: CallTarget) -> str:
    get_adapter = resolve_llm_facade_attr(
        "get_openai_compat_provider", get_openai_compat_provider
    )
    adapter = get_adapter(target.provider_type)
    if adapter is not None:
        return adapter.chat_completions_url(target.root_url)
    return f"{get_openai_v1_url(target.root_url)}/chat/completions"


async def build_call_target(profile: ModelProfile, role: str = "model") -> CallTarget:
    """Resolve a profile to a call target.

    Provider-backed profiles use the resolved endpoint (bearer token applied to native AND
    OpenAI-compatible calls); legacy profiles keep the previous behavior. Provider-backed endpoints
    owned by non-admin users are re-validated against the SSRF policy right before use.
    """
    endpoint = profile.resolved or (resolve_system_profile(profile, role) if profile.provider_id else None)
    if endpoint is not None:
        ptype = endpoint.type
        if ptype in ("browser_ollama", "webgpu") or endpoint.credential_storage == "browser":
            root = get_ollama_root_url(endpoint.root_url) if ptype in ("browser_ollama", "ollama") else endpoint.root_url
            return CallTarget(
                root,
                {},
                {},
                provider_type=ptype,
                owner_id=endpoint.owner_id,
                caller_user_id=endpoint.caller_user_id,
                provider_id=endpoint.provider_id,
                credential_storage=endpoint.credential_storage,
                prompt_cache_ttl=endpoint.prompt_cache_ttl,
                provider_name=endpoint.provider_name,
                provider_color=endpoint.provider_color,
                supported_parameters=endpoint.supported_parameters,
                reasoning_supported_efforts=endpoint.reasoning_supported_efforts,
            )
        if endpoint.network_restricted:
            try:
                await assert_url_allowed(
                    normalize_base_url(endpoint.root_url, provider_type=ptype), allow_private=False
                )
            except UrlBlockedError as exc:
                raise RuntimeError(f"Provider endpoint blocked by network policy: {exc}") from exc
        get_adapter = resolve_llm_facade_attr(
            "get_openai_compat_provider", get_openai_compat_provider
        )
        adapter = get_adapter(ptype)
        if adapter is not None:
            referer_fn = resolve_llm_facade_attr("_public_referer_url", _public_referer_url)
            oai = adapter.build_chat_headers(endpoint.bearer_token, referer_url=referer_fn())
            return CallTarget(
                endpoint.root_url,
                {},
                oai,
                provider_type=ptype,
                provider_id=endpoint.provider_id,
                prompt_cache_ttl=endpoint.prompt_cache_ttl,
                provider_name=endpoint.provider_name,
                provider_color=endpoint.provider_color,
                supported_parameters=endpoint.supported_parameters,
                reasoning_supported_efforts=endpoint.reasoning_supported_efforts,
            )

        native = bearer_headers(endpoint.bearer_token)
        oai = {
            "Authorization": f"Bearer {endpoint.bearer_token or 'ollama'}",
            "Content-Type": "application/json",
        }
        return CallTarget(
            get_ollama_root_url(endpoint.root_url),
            native,
            oai,
            provider_type="ollama",
            provider_id=endpoint.provider_id,
            provider_name=endpoint.provider_name,
            provider_color=endpoint.provider_color,
            supported_parameters=endpoint.supported_parameters,
            reasoning_supported_efforts=endpoint.reasoning_supported_efforts,
        )
    legacy_token = profile.api_key if profile.api_key not in ("", "ollama") else None
    return CallTarget(
        get_ollama_root_url(profile.base_url),
        bearer_headers(legacy_token),
        {"Authorization": f"Bearer {profile.api_key}", "Content-Type": "application/json"},
        provider_type="ollama",
        provider_color="neutral",
    )


async def query_ollama_status(
    base_url: str | None = None, *, bearer_token: str | None = None
) -> OllamaStatusResponse:
    """Query Ollama's /api/tags endpoint to list installed models and verify connectivity (legacy path)."""
    active_settings = resolve_llm_facade_attr("settings", settings)
    target_url = base_url or active_settings.actor_profile.base_url
    root_url = get_ollama_root_url(target_url)
    tags_url = f"{root_url}/api/tags"

    try:
        client_singleton = resolve_llm_facade_attr("llm_client", None)
        if client_singleton is None:
            raise RuntimeError("llm_client facade is not initialized.")
        client = await client_singleton.get_http_client(timeout=5.0)
        resp = await client.get(tags_url, headers=bearer_headers(bearer_token), timeout=5.0)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:
        logger.warning(
            "Ollama status probe failed for %s: %s",
            sanitize_log_value(root_url),
            sanitize_log_value(exc),
        )
        return OllamaStatusResponse(
            reachable=False,
            ollama_root_url=root_url,
            error=f"Ollama request failed ({type(exc).__name__}).",
            active_actor_model=active_settings.actor_profile.model,
            active_clerk_model=active_settings.clerk_profile.model,
        )

    parsed = parse_ollama_tags(payload)
    models = [OllamaModelInfo(**m.model_dump()) for m in parsed]
    return OllamaStatusResponse(
        reachable=True,
        ollama_root_url=root_url,
        models=models,
        chat_models=[m.name for m in parsed if not m.is_embedding],
        embedding_models=[m.name for m in parsed if m.is_embedding],
        active_actor_model=active_settings.actor_profile.model,
        active_clerk_model=active_settings.clerk_profile.model,
    )


async def _status_for_profile(profile: ModelProfile, role: str) -> OllamaStatusResponse | None:
    """Status for the endpoint serving ``profile`` (provider-backed or legacy); None if unresolvable."""
    query_fn = resolve_llm_facade_attr("query_ollama_status", query_ollama_status)
    try:
        endpoint = resolve_system_profile(profile, role) if profile.provider_id else None
    except ProviderUnavailableError as exc:
        logger.warning(
            "Skipping model auto-configuration for %s: %s",
            sanitize_log_value(role),
            sanitize_log_value(exc),
        )
        return None
    if endpoint is not None:
        if endpoint.type != "ollama":
            return None
        return await query_fn(endpoint.root_url, bearer_token=endpoint.bearer_token)
    return await query_fn(profile.base_url)


async def auto_configure_ollama_models() -> OllamaStatusResponse:
    """On startup, inspect each role's own provider and auto-select installed models if the saved ones are missing.

    Only startup defaults are touched (never user overrides), a role whose provider cannot be
    resolved or reached is left alone, and nothing is persisted unless a model really changed.
    """
    active_settings = resolve_llm_facade_attr("settings", settings)
    query_fn = resolve_llm_facade_attr("query_ollama_status", query_ollama_status)
    persist_fn = resolve_llm_facade_attr("persist_settings", persist_settings)

    actor_status = await _status_for_profile(active_settings.actor_profile, "actor")
    if actor_status is None:
        actor_status = OllamaStatusResponse(
            reachable=False,
            ollama_root_url="",
            error="Actor provider is unavailable.",
            active_actor_model=active_settings.actor_profile.model,
            active_clerk_model=active_settings.clerk_profile.model,
        )
    clerk_status = (
        actor_status
        if active_settings.clerk_profile.provider_id == active_settings.actor_profile.provider_id
        and active_settings.clerk_profile.base_url == active_settings.actor_profile.base_url
        else await _status_for_profile(active_settings.clerk_profile, "clerk")
    )

    def _is_installed(installed: set[str], model_name: str) -> bool:
        return model_name in installed or f"{model_name}:latest" in installed

    changed = False
    for role, profile, status in (
        ("Actor", active_settings.actor_profile, actor_status),
        ("Auxiliary Clerk", active_settings.clerk_profile, clerk_status),
    ):
        if status is None or not status.reachable:
            if status is not None:
                logger.warning(
                    "Ollama not reachable at %s (%s). Configure the provider in Admin > Providers or start `ollama serve`.",
                    sanitize_log_value(status.ollama_root_url),
                    sanitize_log_value(status.error),
                )
            continue
        if not status.chat_models:
            continue
        if not _is_installed(set(status.chat_models), profile.model):
            old = profile.model
            profile.model = status.chat_models[0]
            logger.info(
                "Auto-selected installed Ollama model '%s' for %s (previous '%s' was not installed).",
                sanitize_log_value(profile.model),
                sanitize_log_value(role),
                sanitize_log_value(old),
            )
            changed = True

    embedding = active_settings.embedding_profile
    if embedding.mode == "openai_compat":
        try:
            emb_endpoint = resolve_system_profile(embedding, "embedding") if embedding.provider_id else None  # type: ignore[arg-type]
        except ProviderUnavailableError:
            emb_endpoint = None
        if emb_endpoint is not None:
            emb_status = await query_fn(emb_endpoint.root_url, bearer_token=emb_endpoint.bearer_token)
        else:
            emb_status = actor_status if actor_status.reachable else None
        if (
            emb_status
            and emb_status.reachable
            and emb_status.embedding_models
            and embedding.model not in emb_status.embedding_models
        ):
            embedding.model = emb_status.embedding_models[0]
            logger.warning(
                "Embedding model auto-selected as '%s'; existing memories embedded with another model "
                "will be ignored until reindexed (Admin > Models).",
                sanitize_log_value(embedding.model),
            )
            changed = True

    if changed:
        try:
            persist_fn(active_settings)
        except OSError as exc:
            logger.error("Could not persist auto-configured models: %s", sanitize_log_value(exc))
        actor_status.active_actor_model = active_settings.actor_profile.model
        actor_status.active_clerk_model = active_settings.clerk_profile.model

    return actor_status
