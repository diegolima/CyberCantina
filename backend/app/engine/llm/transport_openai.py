"""OpenAI-compatible (/chat/completions) non-streaming, tool, and SSE streaming helpers."""

from __future__ import annotations

import inspect
import json
import logging
import time
from collections.abc import AsyncIterator, Sequence
from contextlib import aclosing
from typing import Any

import httpx

from app.config import ModelProfile
from app.engine.llm.discovery_and_target import CallTarget, get_chat_completions_url
from app.engine.llm.errors_and_tools import (
    ContentFilterBlockedError,
    EmptyTruncatedOutputError,
    ToolsUnsupportedError,
    _format_messages_for_openai_tools,
    _is_safety_finish_reason,
    _is_safety_http_error,
    _is_tools_unsupported_error_text,
    _parse_tool_calls,
)
from app.engine.llm.facade_lookup import resolve_llm_facade_attr
from app.engine.llm.telemetry_and_cache import (
    _coerce_opt_cost_usd,
    _record_llm_telemetry,
    apply_openai_capability_cache as _apply_capability_cache,
    attach_openai_reasoning_kwargs as _attach_reasoning_kwargs,
    attach_openai_samplers_kwarg as _attach_samplers_kwarg,
    estimate_thinking_tokens,
    extract_cache_token_usage,
    extract_reasoning_token_usage,
    next_openai_bad_request_payload as _next_bad_request_payload,
    record_openai_capability_downgrade as _record_capability_downgrade,
)
from app.providers.openai_compat import (
    DEFAULT_OPENAI_COMPAT_PROVIDER,
    get_openai_compat_provider,
    is_openai_compat_provider,
)
from app.providers.reasoning import ExplicitReasoningEffort
from app.schemas.llm_tools import LlmToolCompletionResult
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.llm")


def _resolve_adapter_and_endpoint(target: CallTarget) -> tuple[Any, str, dict[str, str]]:
    get_adapter = resolve_llm_facade_attr("get_openai_compat_provider", get_openai_compat_provider)
    get_url = resolve_llm_facade_attr("get_chat_completions_url", get_chat_completions_url)
    adapter = get_adapter(target.provider_type) or DEFAULT_OPENAI_COMPAT_PROVIDER
    return adapter, get_url(target), target.openai_headers


def _build_openai_text_payload(
    adapter: Any,
    *,
    messages: list[dict[str, str]],
    active_profile: ModelProfile,
    target: CallTarget,
    temperature: float,
    max_tokens: int,
    json_mode: bool,
    json_schema: dict[str, Any] | None,
    disable_reasoning: bool,
    reasoning_effort: ExplicitReasoningEffort | None,
    apply_samplers: bool,
    long_form: bool = False,
) -> dict[str, Any]:
    build_kwargs: dict[str, Any] = {
        "model": active_profile.model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
        "json_mode": json_mode,
        "json_schema": json_schema,
        "disable_reasoning": disable_reasoning,
    }
    _attach_samplers_kwarg(
        adapter,
        build_kwargs,
        active_profile=active_profile,
        target=target,
        apply_samplers=apply_samplers,
        max_tokens=max_tokens,
        long_form=long_form,
    )
    _attach_reasoning_kwargs(adapter, build_kwargs, target=target, reasoning_effort=reasoning_effort)
    return adapter.build_chat_payload(**build_kwargs)


def _parse_openai_completion_message(
    data: dict[str, Any],
    *,
    json_mode: bool,
    json_schema: dict[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, Any], str, int | None, int | None, int | None]:
    """Extract choice, usage, final text (with JSON-only reasoning salvage), and token metrics."""
    choice0 = data["choices"][0]
    choice_msg = choice0["message"]
    usage = data.get("usage") or {}
    cache_read_tok, cache_create_tok = extract_cache_token_usage(usage)
    raw_content = str(choice_msg.get("content") or "")
    reasoning_fb = str(choice_msg.get("reasoning_content") or choice_msg.get("reasoning") or "")
    final_text = raw_content
    if not raw_content.strip() and (json_mode or json_schema is not None) and "{" in reasoning_fb:
        final_text = reasoning_fb
    reasoning_tok = extract_reasoning_token_usage(usage)
    if reasoning_tok is None and reasoning_fb.strip():
        reasoning_tok = estimate_thinking_tokens(reasoning_fb)
    return choice0, usage, final_text, cache_read_tok, cache_create_tok, reasoning_tok


