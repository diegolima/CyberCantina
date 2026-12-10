"""Ollama-first & OpenAI-compatible LLM client facade preserving monkeypatch seams."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import aclosing
from typing import Any, TypeVar
import httpx
from pydantic import BaseModel

from app.config import ModelProfile, persist_settings, settings  # noqa: F401
from app.engine.llm.discovery_and_target import (  # noqa: F401
    _CLOUD_OPENAI_PROVIDER_TYPES, _EMBED_MODEL_KEYWORDS, CallTarget,
    OllamaModelInfo, OllamaStatusResponse, _build_ollama_options,
    _get_aihorde_fallback_model, _public_referer_url, _status_for_profile,
    auto_configure_ollama_models, build_call_target, format_ollama_keep_alive,
    get_chat_completions_url, get_ollama_root_url, get_openai_v1_url,
    query_ollama_status,
)
from app.engine.llm.errors_and_tools import (  # noqa: F401
    ContentFilterBlockedError, EmptyTruncatedOutputError, ToolsUnsupportedError, _coerce_tool_arguments,
    _estimate_messages_tokens_local, _estimate_text_tokens_local,
    _format_messages_for_ollama_tools, _format_messages_for_openai_tools,
    _inline_json_schema_defs, _is_safety_finish_reason, _is_safety_http_error,
    _is_safety_relay_error, _is_tools_unsupported_error_text, _parse_tool_calls,
    build_structured_retry_message, extract_json_object,
    prepare_structured_json_schema,
)
from app.engine.llm.telemetry_and_cache import (  # noqa: F401
    _coerce_nonneg_int, _coerce_opt_cost_usd, _coerce_provider_color,
    _normalize_finish_reason, _ns_to_ms, _pick_cache_token_count,
    _record_llm_telemetry, _resolve_telemetry_context_ceiling,
    compute_four_zone_cache_breakpoints, extract_cache_token_usage,
)
from app.engine.llm.transport_ollama import (
    try_complete_text_ollama, try_complete_with_tools_ollama, try_stream_chat_ollama,
)
from app.engine.llm.transport_openai import (
    complete_text_openai, complete_with_tools_openai, stream_chat_openai,
)
from app.engine.llm.transport_relay import (
    complete_text_relay, complete_with_tools_relay, stream_chat_relay,
)
from app.providers.local_relay import RelayUnavailableError, local_relay_hub  # noqa: F401
from app.providers.openai_compat import get_openai_compat_provider, is_openai_compat_provider  # noqa: F401
from app.providers.openrouter_catalog import openrouter_catalog_service  # noqa: F401
from app.providers.probe import probe_service  # noqa: F401
from app.providers.reasoning import (
    ExplicitReasoningEffort,
    normalize_reasoning_effort,
    resolve_effective_reasoning_effort,
)
from app.providers.resolver import ProviderUnavailableError  # noqa: F401
from app.schemas.llm_tools import LlmToolCall, LlmToolCompletionResult, LlmToolDefinition  # noqa: F401
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.llm")

T = TypeVar("T", bound=BaseModel)


def _is_ollama_profile_hint(profile: ModelProfile) -> bool:
    """Zero-I/O check for whether ``profile`` targets Ollama (for structured token floor sizing)."""
    resolved = getattr(profile, "resolved", None)
    if resolved is not None:
        return getattr(resolved, "type", None) in ("ollama", "browser_ollama")
    if getattr(profile, "provider_id", None):
        return False
    base = (getattr(profile, "base_url", "") or "").lower()
    return "11434" in base or "localhost" in base or "127.0.0.1" in base


def _resolve_profile_reasoning(
    profile: ModelProfile,
    *,
    disable_reasoning: bool,
    is_ollama: bool,
) -> tuple[ExplicitReasoningEffort | None, bool]:
    effort = normalize_reasoning_effort(getattr(profile, "reasoning_effort", "auto"))
    effective = resolve_effective_reasoning_effort(
        effort,
        default_suppress=disable_reasoning,
        is_ollama=is_ollama,
    )
    return effective, (effective == "off")


class LLMClient:
    """Async client supporting both native Ollama (/api/chat) and OpenAI-compatible (/v1/chat/completions)."""

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None

    async def get_http_client(self, timeout: float | None = None) -> httpx.AsyncClient:
        """Return a persistent AsyncClient connection pool, recreating if closed."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                limits=httpx.Limits(max_keepalive_connections=20, max_connections=50),
                timeout=timeout or 120.0,
            )
        return self._client

    async def close(self) -> None:
        """Gracefully close the HTTP client connection pool on app shutdown."""
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def complete_text(
        self,
        messages: list[dict[str, str]],
        *,
        profile: ModelProfile | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_mode: bool = False,
        json_schema: dict[str, Any] | None = None,
        disable_reasoning: bool = False,
        apply_samplers: bool = False,
        long_form: bool = False,
    ) -> str:
        """Execute a non-streaming chat completion call against Ollama or OpenAI-compatible server."""
        active_profile = profile or settings.clerk_profile
        temp = temperature if temperature is not None else active_profile.temperature
        max_tok = max_tokens if max_tokens is not None else active_profile.max_tokens
        started_at = time.monotonic()

        target = await build_call_target(active_profile)
        effective_effort, eff_suppress = _resolve_profile_reasoning(
            active_profile,
            disable_reasoning=disable_reasoning,
            is_ollama=(target.provider_type in ("ollama", "browser_ollama")),
        )

        if target.provider_type in ("browser_ollama", "webgpu") or target.credential_storage == "browser":
            return await complete_text_relay(
                messages=messages, active_profile=active_profile, target=target,
                temperature=temp, max_tokens=max_tok, json_mode=json_mode,
                json_schema=json_schema, disable_reasoning=eff_suppress,
                reasoning_effort=effective_effort, started_at=started_at,
                apply_samplers=apply_samplers, long_form=long_form,
            )

        client = await self.get_http_client(timeout=active_profile.timeout_seconds)

        if not is_openai_compat_provider(target.provider_type):
            ollama_result = await try_complete_text_ollama(
                client=client, messages=messages, active_profile=active_profile, target=target,
                temperature=temp, max_tokens=max_tok, json_mode=json_mode,
                json_schema=json_schema, started_at=started_at,
                apply_samplers=apply_samplers, reasoning_effort=effective_effort,
            )
            if ollama_result is not None:
                return ollama_result

        return await complete_text_openai(
            client=client, messages=messages, active_profile=active_profile, target=target,
            temperature=temp, max_tokens=max_tok, json_mode=json_mode,
            json_schema=json_schema, disable_reasoning=eff_suppress,
            reasoning_effort=effective_effort, started_at=started_at,
            apply_samplers=apply_samplers, long_form=long_form,
        )

    async def complete_structured(
        self,
        messages: list[dict[str, str]],
        schema_cls: type[T],
        *,
        profile: ModelProfile | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        required_properties: list[str] | None = None,
        json_schema: dict[str, Any] | None = None,
        disable_reasoning: bool = False,
    ) -> T:
        """Call Ollama/OpenAI with JSON Schema enforcement and adaptive token headroom."""
        active_profile = profile or settings.clerk_profile
        effective_effort, _ = _resolve_profile_reasoning(
            active_profile,
            disable_reasoning=disable_reasoning,
            is_ollama=_is_ollama_profile_hint(active_profile),
        )
        initial_floor = 2048 if effective_effort == "off" else 4096
        retry_floor = 4096 if effective_effort == "off" else 6144
        effective_max_tokens = max(max_tokens or active_profile.max_tokens, initial_floor)
        effective_schema = prepare_structured_json_schema(
            schema_cls, required_properties=required_properties, json_schema=json_schema,
        )
        try:
            raw = await self.complete_text(
                messages, profile=active_profile, max_tokens=effective_max_tokens,
                temperature=temperature, json_mode=True, json_schema=effective_schema,
                disable_reasoning=disable_reasoning,
            )
            return schema_cls.model_validate(extract_json_object(raw))
        except (RelayUnavailableError, ProviderUnavailableError, ContentFilterBlockedError):
            raise
        except Exception as first_exc:
            logger.warning(
                "Structured JSON schema call for %s failed (%s); retrying with json_mode.",
                schema_cls.__name__, sanitize_log_value(first_exc),
            )
            raw_retry = await self.complete_text(
                [*messages, build_structured_retry_message(effective_schema)],
                profile=active_profile, max_tokens=max(effective_max_tokens, retry_floor),
                temperature=temperature, json_mode=True, json_schema=None,
                disable_reasoning=disable_reasoning,
            )
            return schema_cls.model_validate(extract_json_object(raw_retry))

    async def complete_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[LlmToolDefinition],
        *,
        profile: ModelProfile | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        disable_reasoning: bool = True,
    ) -> LlmToolCompletionResult:
        """Execute one non-streaming chat turn with function tools across Ollama, OpenAI-compat, or Relay."""
        active_profile = profile or settings.clerk_profile
        temp = temperature if temperature is not None else active_profile.temperature
        max_tok = max_tokens if max_tokens is not None else active_profile.max_tokens
        started_at = time.monotonic()

        target = await build_call_target(active_profile)
        if target.provider_type in ("webgpu", "aihorde"):
            raise ToolsUnsupportedError(
                f"Provider '{target.provider_type}' does not support native tool calling."
            )

        tool_dicts = [t.to_openai_tool() for t in tools]
        effective_effort, eff_suppress = _resolve_profile_reasoning(
            active_profile,
            disable_reasoning=disable_reasoning,
            is_ollama=(target.provider_type in ("ollama", "browser_ollama")),
        )

        if target.provider_type == "browser_ollama" or target.credential_storage == "browser":
            return await complete_with_tools_relay(
                messages=messages, tool_dicts=tool_dicts, active_profile=active_profile,
                target=target, temperature=temp, max_tokens=max_tok,
                disable_reasoning=eff_suppress, reasoning_effort=effective_effort,
                started_at=started_at,
            )

        client = await self.get_http_client(timeout=active_profile.timeout_seconds)

        if not is_openai_compat_provider(target.provider_type):
            ollama_result = await try_complete_with_tools_ollama(
                client=client, messages=messages, tool_dicts=tool_dicts,
                active_profile=active_profile, target=target, temperature=temp,
                max_tokens=max_tok, disable_reasoning=eff_suppress,
                reasoning_effort=effective_effort, started_at=started_at,
            )
            if ollama_result is not None:
                return ollama_result

        return await complete_with_tools_openai(
            client=client, messages=messages, tool_dicts=tool_dicts,
            active_profile=active_profile, target=target, temperature=temp,
            max_tokens=max_tok, disable_reasoning=eff_suppress,
            reasoning_effort=effective_effort, started_at=started_at,
        )

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        profile: ModelProfile | None = None,
        disable_reasoning: bool = False,
        cache_breakpoints: Sequence[int] | None = None,
        apply_samplers: bool = False,
        long_form: bool = False,
    ) -> AsyncIterator[str]:
        """Stream token deltas from Ollama (/api/chat or /v1/chat/completions) or OpenRouter."""
        active_profile = profile or settings.actor_profile
        started_at = time.monotonic()
        target = await build_call_target(active_profile)
        effective_effort, eff_suppress = _resolve_profile_reasoning(
            active_profile,
            disable_reasoning=disable_reasoning,
            is_ollama=(target.provider_type in ("ollama", "browser_ollama")),
        )

        if target.provider_type in ("browser_ollama", "webgpu") or target.credential_storage == "browser":
            async with aclosing(stream_chat_relay(
                messages=messages, active_profile=active_profile, target=target,
                disable_reasoning=eff_suppress, reasoning_effort=effective_effort,
                cache_breakpoints=cache_breakpoints, started_at=started_at,
                apply_samplers=apply_samplers, long_form=long_form,
            )) as stream:
                async for delta in stream:
                    yield delta
            return
        client = await self.get_http_client(timeout=active_profile.timeout_seconds)
        if not is_openai_compat_provider(target.provider_type):
            stream_state = {"entered_http_200": False}
            async with aclosing(try_stream_chat_ollama(
                client=client, messages=messages, active_profile=active_profile, target=target,
                started_at=started_at, stream_state=stream_state,
                apply_samplers=apply_samplers, reasoning_effort=effective_effort,
            )) as stream:
                async for delta in stream:
                    yield delta
            if stream_state["entered_http_200"]:
                return
        async with aclosing(stream_chat_openai(
            client=client, messages=messages, active_profile=active_profile, target=target,
            disable_reasoning=eff_suppress, reasoning_effort=effective_effort,
            cache_breakpoints=cache_breakpoints, started_at=started_at,
            apply_samplers=apply_samplers, long_form=long_form,
        )) as stream:
            async for delta in stream:
                yield delta


llm_client = LLMClient()
