"""Generic OpenAI-compatible provider adapter and provider-specific extensions."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
import contextlib
import logging
import ssl
from dataclasses import dataclass
from typing import Any

import httpx

from app.providers.capability_cache import is_non_sampler_bad_request_error
from app.providers.models import (
    parse_aihorde_models,
    parse_nanogpt_models,
    parse_openai_models,
)
from app.providers.openrouter_catalog import openrouter_catalog_service
from app.providers.reasoning import ExplicitReasoningEffort, clamp_effort_to_supported
from app.providers.samplers import (
    OPENAI_COMPAT_SAMPLER_KEYS,
    SAMPLER_FALLBACK_TIERS,
    strip_unwindowed_penalties_from_payload,
)
from app.schemas.provider import ProbeErrorCode, ProviderModelInfo
from app.security.log_sanitize import sanitize_log_value
from app.security.url_policy import (
    AIHORDE_DEFAULT_BASE_URL,
    NANOGPT_DEFAULT_BASE_URL,
    OPENROUTER_DEFAULT_BASE_URL,
)

logger = logging.getLogger("cybercantina.providers.openai_compat")

_AIHORDE_ANON_TOKEN = "0000000000"
_AIHORDE_ANON_SEMAPHORE = asyncio.Semaphore(1)
_MAX_CACHE_BREAKPOINTS = 4
_RESPONSE_FORMAT_ERR_MARKERS = (
    "response_format",
    "json_object",
    "json_schema",
    "json mode",
    "structured output",
)
_CACHE_CONTROL_ERR_MARKERS = (
    "cache_control",
    "ephemeral",
    "ttl",
    "expected a string",
    "must be a string",
    "valid string",
    "not a string",
    "content block",
    "content array",
)


def is_claude_model_id(model: str) -> bool:
    """Return True when ``model`` targets a Claude model (covers OpenRouter/Bedrock/Vertex/proxy aliases)."""
    return "claude" in (model or "").lower()


def _cache_control_marker(ttl: str) -> dict[str, str]:
    if ttl == "1h":
        return {"type": "ephemeral", "ttl": "1h"}
    return {"type": "ephemeral"}


def apply_prompt_cache_control(
    messages: list[dict[str, Any]],
    cache_breakpoints: Sequence[int],
    ttl: str,
) -> list[dict[str, Any]]:
    """Clone ``messages`` and attach Anthropic-style ``cache_control`` blocks at valid non-empty breakpoints."""
    if ttl not in ("5m", "1h") or not cache_breakpoints:
        return messages
    marker = _cache_control_marker(ttl)
    target_indices = {
        idx
        for idx in sorted(
            {
                i
                for i in cache_breakpoints
                if isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(messages)
            }
        )[:_MAX_CACHE_BREAKPOINTS]
    }
    if not target_indices:
        return messages

    cloned: list[dict[str, Any]] = []
    for idx, msg in enumerate(messages):
        if idx not in target_indices:
            cloned.append(msg)
            continue
        content = msg.get("content")
        if not isinstance(content, str) or not content.strip():
            cloned.append(msg)
            continue
        msg_copy = dict(msg)
        msg_copy["content"] = [
            {
                "type": "text",
                "text": content,
                "cache_control": dict(marker),
            }
        ]
        cloned.append(msg_copy)
    return cloned


def has_prompt_cache_control(messages: Any) -> bool:
    """Return True if any message in ``messages`` carries a ``cache_control`` block."""
    if not isinstance(messages, list):
        return False
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if isinstance(content, list) and any(
            isinstance(part, dict) and "cache_control" in part for part in content
        ):
            return True
    return False


def strip_prompt_cache_control(messages: Any) -> list[dict[str, Any]]:
    """Return a cloned message list with ``cache_control`` unwrapped back into plain strings."""
    if not isinstance(messages, list):
        return []
    cleaned: list[dict[str, Any]] = []
    for msg in messages:
        if not isinstance(msg, dict):
            cleaned.append(msg)
            continue
        content = msg.get("content")
        if isinstance(content, list) and any(
            isinstance(part, dict) and "cache_control" in part for part in content
        ):
            msg_copy = dict(msg)
            if (
                len(content) == 1
                and isinstance(content[0], dict)
                and content[0].get("type") == "text"
                and isinstance(content[0].get("text"), str)
            ):
                msg_copy["content"] = content[0]["text"]
            else:
                msg_copy["content"] = [
                    {k: v for k, v in part.items() if k != "cache_control"}
                    if isinstance(part, dict)
                    else part
                    for part in content
                ]
            cleaned.append(msg_copy)
        else:
            cleaned.append(msg)
    return cleaned


def bearer_headers(token: str | None) -> dict[str, str]:
    """Turn an optional bearer token into request headers (never set on shared clients)."""
    cleaned = (token or "").strip()
    return {"Authorization": f"Bearer {cleaned}"} if cleaned else {}


@dataclass
class ProbeOutcome:
    """Normalized result of a single provider probe attempt."""

    reachable: bool
    protocol: str | None = None
    models: list[ProviderModelInfo] | None = None
    error_code: ProbeErrorCode | None = None
    error: str | None = None


_PROBE_EXCEPTION_MESSAGES: dict[ProbeErrorCode, str] = {
    "timeout": "Connection timed out while contacting provider.",
    "tls_error": "TLS/SSL handshake failed while contacting provider.",
    "dns_failure": "Could not resolve provider hostname.",
    "connect_refused": "Could not connect to provider endpoint.",
    "unknown": "Failed to reach provider.",
}


def classify_probe_exception(exc: Exception) -> tuple[ProbeErrorCode, str]:
    """Map httpx / asyncio network exceptions to closed ProbeErrorCode values and curated text."""
    text = str(exc) or exc.__class__.__name__
    logger.warning(
        "Provider probe failed (%s): %s",
        exc.__class__.__name__,
        sanitize_log_value(text),
    )
    if isinstance(exc, (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.PoolTimeout, asyncio.TimeoutError)):
        code: ProbeErrorCode = "timeout"
    elif isinstance(exc, httpx.ConnectError):
        cause = exc.__cause__ or exc.__context__
        lowered = text.lower()
        if isinstance(cause, ssl.SSLError) or "ssl" in lowered or "certificate" in lowered:
            code = "tls_error"
        elif "name or service not known" in lowered or "nodename nor servname" in lowered or "getaddrinfo" in lowered:
            code = "dns_failure"
        else:
            code = "connect_refused"
    else:
        code = "unknown"
    return code, _PROBE_EXCEPTION_MESSAGES[code]


class OpenAICompatProvider:
    """Base adapter for any OpenAI-compatible HTTP API (/models, /chat/completions, /embeddings)."""

    provider_type: str = "openai_compat"
    display_name: str = "OpenAI-Compatible"
    default_base_url: str | None = None
    requires_server_api_key: bool = False
    persist_probed_models: bool = True
    min_max_tokens: int | None = None
    include_referer_headers: bool = False
    supports_explicit_prompt_cache: bool = True
    probe_timeout_seconds: float = 5.0

    def effective_token(self, token: str | None) -> str | None:
        cleaned = (token or "").strip()
        return cleaned or None

    def models_url(self, root_url: str) -> str:
        return f"{root_url.rstrip('/')}/models"

    def chat_completions_url(self, root_url: str) -> str:
        return f"{root_url.rstrip('/')}/chat/completions"

    def embeddings_url(self, root_url: str) -> str:
        return f"{root_url.rstrip('/')}/embeddings"

    def build_probe_headers(self, token: str | None) -> dict[str, str]:
        return bearer_headers(self.effective_token(token))

    def build_chat_headers(self, token: str | None, *, referer_url: str) -> dict[str, str]:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        eff = self.effective_token(token)
        if eff:
            headers["Authorization"] = f"Bearer {eff}"
        if self.include_referer_headers:
            headers["HTTP-Referer"] = referer_url
            headers["X-Title"] = "Cybercantina"
        return headers

    def parse_models(self, payload: dict[str, Any]) -> list[ProviderModelInfo]:
        return parse_openai_models(payload)

    def _map_probe_http_error(self, status_code: int) -> ProbeOutcome:
        if status_code == 401:
            return ProbeOutcome(False, error_code="unauthorized", error=f"Invalid {self.display_name} API key.")
        if status_code == 403:
            return ProbeOutcome(False, error_code="forbidden", error=f"{self.display_name} access forbidden.")
        if status_code == 404:
            return ProbeOutcome(False, error_code="not_found", error=f"{self.display_name} /models endpoint was not found.")
        if status_code == 502:
            return ProbeOutcome(False, error_code="connect_refused", error=f"{self.display_name} gateway unavailable (502).")
        return ProbeOutcome(False, error_code="unknown", error=f"HTTP {status_code}")

    async def probe(
        self,
        root_url: str,
        token: str | None,
        *,
        client: httpx.AsyncClient,
    ) -> ProbeOutcome:
        """Probe an OpenAI-compatible server via GET {root_url}/models."""
        headers = self.build_probe_headers(token)
        try:
            resp = await client.get(
                self.models_url(root_url),
                headers=headers,
                timeout=self.probe_timeout_seconds,
            )
            if resp.status_code == 200:
                try:
                    payload = resp.json()
                except ValueError:
                    return ProbeOutcome(
                        False,
                        error_code="bad_payload",
                        error=f"{self.display_name} returned a non-JSON model list.",
                    )
                if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                    return ProbeOutcome(
                        False,
                        error_code="bad_payload",
                        error=f"{self.display_name} returned an unexpected model list.",
                    )
                try:
                    models = self.parse_models(payload)
                except (ValueError, KeyError):
                    return ProbeOutcome(
                        False,
                        error_code="bad_payload",
                        error=f"{self.display_name} returned a malformed model list.",
                    )
                return ProbeOutcome(True, "openai_compat", models)
            return self._map_probe_http_error(resp.status_code)
        except Exception as exc:  # noqa: BLE001
            code, text = classify_probe_exception(exc)
            return ProbeOutcome(False, error_code=code, error=text)

    def build_chat_payload(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        max_tokens: int,
        stream: bool,
        json_mode: bool = False,
        json_schema: dict[str, Any] | None = None,
        disable_reasoning: bool = False,
        reasoning_effort: ExplicitReasoningEffort | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | None = None,
        prompt_cache_ttl: str = "off",
        cache_breakpoints: Sequence[int] | None = None,
        samplers: dict[str, int | float] | None = None,
        reasoning_supported_efforts: Sequence[str] | None = None,
        supported_parameters: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        eff_max_tokens = max(max_tokens, self.min_max_tokens) if self.min_max_tokens else max_tokens
        wire_messages = (
            apply_prompt_cache_control(messages, cache_breakpoints, prompt_cache_ttl)
            if (
                self.supports_explicit_prompt_cache
                and prompt_cache_ttl in ("5m", "1h")
                and is_claude_model_id(model)
                and cache_breakpoints
            )
            else messages
        )
        payload: dict[str, Any] = {
            "model": model,
            "messages": wire_messages,
            "temperature": temperature,
            "max_tokens": eff_max_tokens,
            "stream": stream,
        }
        if not stream and (json_mode or json_schema is not None) and not is_claude_model_id(model):
            payload["response_format"] = {"type": "json_object"}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = tool_choice or "auto"
        eff_reasoning: ExplicitReasoningEffort | None = (
            reasoning_effort
            if reasoning_effort is not None
            else ("off" if disable_reasoning else None)
        )
        if eff_reasoning is not None:
            self.apply_reasoning_effort(
                payload,
                eff_reasoning,
                supported_efforts=reasoning_supported_efforts,
                supported_parameters=supported_parameters,
            )
        if samplers:
            claude_model = is_claude_model_id(model)
            for key, val in samplers.items():
                if key not in OPENAI_COMPAT_SAMPLER_KEYS:
                    continue
                if claude_model and key == "top_p":
                    continue
                payload[key] = val
        return payload

    def apply_disable_reasoning(
        self,
        payload: dict[str, Any],
        *,
        supported_efforts: Sequence[str] | None = None,
    ) -> None:
        """Hook for providers with reasoning-suppression fields (no-op on generic OpenAI APIs)."""
        return None

    def apply_reasoning_effort(
        self,
        payload: dict[str, Any],
        effort: ExplicitReasoningEffort,
        *,
        supported_efforts: Sequence[str] | None = None,
        supported_parameters: Sequence[str] | None = None,
    ) -> None:
        """Apply explicit reasoning effort on generic OpenAI-compatible payloads."""
        if effort == "off":
            params_lower = {str(p).strip().lower() for p in (supported_parameters or ())}
            if "reasoning_effort" in params_lower:
                payload["reasoning_effort"] = "none"
            else:
                self.apply_disable_reasoning(payload, supported_efforts=supported_efforts)
            return
        payload["reasoning_effort"] = effort

    def next_bad_request_payload(
        self,
        payload: dict[str, Any],
        error_text_lower: str,
        attempt: int,
        *,
        is_suppress_mode: bool = True,
        long_form: bool = False,
    ) -> dict[str, Any] | None:
        """Return an adjusted payload to retry on HTTP 400, or None to stop retrying."""
        if "response_format" in payload and (
            any(marker in error_text_lower for marker in _RESPONSE_FORMAT_ERR_MARKERS)
            or (attempt == 0 and "format" in error_text_lower)
        ):
            retry = dict(payload)
            retry.pop("response_format", None)
            return retry
        if has_prompt_cache_control(payload.get("messages")) and any(
            marker in error_text_lower for marker in _CACHE_CONTROL_ERR_MARKERS
        ):
            retry = dict(payload)
            retry["messages"] = strip_prompt_cache_control(payload.get("messages"))
            return retry
        if is_non_sampler_bad_request_error(error_text_lower):
            return None
        if "reasoning_effort" in payload:
            retry = dict(payload)
            retry.pop("reasoning_effort", None)
            return retry
        for tier_keys in SAMPLER_FALLBACK_TIERS:
            if any(key in payload for key in tier_keys):
                retry = dict(payload)
                for key in tier_keys:
                    retry.pop(key, None)
                if "repeat_last_n" in payload and "repeat_last_n" not in retry:
                    retry = strip_unwindowed_penalties_from_payload(retry, long_form=long_form)
                return retry
        return None

    def request_semaphore(self, headers: dict[str, str]) -> contextlib.AbstractAsyncContextManager[Any]:
        return contextlib.nullcontext()

    async def resolve_model_fallback(
        self,
        client: httpx.AsyncClient,
        root_url: str,
        headers: dict[str, str],
        current_model: str,
        status_code: int,
        error_text: str,
    ) -> tuple[str | None, str | None]:
        """Optional hook for providers that can substitute an offline model.

        Returns ``(fallback_model, fatal_error_message)``.
        """
        return None, None


def select_initial_disable_reasoning_payload(
    supported_efforts: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Choose the least-thinking reasoning config supported by the target model."""
    efforts = {str(e).strip().lower() for e in (supported_efforts or ()) if str(e).strip()}
    if efforts:
        if "none" in efforts:
            return {"effort": "none"}
        if "minimal" in efforts:
            return {"effort": "minimal", "exclude": True}
        if "low" in efforts:
            return {"effort": "low", "exclude": True}
        return {"exclude": True}
    return {"effort": "none"}