async def _apply_sync_model_fallback(
    *,
    client: httpx.AsyncClient,
    adapter: Any,
    target: CallTarget,
    v1_url: str,
    headers: dict[str, str],
    active_profile: ModelProfile,
    active_payload: dict[str, Any],
    resp: httpx.Response,
) -> tuple[httpx.Response, dict[str, Any], bool]:
    fallback, fatal_err = await adapter.resolve_model_fallback(
        client, target.root_url, headers, active_profile.model, resp.status_code, resp.text
    )
    if fallback:
        logger.warning(
            "%s model '%s' offline; attempting fallback to '%s'",
            adapter.display_name,
            sanitize_log_value(active_profile.model),
            sanitize_log_value(fallback),
        )
        fallback_payload = dict(active_payload)
        fallback_payload["model"] = fallback
        fallback_resp = await client.post(
            v1_url, headers=headers, json=fallback_payload, timeout=active_profile.timeout_seconds
        )
        if fallback_resp.status_code == 200:
            return fallback_resp, fallback_payload, True
        raise RuntimeError(
            f"{adapter.display_name} model '{active_profile.model}' is offline, and automatic fallback "
            f"to '{fallback}' failed (HTTP {fallback_resp.status_code}: {fallback_resp.text}). "
            "Please choose an active model in Settings."
        )
    if fatal_err:
        raise RuntimeError(fatal_err)
    return resp, active_payload, False


