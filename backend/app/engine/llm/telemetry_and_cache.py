"""Prompt-cache breakpoint/usage helpers and turn telemetry recording for LLM calls."""

from __future__ import annotations

import inspect
import math
import time
from collections.abc import Sequence
from typing import Any

from app.config import ModelProfile
from app.engine.llm.discovery_and_target import CallTarget
from app.engine.llm.errors_and_tools import (
    _estimate_messages_tokens_local,
    _estimate_text_tokens_local,
)
from app.engine.llm.facade_lookup import resolve_llm_facade_attr
from app.engine.telemetry import (
    active_telemetry_label,
    active_telemetry_phase,
    active_turn_telemetry,
)
from app.providers.capability_cache import transport_capability_cache
from app.providers.openrouter_catalog import openrouter_catalog_service
from app.providers.probe import probe_service
from app.providers.reasoning import ExplicitReasoningEffort
from app.providers.samplers import resolve_wire_samplers
from app.providers.webgpu_catalog import get_webgpu_max_context
from app.schemas.provider import ProviderColor
from app.schemas.telemetry import LlmCallTelemetry

_VALID_PROVIDER_COLORS: frozenset[str] = frozenset({"neutral", "cyan", "purple", "indigo", "bronze"})


def _coerce_nonneg_int(val: Any) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int) and val >= 0:
        return val
    return None


def _pick_cache_token_count(candidates: tuple[Any, ...]) -> int | None:
    """Return the first positive coerced token count, falling back to 0 if any candidate was 0."""
    saw_zero = False
    for candidate in candidates:
        coerced = _coerce_nonneg_int(candidate)
        if coerced is None:
            continue
        if coerced > 0:
            return coerced
        saw_zero = True
    return 0 if saw_zero else None


def extract_cache_token_usage(usage: Any) -> tuple[int | None, int | None]:
    """Extract ``(cache_read_tokens, cache_creation_tokens)`` across OpenRouter, OpenAI, Gemini, and Anthropic shapes."""
    if not isinstance(usage, dict):
        return None, None
    details = usage.get("prompt_tokens_details")
    details_dict = details if isinstance(details, dict) else {}

    cache_read = _pick_cache_token_count(
        (
            details_dict.get("cached_tokens"),
            usage.get("cache_read_input_tokens"),
            usage.get("cached_tokens"),
        )
    )
    cache_creation = _pick_cache_token_count(
        (
            usage.get("cache_creation_input_tokens"),
            usage.get("cache_write_tokens"),
            details_dict.get("cache_write_tokens"),
        )
    )
    return cache_read, cache_creation


def extract_reasoning_token_usage(usage: Any) -> int | None:
    """Extract provider-reported reasoning/thinking token count from OpenAI/OpenRouter/Anthropic usage shapes."""
    if not isinstance(usage, dict):
        return None
    comp_details = usage.get("completion_tokens_details")
    comp_dict = comp_details if isinstance(comp_details, dict) else {}
    out_details = usage.get("output_tokens_details")
    out_dict = out_details if isinstance(out_details, dict) else {}
    return _pick_cache_token_count(
        (
            comp_dict.get("reasoning_tokens"),
            out_dict.get("reasoning_tokens"),
            usage.get("reasoning_tokens"),
        )
    )


