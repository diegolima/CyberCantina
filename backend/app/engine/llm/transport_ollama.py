"""Native Ollama (/api/chat) transport helpers with OpenAI-compatible fallthrough."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Any

import httpx

from app.config import ModelProfile
from app.engine.llm.discovery_and_target import (
    CallTarget,
    _build_ollama_options,
    format_ollama_keep_alive,
)
from app.engine.llm.errors_and_tools import (
    ContentFilterBlockedError,
    EmptyTruncatedOutputError,
    ToolsUnsupportedError,
    _format_messages_for_ollama_tools,
    _is_safety_finish_reason,
    _is_safety_http_error,
    _is_tools_unsupported_error_text,
    _parse_tool_calls,
)
from app.engine.llm.telemetry_and_cache import (
    _ns_to_ms,
    _record_llm_telemetry,
    estimate_thinking_tokens,
)
from app.providers.reasoning import ExplicitReasoningEffort, map_ollama_think_value
from app.providers.samplers import resolve_wire_samplers
from app.schemas.llm_tools import LlmToolCompletionResult


def _next_ollama_think_retry(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Step down Ollama ``think`` parameter on HTTP 400: string effort -> ``True`` -> omit."""
    if isinstance(payload.get("think"), str):
        return {**payload, "think": True}
    if "think" in payload:
        return {k: v for k, v in payload.items() if k != "think"}
    return None


def _record_ollama_text_success(
    *,
    messages: list[dict[str, Any]],
    output_text: str,
    active_profile: ModelProfile,
    target: CallTarget,
    data: dict[str, Any],
    started_at: float,
    retries: int,
) -> str:
    msg = data.get("message") or {}
    thinking_text = str(msg.get("thinking") or "")
    _record_llm_telemetry(
        messages=messages,
        output_text=output_text,
        profile=active_profile,
        provider_type=target.provider_type,
        provider_id=target.provider_id,
        provider_name=target.provider_name,
        provider_color=target.provider_color,
        prompt_tokens=data.get("prompt_eval_count"),
        completion_tokens=data.get("eval_count"),
        finish_reason=data.get("done_reason"),
        started_at=started_at,
        retries=retries,
        eval_duration_ms=_ns_to_ms(data.get("eval_duration")),
        reasoning_tokens=estimate_thinking_tokens(thinking_text),
    )
    return output_text


def _raise_if_ollama_model_missing(resp: httpx.Response, model: str) -> None:
    if resp.status_code == 404:
        err_body = resp.text
        if "model" in err_body.lower() and "not found" in err_body.lower():
            raise RuntimeError(
                f"Ollama model '{model}' is not installed. "
                f"Run `ollama pull {model}` or select an installed model in Settings."
            )


async def _parse_ollama_200_text(
    *,
    client: httpx.AsyncClient,
    ollama_chat_url: str,
    ollama_payload: dict[str, Any],
    messages: list[dict[str, str]],
    active_profile: ModelProfile,
    target: CallTarget,
    temperature: float,
    max_tokens: int,
    json_mode: bool,
    json_schema: dict[str, Any] | None,
    started_at: float,
    ollama_retries: int,
    data: dict[str, Any],
) -> str | None:
    msg = data.get("message") or {}
    content = (msg.get("content") or "").strip()
    is_structured = json_mode or json_schema is not None
    if _is_safety_finish_reason(data.get("done_reason")) and not content:
        raise ContentFilterBlockedError(
            str(data.get("done_reason") or "content_filter"),
            provider_type=target.provider_type,
            model=active_profile.model,
        )
    if content:
        return _record_ollama_text_success(
            messages=messages,
            output_text=content,
            active_profile=active_profile,
            target=target,
            data=data,
            started_at=started_at,
            retries=ollama_retries,
        )

    if json_schema is not None or data.get("done_reason") == "length":
        ollama_retries += 1
        fallback_payload = dict(ollama_payload)
        if json_schema is not None:
            fallback_payload["format"] = "json"
        fallback_payload["options"] = _build_ollama_options(
            active_profile, temperature=temperature, num_predict=max(max_tokens * 3, 4096)
        )
        retry_resp = await client.post(
            ollama_chat_url,
            headers=target.native_headers,
            json=fallback_payload,
            timeout=active_profile.timeout_seconds,
        )
        if retry_resp.status_code == 200:
            retry_data = retry_resp.json()
            retry_msg = retry_data.get("message") or {}
            retry_content = (retry_msg.get("content") or "").strip()
            if retry_content:
                return _record_ollama_text_success(
                    messages=messages,
                    output_text=retry_content,
                    active_profile=active_profile,
                    target=target,
                    data=retry_data,
                    started_at=started_at,
                    retries=ollama_retries,
                )
            thinking_fallback = (retry_msg.get("thinking") or "").strip()
            if is_structured and thinking_fallback and "{" in thinking_fallback:
                return _record_ollama_text_success(
                    messages=messages,
                    output_text=thinking_fallback,
                    active_profile=active_profile,
                    target=target,
                    data=retry_data,
                    started_at=started_at,
                    retries=ollama_retries,
                )

    thinking_text = (msg.get("thinking") or "").strip()
    if is_structured and thinking_text and "{" in thinking_text:
        return _record_ollama_text_success(
            messages=messages,
            output_text=thinking_text,
            active_profile=active_profile,
            target=target,
            data=data,
            started_at=started_at,
            retries=ollama_retries,
        )
    return None