async def complete_text_openai(
    *,
    client: httpx.AsyncClient,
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
    """Execute non-streaming text completion against an OpenAI-compatible ``/chat/completions`` endpoint."""
    eff_reasoning = reasoning_effort if reasoning_effort is not None else ("off" if disable_reasoning else None)
    eff_suppress = eff_reasoning == "off"
    adapter, v1_url, headers = _resolve_adapter_and_endpoint(target)
    oai_payload = _build_openai_text_payload(
        adapter,
        messages=messages,
        active_profile=active_profile,
        target=target,
        temperature=temperature,
        max_tokens=max_tokens,
        json_mode=json_mode,
        json_schema=json_schema,
        disable_reasoning=eff_suppress,
        reasoning_effort=eff_reasoning,
        apply_samplers=apply_samplers,
        long_form=long_form,
    )

    async with adapter.request_semaphore(headers):
        active_payload, pre_retry_payload = _apply_capability_cache(
            oai_payload,
            target=target,
            model=active_profile.model,
            disable_reasoning=eff_suppress,
            reasoning_effort=eff_reasoning,
            long_form=long_form,
        )
        resp = await client.post(
            v1_url, headers=headers, json=active_payload, timeout=active_profile.timeout_seconds
        )
        attempt = 0
        while resp.status_code in (400, 422) and attempt < 9:
            if _is_safety_http_error(resp.status_code, resp.text):
                raise ContentFilterBlockedError(
                    f"http_{resp.status_code}",
                    provider_type=target.provider_type,
                    model=active_profile.model,
                )
            retry_payload = _next_bad_request_payload(
                adapter,
                active_payload,
                resp.text.lower(),
                attempt,
                is_suppress_mode=eff_suppress,
                long_form=long_form,
            )
            if retry_payload is None:
                break
            active_payload = retry_payload
            attempt += 1
            resp = await client.post(
                v1_url, headers=headers, json=active_payload, timeout=active_profile.timeout_seconds
            )

        if _is_safety_http_error(resp.status_code, resp.text):
            raise ContentFilterBlockedError(
                f"http_{resp.status_code}",
                provider_type=target.provider_type,
                model=str(active_payload.get("model") or active_profile.model),
            )

        resp, active_payload, used_model_fallback = await _apply_sync_model_fallback(
            client=client,
            adapter=adapter,
            target=target,
            v1_url=v1_url,
            headers=headers,
            active_profile=active_profile,
            active_payload=active_payload,
            resp=resp,
        )

        if resp.status_code == 404 and "model" in resp.text.lower():
            raise RuntimeError(
                f"Model '{active_profile.model}' not found at {v1_url}: {resp.text}"
            )
        resp.raise_for_status()
        _record_capability_downgrade(
            target=target,
            model=active_profile.model,
            initial_payload=pre_retry_payload,
            final_payload=active_payload,
            disable_reasoning=eff_suppress,
            reasoning_effort=eff_reasoning,
            retries=attempt,
            used_fallback=used_model_fallback,
            long_form=long_form,
        )

    choice0, usage, final_text, cache_read_tok, cache_create_tok, reasoning_tok = (
        _parse_openai_completion_message(resp.json(), json_mode=json_mode, json_schema=json_schema)
    )
    _record_llm_telemetry(
        messages=messages,
        output_text=final_text,
        profile=active_profile,
        provider_type=target.provider_type,
        provider_id=target.provider_id,
        provider_name=target.provider_name,
        provider_color=target.provider_color,
        model_override=str(active_payload.get("model") or active_profile.model),
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
        finish_reason=choice0.get("finish_reason"),
        started_at=started_at,
        retries=attempt,
        cost_usd=_coerce_opt_cost_usd(usage.get("cost")),
        cache_read_tokens=cache_read_tok,
        cache_creation_tokens=cache_create_tok,
        reasoning_tokens=reasoning_tok,
    )
    if _is_safety_finish_reason(choice0.get("finish_reason")) and not str(final_text or "").strip():
        raise ContentFilterBlockedError(
            str(choice0.get("finish_reason") or "content_filter"),
            provider_type=target.provider_type,
            model=str(active_payload.get("model") or active_profile.model),
        )
    return final_text


async def complete_with_tools_openai(
    *,
    client: httpx.AsyncClient,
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
    """Execute non-streaming function-tool completion against an OpenAI-compatible endpoint."""
    eff_reasoning = reasoning_effort if reasoning_effort is not None else ("off" if disable_reasoning else None)
    eff_suppress = eff_reasoning == "off"
    adapter, v1_url, headers = _resolve_adapter_and_endpoint(target)
    oai_msgs = _format_messages_for_openai_tools(messages)
    tool_build_kwargs: dict[str, Any] = {
        "model": active_profile.model,
        "messages": oai_msgs,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
        "disable_reasoning": eff_suppress,
        "tools": tool_dicts,
        "tool_choice": "auto",
    }
    _attach_reasoning_kwargs(adapter, tool_build_kwargs, target=target, reasoning_effort=eff_reasoning)
    oai_payload = adapter.build_chat_payload(**tool_build_kwargs)

    async with adapter.request_semaphore(headers):
        active_payload, pre_retry_payload = _apply_capability_cache(
            oai_payload,
            target=target,
            model=active_profile.model,
            disable_reasoning=eff_suppress,
            reasoning_effort=eff_reasoning,
        )
        used_model_fallback = False
        resp = await client.post(
            v1_url, headers=headers, json=active_payload, timeout=active_profile.timeout_seconds
        )
        attempt = 0
        while resp.status_code in (400, 422) and attempt < 6:
            err_lower = resp.text.lower()
            if _is_tools_unsupported_error_text(err_lower):
                raise ToolsUnsupportedError(
                    f"{adapter.display_name} model '{active_profile.model}' does not support tools."
                )
            retry_payload = _next_bad_request_payload(
                adapter, active_payload, err_lower, attempt, is_suppress_mode=eff_suppress
            )
            if retry_payload is None:
                break
            active_payload = retry_payload
            attempt += 1
            resp = await client.post(
                v1_url, headers=headers, json=active_payload, timeout=active_profile.timeout_seconds
            )

        if resp.status_code in (400, 422) and _is_tools_unsupported_error_text(resp.text.lower()):
            raise ToolsUnsupportedError(
                f"{adapter.display_name} model '{active_profile.model}' does not support tools."
            )

        fallback, fatal_err = await adapter.resolve_model_fallback(
            client, target.root_url, headers, active_profile.model, resp.status_code, resp.text
        )
        if fallback:
            fallback_payload = dict(active_payload)
            fallback_payload["model"] = fallback
            fallback_resp = await client.post(
                v1_url, headers=headers, json=fallback_payload, timeout=active_profile.timeout_seconds
            )
            if fallback_resp.status_code == 200:
                used_model_fallback = True
                active_payload = fallback_payload
                resp = fallback_resp
            elif fallback_resp.status_code in (400, 422) and _is_tools_unsupported_error_text(
                fallback_resp.text.lower()
            ):
                raise ToolsUnsupportedError(
                    f"{adapter.display_name} fallback model '{fallback}' does not support tools."
                )
            else:
                raise RuntimeError(
                    f"{adapter.display_name} model '{active_profile.model}' failed during tool call "
                    f"(HTTP {fallback_resp.status_code})."
                )
        elif fatal_err:
            raise RuntimeError(fatal_err)

        if resp.status_code == 404 and "model" in resp.text.lower():
            raise RuntimeError(
                f"Model '{active_profile.model}' not found at {v1_url}: {resp.text}"
            )
        resp.raise_for_status()
        _record_capability_downgrade(
            target=target,
            model=active_profile.model,
            initial_payload=pre_retry_payload,
            final_payload=active_payload,
            disable_reasoning=eff_suppress,
            reasoning_effort=eff_reasoning,
            retries=attempt,
            used_fallback=used_model_fallback,
        )

    data = resp.json()
    choice0 = data["choices"][0]
    choice_msg = choice0["message"]
    usage = data.get("usage") or {}
    cache_read_tok, cache_create_tok = extract_cache_token_usage(usage)
    parsed_calls = _parse_tool_calls(choice_msg.get("tool_calls"))
    final_text = str(choice_msg.get("content") or "").strip()
    thinking_text = str(
        choice_msg.get("reasoning_content") or choice_msg.get("reasoning") or ""
    ).strip()
    reasoning_tok = extract_reasoning_token_usage(usage)
    if reasoning_tok is None and thinking_text:
        reasoning_tok = estimate_thinking_tokens(thinking_text)
    _record_llm_telemetry(
        messages=oai_msgs,
        output_text=final_text or json.dumps([c.model_dump() for c in parsed_calls]),
        profile=active_profile,
        provider_type=target.provider_type,
        provider_id=target.provider_id,
        provider_name=target.provider_name,
        provider_color=target.provider_color,
        model_override=str(active_payload.get("model") or active_profile.model),
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
        finish_reason=choice0.get("finish_reason"),
        started_at=started_at,
        retries=attempt,
        cost_usd=_coerce_opt_cost_usd(usage.get("cost")),
        cache_read_tokens=cache_read_tok,
        cache_creation_tokens=cache_create_tok,
        reasoning_tokens=reasoning_tok,
    )
    return LlmToolCompletionResult(
        content=final_text,
        thinking=thinking_text,
        tool_calls=parsed_calls,
        done_reason=choice0.get("finish_reason"),
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
    )


def _build_openai_stream_payload(
    *,
    adapter: Any,
    active_profile: ModelProfile,
    target: CallTarget,
    messages: list[dict[str, str]],
    disable_reasoning: bool,
    reasoning_effort: ExplicitReasoningEffort | None,
    cache_breakpoints: Sequence[int] | None,
    apply_samplers: bool = False,
    long_form: bool = False,
) -> dict[str, Any]:
    build_kwargs: dict[str, Any] = {
        "model": active_profile.model,
        "messages": messages,
        "temperature": active_profile.temperature,
        "max_tokens": active_profile.max_tokens,
        "stream": True,
        "disable_reasoning": disable_reasoning,
    }
    _attach_samplers_kwarg(
        adapter,
        build_kwargs,
        active_profile=active_profile,
        target=target,
        apply_samplers=apply_samplers,
        max_tokens=active_profile.max_tokens,
        long_form=long_form,
    )
    _attach_reasoning_kwargs(adapter, build_kwargs, target=target, reasoning_effort=reasoning_effort)
    if cache_breakpoints and target.prompt_cache_ttl in ("5m", "1h"):
        try:
            sig = inspect.signature(adapter.build_chat_payload)
            has_varkw = any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            )
            if has_varkw or "prompt_cache_ttl" in sig.parameters:
                build_kwargs["prompt_cache_ttl"] = target.prompt_cache_ttl
            if has_varkw or "cache_breakpoints" in sig.parameters:
                build_kwargs["cache_breakpoints"] = cache_breakpoints
        except (ValueError, TypeError):
            pass
    payload = dict(adapter.build_chat_payload(**build_kwargs))
    if target.provider_type != "aihorde":
        payload["stream_options"] = {"include_usage": True}
    return payload


async def _handle_openai_stream_error_status(
    *,
    resp: httpx.Response,
    client: httpx.AsyncClient,
    adapter: Any,
    target: CallTarget,
    headers: dict[str, str],
    active_payload: dict[str, Any],
    current_model: str,
    bad_request_attempt: int,
    is_suppress_mode: bool,
    long_form: bool = False,
) -> tuple[bool, dict[str, Any], str, int]:
    """Handle HTTP >= 400 stream responses; returns ``(should_retry, payload, model, bad_req_attempts)``."""
    if resp.status_code in (400, 422):
        err_text = (await resp.aread()).decode("utf-8", errors="ignore").lower()
        if _is_safety_http_error(resp.status_code, err_text):
            raise ContentFilterBlockedError(
                f"http_{resp.status_code}",
                provider_type=target.provider_type,
                model=current_model,
            )
        if "stream_options" in active_payload and "stream_options" in err_text:
            return (
                True,
                {k: v for k, v in active_payload.items() if k != "stream_options"},
                current_model,
                bad_request_attempt,
            )
        retry_payload = _next_bad_request_payload(
            adapter,
            active_payload,
            err_text,
            bad_request_attempt,
            is_suppress_mode=is_suppress_mode,
            long_form=long_form,
        )
        if retry_payload is not None:
            return True, retry_payload, current_model, bad_request_attempt + 1

    if resp.status_code in (403, 404):
        err_text = (await resp.aread()).decode("utf-8", errors="ignore")
        if _is_safety_http_error(resp.status_code, err_text):
            raise ContentFilterBlockedError(
                f"http_{resp.status_code}",
                provider_type=target.provider_type,
                model=current_model,
            )
        fallback, fatal_err = await adapter.resolve_model_fallback(
            client, target.root_url, headers, current_model, resp.status_code, err_text
        )
        if fallback and fallback != current_model:
            logger.warning(
                "%s streaming model '%s' offline; attempting fallback to '%s'",
                adapter.display_name,
                sanitize_log_value(current_model),
                sanitize_log_value(fallback),
            )
            active_payload["model"] = fallback
            return True, active_payload, fallback, bad_request_attempt
        if fatal_err:
            raise RuntimeError(fatal_err)

    if resp.status_code >= 400:
        err_text = (await resp.aread()).decode("utf-8", errors="ignore")
        if _is_safety_http_error(resp.status_code, err_text):
            raise ContentFilterBlockedError(
                f"http_{resp.status_code}",
                provider_type=target.provider_type,
                model=current_model,
            )
    resp.raise_for_status()
    return False, active_payload, current_model, bad_request_attempt


async def _consume_openai_sse_response(
    *,
    resp: httpx.Response,
    messages: list[dict[str, str]],
    active_profile: ModelProfile,
    target: CallTarget,
    current_model: str,
    started_at: float,
    bad_request_attempt: int,
) -> AsyncIterator[str]:
    parts: list[str] = []
    prompt_tok: int | None = None
    comp_tok: int | None = None
    finish_reason: Any = None
    cost_usd: float | None = None
    cache_read_tok: int | None = None
    cache_create_tok: int | None = None
    reasoning_tok: int | None = None
    first_token_at: float | None = None
    try:
        async for line in resp.aiter_lines():
            if not line or not line.startswith("data:"):
                continue
            data_str = line[len("data:") :].strip()
            if data_str == "[DONE]":
                break
            try:
                chunk = json.loads(data_str)
                chunk_usage = chunk.get("usage")
                if isinstance(chunk_usage, dict):
                    if chunk_usage.get("prompt_tokens") is not None:
                        prompt_tok = chunk_usage.get("prompt_tokens")
                    if chunk_usage.get("completion_tokens") is not None:
                        comp_tok = chunk_usage.get("completion_tokens")
                    if chunk_usage.get("cost") is not None:
                        parsed_cost = _coerce_opt_cost_usd(chunk_usage.get("cost"))
                        if parsed_cost is not None:
                            cost_usd = parsed_cost
                    c_read, c_create = extract_cache_token_usage(chunk_usage)
                    if c_read is not None:
                        cache_read_tok = c_read
                    if c_create is not None:
                        cache_create_tok = c_create
                    r_tok = extract_reasoning_token_usage(chunk_usage)
                    if r_tok is not None:
                        reasoning_tok = r_tok
                choices = chunk.get("choices", [])
                if choices:
                    if choices[0].get("finish_reason"):
                        finish_reason = choices[0].get("finish_reason")
                    content = choices[0].get("delta", {}).get("content")
                    if content:
                        if first_token_at is None:
                            first_token_at = time.monotonic()
                        parts.append(content)
                        yield content
            except json.JSONDecodeError:
                continue
    finally:
        _record_llm_telemetry(
            messages=messages,
            output_text="".join(parts),
            profile=active_profile,
            provider_type=target.provider_type,
            provider_id=target.provider_id,
            provider_name=target.provider_name,
            provider_color=target.provider_color,
            model_override=current_model,
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            finish_reason=finish_reason,
            started_at=started_at,
            retries=bad_request_attempt,
            ttft_ms=(
                max(0, int((first_token_at - started_at) * 1000))
                if first_token_at is not None
                else None
            ),
            cost_usd=cost_usd,
            cache_read_tokens=cache_read_tok,
            cache_creation_tokens=cache_create_tok,
            reasoning_tokens=reasoning_tok,
        )
    if _is_safety_finish_reason(finish_reason) and not "".join(parts).strip():
        raise ContentFilterBlockedError(
            str(finish_reason or "content_filter"),
            provider_type=target.provider_type,
            model=current_model,
        )
    if str(finish_reason or "").strip().lower() == "length" and not "".join(parts).strip():
        raise EmptyTruncatedOutputError(
            provider_type=target.provider_type,
            model=current_model,
            max_tokens=active_profile.max_tokens,
        )


async def stream_chat_openai(
    *,
    client: httpx.AsyncClient,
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
    """Stream SSE text deltas from an OpenAI-compatible ``/chat/completions`` endpoint."""
    eff_reasoning = reasoning_effort if reasoning_effort is not None else ("off" if disable_reasoning else None)
    eff_suppress = eff_reasoning == "off"
    adapter, v1_url, headers = _resolve_adapter_and_endpoint(target)
    is_oai_compat = resolve_llm_facade_attr(
        "is_openai_compat_provider", is_openai_compat_provider
    )
    base_payload = _build_openai_stream_payload(
        adapter=adapter,
        active_profile=active_profile,
        target=target,
        messages=messages,
        disable_reasoning=eff_suppress,
        reasoning_effort=eff_reasoning,
        cache_breakpoints=cache_breakpoints,
        apply_samplers=apply_samplers,
        long_form=long_form,
    )
    active_payload, pre_retry_payload = _apply_capability_cache(
        base_payload,
        target=target,
        model=active_profile.model,
        disable_reasoning=eff_suppress,
        reasoning_effort=eff_reasoning,
        long_form=long_form,
    )
    current_model = str(active_profile.model)
    bad_request_attempt = 0

    async with adapter.request_semaphore(headers):
        for attempt in range(10):
            try:
                stream_ok = False
                async with client.stream(
                    "POST",
                    v1_url,
                    headers=headers,
                    json=active_payload,
                    timeout=active_profile.timeout_seconds,
                ) as resp:
                    should_retry, active_payload, current_model, bad_request_attempt = (
                        await _handle_openai_stream_error_status(
                            resp=resp,
                            client=client,
                            adapter=adapter,
                            target=target,
                            headers=headers,
                            active_payload=active_payload,
                            current_model=current_model,
                            bad_request_attempt=bad_request_attempt,
                            is_suppress_mode=eff_suppress,
                            long_form=long_form,
                        )
                    )
                    if should_retry:
                        continue
                    stream_ok = True
                    _record_capability_downgrade(
                        target=target,
                        model=active_profile.model,
                        initial_payload=pre_retry_payload,
                        final_payload=active_payload,
                        disable_reasoning=eff_suppress,
                        reasoning_effort=eff_reasoning,
                        retries=bad_request_attempt,
                        used_fallback=(current_model != active_profile.model),
                        long_form=long_form,
                    )
                    async with aclosing(
                        _consume_openai_sse_response(
                            resp=resp,
                            messages=messages,
                            active_profile=active_profile,
                            target=target,
                            current_model=current_model,
                            started_at=started_at,
                            bad_request_attempt=bad_request_attempt,
                        )
                    ) as stream:
                        async for delta in stream:
                            yield delta
                if stream_ok:
                    break
            except (ContentFilterBlockedError, EmptyTruncatedOutputError):
                raise
            except httpx.HTTPStatusError as exc:
                if (
                    (400 <= exc.response.status_code < 500 and exc.response.status_code != 429)
                    or attempt == 9
                    or not is_oai_compat(target.provider_type)
                ):
                    raise
            except Exception:
                if attempt == 9 or not is_oai_compat(target.provider_type):
                    raise