class _ReasoningObjectOpenAICompatProvider(OpenAICompatProvider):
    """Shared reasoning-object suppression behavior for OpenRouter and NanoGPT."""

    include_referer_headers: bool = True
    requires_server_api_key: bool = True

    def apply_disable_reasoning(
        self,
        payload: dict[str, Any],
        *,
        supported_efforts: Sequence[str] | None = None,
    ) -> None:
        payload["reasoning"] = select_initial_disable_reasoning_payload(supported_efforts)

    def apply_reasoning_effort(
        self,
        payload: dict[str, Any],
        effort: ExplicitReasoningEffort,
        *,
        supported_efforts: Sequence[str] | None = None,
        supported_parameters: Sequence[str] | None = None,
    ) -> None:
        if effort == "off":
            if supported_efforts is not None:
                self.apply_disable_reasoning(payload, supported_efforts=supported_efforts)
            else:
                self.apply_disable_reasoning(payload)
            return
        clamped = clamp_effort_to_supported(effort, supported_efforts)
        payload["reasoning"] = {"effort": clamped, "exclude": True}

    def next_bad_request_payload(
        self,
        payload: dict[str, Any],
        error_text_lower: str,
        attempt: int,
        *,
        is_suppress_mode: bool = True,
        long_form: bool = False,
    ) -> dict[str, Any] | None:
        if "reasoning" in payload and any(
            marker in error_text_lower for marker in ("reasoning", "effort", "thinking", "exclude")
        ):
            retry = dict(payload)
            reasoning_cfg = payload.get("reasoning")
            if not is_suppress_mode:
                if (
                    isinstance(reasoning_cfg, dict)
                    and "effort" in reasoning_cfg
                    and reasoning_cfg.get("exclude")
                ):
                    retry["reasoning"] = {"effort": reasoning_cfg["effort"]}
                    return retry
                retry.pop("reasoning", None)
                return retry
            effort = (
                str(reasoning_cfg.get("effort") or "").strip().lower()
                if isinstance(reasoning_cfg, dict)
                else ""
            )
            if effort == "none":
                retry["reasoning"] = {"effort": "minimal", "exclude": True}
                return retry
            if effort == "minimal":
                retry["reasoning"] = {"effort": "low", "exclude": True}
                return retry
            if effort == "low":
                retry["reasoning"] = {"exclude": True}
                return retry
            retry.pop("reasoning", None)
            return retry
        return super().next_bad_request_payload(
            payload,
            error_text_lower,
            attempt,
            is_suppress_mode=is_suppress_mode,
            long_form=long_form,
        )