async def try_complete_text_ollama(
    *,
    client: httpx.AsyncClient,
    messages: list[dict[str, str]],
    active_profile: ModelProfile,
    target: CallTarget,
    temperature: float,
    max_tokens: int,
    json_mode: bool,
    json_schema: dict[str, Any] | None,
    started_at: float,
    apply_samplers: bool = False,
    reasoning_effort: ExplicitReasoningEffort | None = "off",
) -> str | None:
    """Attempt native Ollama ``/api/chat`` completion, returning ``None`` to fall through to OpenAI-compat."""
    wire_samplers = (
        resolve_wire_samplers(
            getattr(active_profile, "samplers", None),
            target_format="ollama",
            provider_type=target.provider_type,
            model=active_profile.model,
            supported_parameters=target.supported_parameters,
        )
        if apply_samplers
        else {}
    )
    ollama_chat_url = f"{target.root_url}/api/chat"
    ollama_payload: dict[str, Any] = {
        "model": active_profile.model,
        "messages": messages,
        "stream": False,
        "keep_alive": format_ollama_keep_alive(getattr(active_profile, "keep_alive_minutes", 30)),
        "options": _build_ollama_options(
            active_profile,
            temperature=temperature,
            num_predict=max_tokens,
            samplers=wire_samplers or None,
        ),
    }
    think_val = map_ollama_think_value(reasoning_effort)
    if think_val is not None:
        ollama_payload["think"] = think_val
    if json_schema is not None:
        ollama_payload["format"] = json_schema
    elif json_mode:
        ollama_payload["format"] = "json"

    try:
        ollama_retries = 0
        active_payload = dict(ollama_payload)
        resp = await client.post(
            ollama_chat_url,
            headers=target.native_headers,
            json=active_payload,
            timeout=active_profile.timeout_seconds,
        )
        if _is_safety_http_error(resp.status_code, resp.text):
            raise ContentFilterBlockedError(
                f"http_{resp.status_code}",
                provider_type=target.provider_type,
                model=active_profile.model,
            )
        while resp.status_code == 400 and ollama_retries < 2:
            retry_payload = _next_ollama_think_retry(active_payload)
            if retry_payload is None:
                break
            ollama_retries += 1
            if "think" not in retry_payload:
                retry_payload["options"] = _build_ollama_options(
                    active_profile,
                    temperature=temperature,
                    num_predict=max(max_tokens * 3, 4096),
                    samplers=wire_samplers or None,
                )
            active_payload = retry_payload
            resp = await client.post(
                ollama_chat_url,
                headers=target.native_headers,
                json=active_payload,
                timeout=active_profile.timeout_seconds,
            )
            if _is_safety_http_error(resp.status_code, resp.text):
                raise ContentFilterBlockedError(
                    f"http_{resp.status_code}",
                    provider_type=target.provider_type,
                    model=active_profile.model,
                )

        if resp.status_code == 200:
            return await _parse_ollama_200_text(
                client=client,
                ollama_chat_url=ollama_chat_url,
                ollama_payload=active_payload,
                messages=messages,
                active_profile=active_profile,
                target=target,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=json_mode,
                json_schema=json_schema,
                started_at=started_at,
                ollama_retries=ollama_retries,
                data=resp.json(),
            )
        _raise_if_ollama_model_missing(resp, active_profile.model)
    except RuntimeError:
        raise
    except httpx.HTTPError:
        pass
    return None


