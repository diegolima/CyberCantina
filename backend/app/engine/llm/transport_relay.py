"""Browser Ollama / WebGPU local relay transport helpers for LLMClient."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Sequence
from typing import Any

from app.config import ModelProfile
from app.engine.llm.discovery_and_target import CallTarget, format_ollama_keep_alive
from app.engine.llm.errors_and_tools import (
    ContentFilterBlockedError,
    EmptyTruncatedOutputError,
    ToolsUnsupportedError,
    _format_messages_for_ollama_tools,
    _format_messages_for_openai_tools,
    _is_safety_finish_reason,
    _is_safety_relay_error,
    _is_tools_unsupported_error_text,
    _parse_tool_calls,
)
from app.engine.llm.facade_lookup import resolve_llm_facade_attr
from app.engine.llm.telemetry_and_cache import _record_llm_telemetry, estimate_thinking_tokens
from app.providers.local_relay import (
    RelayRemoteError,
    RelayStreamUsage,
    local_relay_hub,
    relay_user_context,
)
from app.providers.reasoning import ExplicitReasoningEffort
from app.providers.samplers import resolve_wire_samplers
from app.providers.webgpu_catalog import get_webgpu_max_context
from app.schemas.llm_tools import LlmToolCompletionResult


def _resolve_relay_ctx_size(active_profile: ModelProfile, provider_type: str) -> int | None:
    ctx = getattr(active_profile, "context_size", None)
    if ctx is None:
        return None
    ctx_int = int(ctx)
    if provider_type == "webgpu":
        return min(ctx_int, get_webgpu_max_context(active_profile.model))
    return ctx_int


async def complete_text_relay(
    *,
    messages: list[dict[str, str]],
    active_profile: ModelProfile,
    target: CallTarget,
    temperature: float,
    max_tokens: int,
    json_mode: bool,
    json_schema: dict[str, Any] | None,
    disable_reasoning: bool,
    started_at: float,
    apply_samplers: bool = False,
    reasoning_effort: ExplicitReasoningEffort | None = None,
    long_form: bool = False,
) -> str:
    """Execute a non-streaming text completion over the browser local relay."""
    relay_hub = resolve_llm_facade_attr("local_relay_hub", local_relay_hub)
    ctx = _resolve_relay_ctx_size(active_profile, target.provider_type)
    raw_samplers = getattr(active_profile, "samplers", None)
    canonical_samplers = (
        resolve_wire_samplers(
            raw_samplers,
            target_format="canonical",
            provider_type=target.provider_type,
            model=active_profile.model,
            supported_parameters=target.supported_parameters,
            max_tokens=max_tokens,
            long_form=long_form,
        )
        if apply_samplers
        else {}
    )
    sampler_preset = (
        raw_samplers.preset if (apply_samplers and raw_samplers is not None) else None
    )
    complete_kwargs: dict[str, Any] = {
        "user_id": target.owner_id or target.caller_user_id or relay_user_context.get(),
        "driver": target.provider_type,
        "base_url": target.root_url,
        "model": active_profile.model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "context_size": ctx,
        "keep_alive": format_ollama_keep_alive(getattr(active_profile, "keep_alive_minutes", 30)),
        "json_mode": json_mode,
        "json_schema": json_schema,
        "disable_reasoning": disable_reasoning,
        "timeout": active_profile.timeout_seconds,
        "provider_id": target.provider_id,
    }
    if canonical_samplers:
        complete_kwargs["samplers"] = canonical_samplers
    if sampler_preset:
        complete_kwargs["sampler_preset"] = sampler_preset
    if long_form:
        complete_kwargs["long_form"] = True
    if target.reasoning_supported_efforts:
        complete_kwargs["reasoning_supported_efforts"] = target.reasoning_supported_efforts
    if reasoning_effort is not None:
        complete_kwargs["reasoning_effort"] = reasoning_effort
    if target.supported_parameters:
        complete_kwargs["supported_parameters"] = target.supported_parameters
    try:
        res = await relay_hub.complete(**complete_kwargs)
    except RelayRemoteError as exc:
        if _is_safety_relay_error(exc):
            raise ContentFilterBlockedError(
                "content_filter",
                provider_type=target.provider_type,
                model=active_profile.model,
            ) from exc
        raise
    content = (res.content or "").strip()
    thinking_text = (res.thinking or "").strip()
    is_structured = json_mode or json_schema is not None
    final_text = (
        content
        or (thinking_text if is_structured and thinking_text and "{" in thinking_text else content)
    )
    r_tokens = (
        res.reasoning_tokens
        if res.reasoning_tokens is not None
        else estimate_thinking_tokens(thinking_text)
    )
    _record_llm_telemetry(
        messages=messages,
        output_text=final_text,
        profile=active_profile,
        provider_type=target.provider_type,
        provider_id=target.provider_id,
        provider_name=target.provider_name,
        provider_color=target.provider_color,
        prompt_tokens=res.prompt_tokens,
        completion_tokens=res.completion_tokens,
        finish_reason=res.done_reason,
        started_at=started_at,
        eval_duration_ms=res.eval_duration_ms,
        cost_usd=res.cost_usd,
        cache_read_tokens=res.cache_read_tokens,
        cache_creation_tokens=res.cache_creation_tokens,
        reasoning_tokens=r_tokens,
    )
    if _is_safety_finish_reason(res.done_reason) and not final_text.strip():
        raise ContentFilterBlockedError(
            str(res.done_reason or "content_filter"),
            provider_type=target.provider_type,
            model=active_profile.model,
        )
    return final_text


async def complete_with_tools_relay(
    *,
    messages: list[dict[str, Any]],
    tool_dicts: list[dict[str, Any]],
    active_profile: ModelProfile,
    target: CallTarget,
    temperature: float,
    max_tokens: int,
    disable_reasoning: bool,
    started_at: float,
    reasoning_effort: ExplicitReasoningEffort | None = None,
) -> LlmToolCompletionResult:
    """Execute a native tool-calling completion over the browser local relay."""
    relay_hub = resolve_llm_facade_attr("local_relay_hub", local_relay_hub)
    ctx = getattr(active_profile, "context_size", None)
    is_ollama_wire = target.provider_type in ("browser_ollama", "ollama")
    wire_msgs = (
        _format_messages_for_ollama_tools(messages)
        if is_ollama_wire
        else _format_messages_for_openai_tools(messages)
    )
    tool_kwargs: dict[str, Any] = {
        "user_id": target.owner_id or target.caller_user_id or relay_user_context.get(),
        "driver": target.provider_type,
        "base_url": target.root_url,
        "model": active_profile.model,
        "messages": wire_msgs,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "context_size": int(ctx) if ctx is not None else None,
        "keep_alive": format_ollama_keep_alive(getattr(active_profile, "keep_alive_minutes", 30)),
        "json_mode": False,
        "json_schema": None,
        "disable_reasoning": disable_reasoning,
        "timeout": active_profile.timeout_seconds,
        "provider_id": target.provider_id,
        "tools": tool_dicts,
    }
    if target.reasoning_supported_efforts:
        tool_kwargs["reasoning_supported_efforts"] = target.reasoning_supported_efforts
    if reasoning_effort is not None:
        tool_kwargs["reasoning_effort"] = reasoning_effort
    if target.supported_parameters:
        tool_kwargs["supported_parameters"] = target.supported_parameters
    try:
        res = await relay_hub.complete(**tool_kwargs)
    except RelayRemoteError as exc:
        if exc.code == "tools_unsupported" or _is_tools_unsupported_error_text(str(exc).lower()):
            raise ToolsUnsupportedError(
                f"Model '{active_profile.model}' rejected native tools."
            ) from exc
        raise

    parsed_calls = _parse_tool_calls(res.tool_calls)
    content = (res.content or "").strip()
    thinking_text = (res.thinking or "").strip()
    r_tokens = (
        res.reasoning_tokens
        if res.reasoning_tokens is not None
        else estimate_thinking_tokens(thinking_text)
    )
    _record_llm_telemetry(
        messages=wire_msgs,
        output_text=content or json.dumps([c.model_dump() for c in parsed_calls]),
        profile=active_profile,
        provider_type=target.provider_type,
        provider_id=target.provider_id,
        provider_name=target.provider_name,
        provider_color=target.provider_color,
        prompt_tokens=res.prompt_tokens,
        completion_tokens=res.completion_tokens,
        finish_reason=res.done_reason,
        started_at=started_at,
        eval_duration_ms=res.eval_duration_ms,
        cost_usd=res.cost_usd,
        cache_read_tokens=res.cache_read_tokens,
        cache_creation_tokens=res.cache_creation_tokens,
        reasoning_tokens=r_tokens,
    )
    return LlmToolCompletionResult(
        content=content,
        thinking=(res.thinking or "").strip(),
        tool_calls=parsed_calls,
        done_reason=res.done_reason,
        prompt_tokens=res.prompt_tokens,
        completion_tokens=res.completion_tokens,
    )


async def stream_chat_relay(
    *,
    messages: list[dict[str, str]],
    active_profile: ModelProfile,
    target: CallTarget,
    disable_reasoning: bool,
    cache_breakpoints: Sequence[int] | None,
    started_at: float,
    apply_samplers: bool = False,
    reasoning_effort: ExplicitReasoningEffort | None = None,
    long_form: bool = False,
) -> AsyncIterator[str]:
    """Stream text deltas from the browser local relay with guaranteed telemetry recording."""
    relay_hub = resolve_llm_facade_attr("local_relay_hub", local_relay_hub)
    ctx = _resolve_relay_ctx_size(active_profile, target.provider_type)
    raw_samplers = getattr(active_profile, "samplers", None)
    canonical_samplers = (
        resolve_wire_samplers(
            raw_samplers,
            target_format="canonical",
            provider_type=target.provider_type,
            model=active_profile.model,
            supported_parameters=target.supported_parameters,
            max_tokens=active_profile.max_tokens,
            long_form=long_form,
        )
        if apply_samplers
        else {}
    )
    sampler_preset = (
        raw_samplers.preset if (apply_samplers and raw_samplers is not None) else None
    )
    usage_out: list[RelayStreamUsage] = []
    output_parts: list[str] = []
    first_token_at: float | None = None
    stream_kwargs: dict[str, Any] = {
        "user_id": target.owner_id or target.caller_user_id or relay_user_context.get(),
        "driver": target.provider_type,
        "base_url": target.root_url,
        "model": active_profile.model,
        "messages": messages,
        "temperature": active_profile.temperature,
        "max_tokens": active_profile.max_tokens,
        "context_size": ctx,
        "keep_alive": format_ollama_keep_alive(getattr(active_profile, "keep_alive_minutes", 30)),
        "disable_reasoning": disable_reasoning,
        "timeout": active_profile.timeout_seconds,
        "provider_id": target.provider_id,
        "usage_out": usage_out,
        "prompt_cache_ttl": target.prompt_cache_ttl,
        "cache_breakpoints": cache_breakpoints,
    }
    if canonical_samplers:
        stream_kwargs["samplers"] = canonical_samplers
    if sampler_preset:
        stream_kwargs["sampler_preset"] = sampler_preset
    if long_form:
        stream_kwargs["long_form"] = True
    if target.reasoning_supported_efforts:
        stream_kwargs["reasoning_supported_efforts"] = target.reasoning_supported_efforts
    if reasoning_effort is not None:
        stream_kwargs["reasoning_effort"] = reasoning_effort
    if target.supported_parameters:
        stream_kwargs["supported_parameters"] = target.supported_parameters
    try:
        async for delta in relay_hub.stream(**stream_kwargs):
            if delta and first_token_at is None:
                first_token_at = time.monotonic()
            output_parts.append(delta)
            yield delta
    except RelayRemoteError as exc:
        if _is_safety_relay_error(exc):
            raise ContentFilterBlockedError(
                "content_filter",
                provider_type=target.provider_type,
                model=active_profile.model,
            ) from exc
        raise
    finally:
        u = usage_out[-1] if usage_out else None
        _record_llm_telemetry(
            messages=messages,
            output_text="".join(output_parts),
            profile=active_profile,
            provider_type=target.provider_type,
            provider_id=target.provider_id,
            provider_name=target.provider_name,
            provider_color=target.provider_color,
            prompt_tokens=u.prompt_tokens if u else None,
            completion_tokens=u.completion_tokens if u else None,
            finish_reason=u.done_reason if u else None,
            started_at=started_at,
            ttft_ms=(
                max(0, int((first_token_at - started_at) * 1000))
                if first_token_at is not None
                else None
            ),
            eval_duration_ms=u.eval_duration_ms if u else None,
            cost_usd=u.cost_usd if u else None,
            cache_read_tokens=u.cache_read_tokens if u else None,
            cache_creation_tokens=u.cache_creation_tokens if u else None,
            reasoning_tokens=u.reasoning_tokens if u else None,
        )
    u_final = usage_out[-1] if usage_out else None
    if (
        u_final is not None
        and _is_safety_finish_reason(u_final.done_reason)
        and not "".join(output_parts).strip()
    ):
        raise ContentFilterBlockedError(
            str(u_final.done_reason or "content_filter"),
            provider_type=target.provider_type,
            model=active_profile.model,
        )
    if (
        u_final is not None
        and str(u_final.done_reason or "").strip().lower() == "length"
        and not "".join(output_parts).strip()
    ):
        raise EmptyTruncatedOutputError(
            provider_type=target.provider_type,
            model=active_profile.model,
            max_tokens=active_profile.max_tokens,
        )