class OpenRouterProvider(_ReasoningObjectOpenAICompatProvider):
    """OpenRouter cloud API extension: /auth/key probe + shared catalog cache."""

    provider_type: str = "openrouter"
    display_name: str = "OpenRouter"
    default_base_url: str | None = OPENROUTER_DEFAULT_BASE_URL
    persist_probed_models: bool = False

    async def probe(
        self,
        root_url: str,
        token: str | None,
        *,
        client: httpx.AsyncClient,
    ) -> ProbeOutcome:
        if not self.effective_token(token):
            return ProbeOutcome(False, error_code="unauthorized", error="OpenRouter API key is required.")
        auth_url = f"{root_url.rstrip('/')}/auth/key"
        try:
            resp = await client.get(
                auth_url,
                headers=self.build_probe_headers(token),
                timeout=self.probe_timeout_seconds,
            )
            if resp.status_code == 200:
                try:
                    models = await openrouter_catalog_service.get_models(client=client)
                except Exception:  # noqa: BLE001
                    models = openrouter_catalog_service.get_cached_models_sync()
                return ProbeOutcome(True, "openai_compat", models)
            if resp.status_code == 401:
                return ProbeOutcome(False, error_code="unauthorized", error="Invalid OpenRouter API key.")
            if resp.status_code == 403:
                return ProbeOutcome(False, error_code="forbidden", error="OpenRouter API key forbidden or restricted.")
            return ProbeOutcome(False, error_code="unknown", error=f"HTTP {resp.status_code}")
        except Exception as exc:  # noqa: BLE001
            code, text = classify_probe_exception(exc)
            return ProbeOutcome(False, error_code=code, error=text)