async def try_complete_with_tools_ollama(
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
) -> LlmToolCompletionResult | None:
    """Attempt native Ollama ``/api/chat`` tool call, returning ``None`` to fall through."""
    eff_reasoning = reasoning_effort if reasoning_effort is not None else ("off" if disable_reasoning else None)
    think_val = map_ollama_think_value(eff_reasoning)
    ollama_msgs = _format_messages_for_ollama_tools(messages)
    ollama_chat_url = f"{target.root_url}/api/chat"
    ollama_payload: dict[str, Any] = {
        "model": active_profile.model,
        "messages": ollama_msgs,
        "stream": False,
        "keep_alive": format_ollama_keep_alive(getattr(active_profile, "keep_alive_minutes", 30)),
        "options": _build_ollama_options(active_profile, temperature=temperature, num_predict=max_tokens),
        "tools": tool_dicts,
    }
    if think_val is not None:
        ollama_payload["think"] = think_val

    try:
        ollama_retries = 0
        active_payload = dict(ollama_payload)
        resp = await client.post(
            ollama_chat_url,
            headers=target.native_headers,
            json=active_payload,
            timeout=active_profile.timeout_seconds,
        )
        while resp.status_code == 400:
            if _is_tools_unsupported_error_text(resp.text.lower()):
                raise ToolsUnsupportedError(
                    f"Ollama model '{active_profile.model}' does not support tools."
                )
            retry_payload = _next_ollama_think_retry(active_payload)
            if retry_payload is None or ollama_retries >= 2:
                break
            ollama_retries += 1
            active_payload = retry_payload
            resp = await client.post(
                ollama_chat_url,
                headers=target.native_headers,
                json=active_payload,
                timeout=active_profile.timeout_seconds,
            )

        if resp.status_code == 200:
            data = resp.json()
            msg = data.get("message") or {}
            content = (msg.get("content") or "").strip()
            thinking_text = (msg.get("thinking") or "").strip()
            parsed_calls = _parse_tool_calls(msg.get("tool_calls"))
            _record_llm_telemetry(
                messages=ollama_msgs,
                output_text=content or json.dumps([c.model_dump() for c in parsed_calls]),
                profile=active_profile,
                provider_type=target.provider_type,
                provider_id=target.provider_id,
                provider_name=target.provider_name,
                provider_color=target.provider_color,
                prompt_tokens=data.get("prompt_eval_count"),
                completion_tokens=data.get("eval_count"),
                finish_reason=data.get("done_reason"),
                started_at=started_at,
                retries=ollama_retries,
                eval_duration_ms=_ns_to_ms(data.get("eval_duration")),
                reasoning_tokens=estimate_thinking_tokens(thinking_text),
            )
            return LlmToolCompletionResult(
                content=content,
                thinking=thinking_text,
                tool_calls=parsed_calls,
                done_reason=data.get("done_reason"),
                prompt_tokens=data.get("prompt_eval_count"),
                completion_tokens=data.get("eval_count"),
            )
        _raise_if_ollama_model_missing(resp, active_profile.model)
    except (ToolsUnsupportedError, RuntimeError):
        raise
    except httpx.HTTPError:
        pass
    return None