def estimate_thinking_tokens(thinking_text: str | None) -> int | None:
    """Estimate thinking token count (~4 chars/token) when Ollama returns ``message.thinking`` text."""
    cleaned = (thinking_text or "").strip()
    if not cleaned:
        return None
    return max(1, len(cleaned) // 4)


def compute_four_zone_cache_breakpoints(
    messages: Sequence[dict[str, Any]],
) -> tuple[int, ...]:
    """Return sorted message indices for stable 4-Zone KV breakpoints (never Zone 4 tail).

    Layout from ``assemble_four_zone_messages``:
    - Index 0: Zone 1 static system prompt
    - Index 1 (optional): Zone 2 episodic LOD summary (when role == 'system')
    - Indices 2..-2 (optional): Zone 3 append-only recent turns
    - Index -1: Zone 4 ephemeral turn frame + current user message (never cached)
    """
    if len(messages) < 2:
        return ()

    last_eligible = len(messages) - 2
    breakpoints: list[int] = []

    def _has_text(idx: int) -> bool:
        content = messages[idx].get("content")
        return isinstance(content, str) and bool(content.strip())

    if messages[0].get("role") == "system" and _has_text(0):
        breakpoints.append(0)

    has_zone2_system = last_eligible >= 1 and messages[1].get("role") == "system"
    if has_zone2_system and _has_text(1):
        breakpoints.append(1)

    z3_start = 2 if has_zone2_system else 1
    for idx in range(last_eligible, z3_start - 1, -1):
        if messages[idx].get("role") != "system" and _has_text(idx):
            breakpoints.append(idx)
            break

    return tuple(breakpoints)


def _coerce_provider_color(raw: Any) -> ProviderColor | None:
    if isinstance(raw, str) and raw in _VALID_PROVIDER_COLORS:
        return raw  # type: ignore[return-value]
    return None


def _ns_to_ms(raw_ns: Any) -> int | None:
    if isinstance(raw_ns, bool) or raw_ns is None:
        return None
    if isinstance(raw_ns, (int, float)):
        val = float(raw_ns)
        if math.isfinite(val) and val > 0.0:
            return max(1, round(val / 1_000_000.0))
    return None


def _coerce_opt_cost_usd(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        if math.isfinite(val) and val >= 0.0:
            return val
    return None


def _normalize_finish_reason(raw: Any) -> str:
    if not raw:
        return "unknown"
    s = str(raw).strip().lower()
    if s in ("stop", "end_turn", "eos"):
        return "stop"
    if s in ("length", "max_tokens"):
        return "length"
    if s in ("error", "content_filter"):
        return s
    return s


def _resolve_telemetry_context_ceiling(
    profile: ModelProfile,
    provider_type: str,
    provider_id: str | None,
    *,
    model_name: str | None = None,
) -> int | None:
    effective_model = model_name or profile.model
    ctx = getattr(profile, "context_size", None)
    if provider_type == "webgpu":
        wgpu_max = get_webgpu_max_context(effective_model)
        if ctx is not None and int(ctx) > 0:
            return min(int(ctx), wgpu_max)
        return wgpu_max
    if provider_type in ("ollama", "browser_ollama"):
        if ctx is not None and int(ctx) > 0:
            return int(ctx)
        return None
    if provider_type == "openrouter":
        catalog_svc = resolve_llm_facade_attr(
            "openrouter_catalog_service", openrouter_catalog_service
        )
        for m in catalog_svc.get_cached_models_sync():
            if m.name == effective_model and m.context_length and m.context_length > 0:
                return m.context_length
    probe_svc = resolve_llm_facade_attr("probe_service", probe_service)
    return probe_svc.get_cached_model_context_length(provider_id, effective_model)


def _record_llm_telemetry(
    *,
    messages: list[dict[str, Any]],
    output_text: str,
    profile: ModelProfile,
    provider_type: str,
    provider_id: str | None,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    finish_reason: Any,
    started_at: float,
    retries: int = 0,
    error: str | None = None,
    model_override: str | None = None,
    provider_name: str | None = None,
    provider_color: str | None = None,
    ttft_ms: int | None = None,
    eval_duration_ms: int | None = None,
    cost_usd: float | None = None,
    cache_read_tokens: int | None = None,
    cache_creation_tokens: int | None = None,
    reasoning_tokens: int | None = None,
) -> None:
    collector = active_turn_telemetry.get()
    phase = active_telemetry_phase.get()
    if collector is None or phase is None:
        return
    effective_model = model_override or profile.model
    exact_prompt = _coerce_nonneg_int(prompt_tokens)
    exact_completion = _coerce_nonneg_int(completion_tokens)
    if exact_prompt is not None and exact_completion is not None:
        usage_source = "exact"
        p_tok = exact_prompt
        c_tok = exact_completion
    else:
        usage_source = "estimated"
        p_tok = exact_prompt if exact_prompt is not None else _estimate_messages_tokens_local(messages)
        c_tok = exact_completion if exact_completion is not None else _estimate_text_tokens_local(output_text)

    label = active_telemetry_label.get() or phase
    duration_ms = max(0, int((time.monotonic() - started_at) * 1000))
    collector.record_call(
        LlmCallTelemetry(
            phase=phase,
            label=label,
            model=effective_model,
            provider_type=provider_type,
            provider_id=provider_id,
            provider_name=provider_name,
            provider_color=_coerce_provider_color(provider_color),
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            reasoning_tokens=_coerce_nonneg_int(reasoning_tokens),
            cache_read_tokens=_coerce_nonneg_int(cache_read_tokens),
            cache_creation_tokens=_coerce_nonneg_int(cache_creation_tokens),
            usage_source=usage_source,
            context_ceiling=_resolve_telemetry_context_ceiling(
                profile,
                provider_type,
                provider_id,
                model_name=effective_model,
            ),
            finish_reason=_normalize_finish_reason(finish_reason),
            retries=retries,
            duration_ms=duration_ms,
            ttft_ms=_coerce_nonneg_int(ttft_ms),
            eval_duration_ms=_coerce_nonneg_int(eval_duration_ms),
            cost_usd=_coerce_opt_cost_usd(cost_usd),
            error=error,
        )
    )


def apply_openai_capability_cache(
    payload: dict[str, Any],
    *,
    target: CallTarget,
    model: str,
    disable_reasoning: bool,
    reasoning_effort: ExplicitReasoningEffort | None = None,
    long_form: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return ``(active_payload, pre_retry_snapshot)`` after applying cached downgrades."""
    active_payload = transport_capability_cache.apply_to_payload(
        payload,
        provider_scope=target.provider_id or target.provider_type,
        root_url=target.root_url,
        model=model,
        disable_reasoning=disable_reasoning,
        reasoning_effort=reasoning_effort,
        long_form=long_form,
    )
    return active_payload, dict(active_payload)


def record_openai_capability_downgrade(
    *,
    target: CallTarget,
    model: str,
    initial_payload: dict[str, Any],
    final_payload: dict[str, Any],
    disable_reasoning: bool,
    reasoning_effort: ExplicitReasoningEffort | None = None,
    retries: int,
    used_fallback: bool,
    long_form: bool = False,
) -> None:
    """Persist successful HTTP 200 sampler/reasoning downgrades when no fallback substituted the model."""
    if retries <= 0 or used_fallback:
        return
    transport_capability_cache.record_downgrade(
        provider_scope=target.provider_id or target.provider_type,
        root_url=target.root_url,
        model=model,
        initial_payload=initial_payload,
        final_payload=final_payload,
        disable_reasoning=disable_reasoning,
        reasoning_effort=reasoning_effort,
        long_form=long_form,
    )


def attach_openai_samplers_kwarg(
    adapter: Any,
    build_kwargs: dict[str, Any],
    *,
    active_profile: ModelProfile,
    target: CallTarget,
    apply_samplers: bool,
    max_tokens: int | None = None,
    long_form: bool = False,
) -> None:
    if not apply_samplers:
        return
    eff_max_tokens = max_tokens if max_tokens is not None else active_profile.max_tokens
    wire_samplers = resolve_wire_samplers(
        getattr(active_profile, "samplers", None),
        target_format="openai",
        provider_type=target.provider_type,
        model=active_profile.model,
        supported_parameters=target.supported_parameters,
        max_tokens=eff_max_tokens,
        long_form=long_form,
    )
    if not wire_samplers:
        return
    try:
        sig = inspect.signature(adapter.build_chat_payload)
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        if has_varkw or "samplers" in sig.parameters:
            build_kwargs["samplers"] = wire_samplers
    except (ValueError, TypeError):
        pass


def attach_openai_reasoning_kwargs(
    adapter: Any,
    build_kwargs: dict[str, Any],
    *,
    target: CallTarget,
    reasoning_effort: ExplicitReasoningEffort | None,
) -> None:
    try:
        sig = inspect.signature(adapter.build_chat_payload)
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        if target.reasoning_supported_efforts and (
            has_varkw or "reasoning_supported_efforts" in sig.parameters
        ):
            build_kwargs["reasoning_supported_efforts"] = target.reasoning_supported_efforts
        if target.supported_parameters and (has_varkw or "supported_parameters" in sig.parameters):
            build_kwargs["supported_parameters"] = target.supported_parameters
        if reasoning_effort is not None and (has_varkw or "reasoning_effort" in sig.parameters):
            build_kwargs["reasoning_effort"] = reasoning_effort
    except (ValueError, TypeError):
        pass


def next_openai_bad_request_payload(
    adapter: Any,
    payload: dict[str, Any],
    err_text_lower: str,
    attempt: int,
    *,
    is_suppress_mode: bool,
    long_form: bool = False,
) -> dict[str, Any] | None:
    try:
        sig = inspect.signature(adapter.next_bad_request_payload)
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        extra_kwargs: dict[str, Any] = {}
        if has_varkw or "is_suppress_mode" in sig.parameters:
            extra_kwargs["is_suppress_mode"] = is_suppress_mode
        if has_varkw or "long_form" in sig.parameters:
            extra_kwargs["long_form"] = long_form
        if extra_kwargs:
            return adapter.next_bad_request_payload(
                payload, err_text_lower, attempt, **extra_kwargs
            )
    except (ValueError, TypeError):
        pass
    return adapter.next_bad_request_payload(payload, err_text_lower, attempt)