class NanoGPTProvider(_ReasoningObjectOpenAICompatProvider):
    """NanoGPT cloud API extension: /models + supplemental /embedding-models catalog."""

    provider_type: str = "nanogpt"
    display_name: str = "NanoGPT"
    default_base_url: str | None = NANOGPT_DEFAULT_BASE_URL
    supports_explicit_prompt_cache: bool = False

    async def probe(
        self,
        root_url: str,
        token: str | None,
        *,
        client: httpx.AsyncClient,
    ) -> ProbeOutcome:
        root = root_url.rstrip("/")
        headers = self.build_probe_headers(token)
        try:
            resp = await client.get(
                self.models_url(root),
                headers=headers,
                timeout=self.probe_timeout_seconds,
            )
            if resp.status_code == 200:
                try:
                    chat_payload = resp.json()
                except ValueError:
                    return ProbeOutcome(False, error_code="bad_payload", error="NanoGPT returned a non-JSON model list.")
                if not isinstance(chat_payload, dict) or not isinstance(chat_payload.get("data"), list):
                    return ProbeOutcome(False, error_code="bad_payload", error="NanoGPT returned an unexpected model list.")
                embed_payload: dict[str, Any] | None = None
                try:
                    embed_resp = await client.get(f"{root}/embedding-models", headers=headers, timeout=3.0)
                    if embed_resp.status_code == 200:
                        candidate = embed_resp.json()
                        if isinstance(candidate, dict) and isinstance(candidate.get("data"), list):
                            embed_payload = candidate
                except Exception:  # noqa: BLE001 - embedding catalog is supplemental to chat models
                    embed_payload = None
                return ProbeOutcome(True, "openai_compat", parse_nanogpt_models(chat_payload, embed_payload))
            return self._map_probe_http_error(resp.status_code)
        except Exception as exc:  # noqa: BLE001
            code, text = classify_probe_exception(exc)
            return ProbeOutcome(False, error_code=code, error=text)