async def _consume_ollama_ndjson_stream(
    *,
    resp: httpx.Response,
    messages: list[dict[str, str]],
    active_profile: ModelProfile,
    target: CallTarget,
    started_at: float,
    retries: int,
) -> AsyncIterator[str]:
    parts: list[str] = []
    thinking_chars = 0
    prompt_tok: int | None = None
    comp_tok: int | None = None
    done_reason: Any = None
    eval_duration_ns: Any = None
    first_token_at: float | None = None
    try:
        async for line in resp.aiter_lines():
            if not line.strip():
                continue
            try:
                chunk = json.loads(line)
                msg = chunk.get("message") or {}
                thinking_delta = msg.get("thinking")
                if isinstance(thinking_delta, str) and thinking_delta:
                    thinking_chars += len(thinking_delta)
                delta = msg.get("content")
                if delta:
                    if first_token_at is None:
                        first_token_at = time.monotonic()
                    parts.append(delta)
                    yield delta
                if chunk.get("done"):
                    prompt_tok = chunk.get("prompt_eval_count")
                    comp_tok = chunk.get("eval_count")
                    done_reason = chunk.get("done_reason")
                    eval_duration_ns = chunk.get("eval_duration")
                    break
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
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            finish_reason=done_reason,
            started_at=started_at,
            retries=retries,
            ttft_ms=(
                max(0, int((first_token_at - started_at) * 1000))
                if first_token_at is not None
                else None
            ),
            eval_duration_ms=_ns_to_ms(eval_duration_ns),
            reasoning_tokens=(max(1, thinking_chars // 4) if thinking_chars > 0 else None),
        )
    if _is_safety_finish_reason(done_reason) and not "".join(parts).strip():
        raise ContentFilterBlockedError(
            str(done_reason or "content_filter"),
            provider_type=target.provider_type,
            model=active_profile.model,
        )
    if str(done_reason or "").strip().lower() == "length" and not "".join(parts).strip():
        raise EmptyTruncatedOutputError(
            provider_type=target.provider_type,
            model=active_profile.model,
            max_tokens=active_profile.max_tokens,
        )


async def try_stream_chat_ollama(
    *,
    client: httpx.AsyncClient,
    messages: list[dict[str, str]],
    active_profile: ModelProfile,
    target: CallTarget,
    started_at: float,
    stream_state: dict[str, bool],
    apply_samplers: bool = False,
    reasoning_effort: ExplicitReasoningEffort | None = "off",
) -> AsyncIterator[str]:
    """Stream from native Ollama ``/api/chat``; leaves ``entered_http_200=False`` on fallthrough."""
    wire_samplers = (
        resolve_wire_samplers(
            getattr(active_profile, "samplers", None),
            target_format="ollama",
            provider_type=target.provider_type,
            model=active_profile.model,
            supported_parameters=target.supported_parameters,
        )
        if apply_samplers
        else {}
    )
    ollama_chat_url = f"{target.root_url}/api/chat"
    ollama_payload: dict[str, Any] = {
        "model": active_profile.model,
        "messages": messages,
        "stream": True,
        "keep_alive": format_ollama_keep_alive(getattr(active_profile, "keep_alive_minutes", 30)),
        "options": _build_ollama_options(
            active_profile,
            temperature=active_profile.temperature,
            num_predict=active_profile.max_tokens,
            samplers=wire_samplers or None,
        ),
    }
    think_val = map_ollama_think_value(reasoning_effort)
    if think_val is not None:
        ollama_payload["think"] = think_val
    try:
        active_payload = dict(ollama_payload)
        for retries in range(3):
            next_retry_payload: dict[str, Any] | None = None
            async with client.stream(
                "POST",
                ollama_chat_url,
                headers=target.native_headers,
                json=active_payload,
                timeout=active_profile.timeout_seconds,
            ) as resp:
                if resp.status_code == 200:
                    stream_state["entered_http_200"] = True
                    async with aclosing(
                        _consume_ollama_ndjson_stream(
                            resp=resp,
                            messages=messages,
                            active_profile=active_profile,
                            target=target,
                            started_at=started_at,
                            retries=retries,
                        )
                    ) as stream:
                        async for delta in stream:
                            yield delta
                    return
                if resp.status_code in (400, 403, 404):
                    err_text = (await resp.aread()).decode("utf-8", errors="ignore")
                    if _is_safety_http_error(resp.status_code, err_text):
                        raise ContentFilterBlockedError(
                            f"http_{resp.status_code}",
                            provider_type=target.provider_type,
                            model=active_profile.model,
                        )
                    if resp.status_code == 400:
                        next_retry_payload = _next_ollama_think_retry(active_payload)
                    elif resp.status_code == 404:
                        if "model" in err_text.lower() and "not found" in err_text.lower():
                            raise RuntimeError(
                                f"Ollama model '{active_profile.model}' is not installed. "
                                f"Run `ollama pull {active_profile.model}` or select an installed model in Settings."
                            )
            if next_retry_payload is None:
                break
            active_payload = next_retry_payload
    except RuntimeError:
        raise
    except httpx.HTTPError:
        if stream_state.get("entered_http_200"):
            raise