class AIHordeProvider(OpenAICompatProvider):
    """AI Horde crowdsourced gateway extension: anonymous key fallback, capacity sorting, offline model fallback."""

    provider_type: str = "aihorde"
    display_name: str = "AI Horde"
    default_base_url: str | None = AIHORDE_DEFAULT_BASE_URL
    requires_server_api_key: bool = False
    min_max_tokens: int | None = 16
    include_referer_headers: bool = True
    supports_explicit_prompt_cache: bool = False

    def effective_token(self, token: str | None) -> str | None:
        return (token or "").strip() or _AIHORDE_ANON_TOKEN

    def parse_models(self, payload: dict[str, Any]) -> list[ProviderModelInfo]:
        return parse_aihorde_models(payload)

    def apply_disable_reasoning(
        self,
        payload: dict[str, Any],
        *,
        supported_efforts: Sequence[str] | None = None,
    ) -> None:
        payload["reasoning_effort"] = "none"

    def apply_reasoning_effort(
        self,
        payload: dict[str, Any],
        effort: ExplicitReasoningEffort,
        *,
        supported_efforts: Sequence[str] | None = None,
        supported_parameters: Sequence[str] | None = None,
    ) -> None:
        if effort == "off":
            self.apply_disable_reasoning(payload, supported_efforts=supported_efforts)
            return
        payload["reasoning_effort"] = effort

    def request_semaphore(self, headers: dict[str, str]) -> contextlib.AbstractAsyncContextManager[Any]:
        if _AIHORDE_ANON_TOKEN in headers.get("Authorization", ""):
            return _AIHORDE_ANON_SEMAPHORE
        return contextlib.nullcontext()

    async def resolve_model_fallback(
        self,
        client: httpx.AsyncClient,
        root_url: str,
        headers: dict[str, str],
        current_model: str,
        status_code: int,
        error_text: str,
    ) -> tuple[str | None, str | None]:
        lowered = error_text.lower()
        if status_code not in (403, 404) or not (
            "unknownchatmodel" in lowered or "noeligibleworker" in lowered or "model" in lowered
        ):
            return None, None
        try:
            resp = await client.get(self.models_url(root_url), headers=headers, timeout=5.0)
            if resp.status_code == 200:
                parsed = parse_aihorde_models(resp.json())
                for model_info in parsed:
                    if model_info.name != current_model:
                        return model_info.name, None
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to fetch AI Horde fallback models: %s", exc)
        return (
            None,
            f"AI Horde model '{current_model}' is currently offline on the network (no workers available). "
            "Please choose an active model in Settings.",
        )


DEFAULT_OPENAI_COMPAT_PROVIDER = OpenAICompatProvider()

OPENAI_COMPAT_PROVIDERS: dict[str, OpenAICompatProvider] = {
    adapter.provider_type: adapter
    for adapter in (
        DEFAULT_OPENAI_COMPAT_PROVIDER,
        OpenRouterProvider(),
        NanoGPTProvider(),
        AIHordeProvider(),
    )
}

OPENAI_COMPAT_PROVIDER_TYPES: tuple[str, ...] = tuple(OPENAI_COMPAT_PROVIDERS.keys())


def get_openai_compat_provider(provider_type: str) -> OpenAICompatProvider | None:
    """Return the OpenAI-compatible adapter for ``provider_type``, or None for non-OpenAI-compat types."""
    return OPENAI_COMPAT_PROVIDERS.get(provider_type)


def is_openai_compat_provider(provider_type: str) -> bool:
    """Return True if ``provider_type`` is handled by the OpenAI-compatible adapter hierarchy."""
    return provider_type in OPENAI_COMPAT_PROVIDERS
