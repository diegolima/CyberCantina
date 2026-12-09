"""Error types, safety/tool predicates, tool formatting, and JSON helpers for LLM calls."""

from __future__ import annotations

import json
import math
import uuid
from typing import Any

from app.providers.local_relay import RelayRemoteError
from app.schemas.llm_tools import LlmToolCall


def _estimate_text_tokens_local(text: str) -> int:
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 3.3))


def _estimate_messages_tokens_local(messages: list[dict[str, Any]]) -> int:
    total = 0
    for m in messages:
        total += _estimate_text_tokens_local(str(m.get("content") or ""))
        if m.get("tool_calls"):
            total += _estimate_text_tokens_local(json.dumps(m["tool_calls"]))
        total += 12
    return total


class ToolsUnsupportedError(RuntimeError):
    """Raised when the selected provider, model, or chat template does not support native tools."""


class ContentFilterBlockedError(RuntimeError):
    """Raised when a provider explicitly blocks a prompt or completion via safety/content filtering."""

    def __init__(
        self,
        reason: str = "content_filter",
        *,
        provider_type: str = "",
        model: str = "",
    ) -> None:
        self.reason = reason
        self.provider_type = provider_type
        self.model = model
        super().__init__(
            f"Provider blocked generation via safety filter ({reason})."
        )


class EmptyTruncatedOutputError(RuntimeError):
    """Raised when a streaming call hits finish_reason='length' with zero visible output."""

    def __init__(
        self,
        *,
        provider_type: str = "",
        model: str = "",
        max_tokens: int = 0,
    ) -> None:
        self.provider_type = provider_type
        self.model = model
        self.max_tokens = max_tokens
        super().__init__(
            f"Model '{model}' exhausted max_tokens ({max_tokens}) with no visible output."
        )

    @property
    def user_message(self) -> str:
        return (
            "The model reached its max_tokens limit before producing any visible text "
            "(likely consumed by internal reasoning). Increase Max Tokens in Settings "
            "or switch to a model that allows lower/disabled reasoning."
        )


_SAFETY_FINISH_REASONS: frozenset[str] = frozenset(
    {
        "content_filter",
        "safety",
        "prohibited_content",
        "recitation",
        "blocklist",
    }
)

_SAFETY_HTTP_MARKERS: tuple[str, ...] = (
    "content_filter",
    "content_policy_violation",
    "content policy",
    "safety_settings",
    "safety filter",
    "prohibited_content",
    "moderation",
    "blocked_by_safety",
    "violates our usage",
    "flagged as",
)


def _is_safety_finish_reason(reason: Any) -> bool:
    norm = str(reason or "").strip().lower()
    if not norm:
        return False
    return norm in _SAFETY_FINISH_REASONS or "content_filter" in norm or "safety" in norm


def _is_safety_http_error(status_code: int, err_text: str) -> bool:
    if status_code not in (400, 403, 422, 451):
        return False
    lower = (err_text or "").lower()
    return any(marker in lower for marker in _SAFETY_HTTP_MARKERS)


def _is_safety_relay_error(exc: RelayRemoteError) -> bool:
    code = str(getattr(exc, "code", "") or "").lower()
    msg = str(exc or "").lower()
    return (
        "content_filter" in code
        or "safety" in code
        or any(marker in msg for marker in _SAFETY_HTTP_MARKERS)
    )


_TOOL_UNSUPPORTED_MARKERS = (
    "does not support tools",
    "support tool",
    "tools is not supported",
    "tools are not supported",
    "tool calling is not supported",
    "tool use is not supported",
    "function calling is not supported",
    "does not support function",
    "unknown field \"tools\"",
    "unrecognized request argument supplied: tools",
    "tool_choice",
)


def _is_tools_unsupported_error_text(err_lower: str) -> bool:
    return any(marker in (err_lower or "") for marker in _TOOL_UNSUPPORTED_MARKERS)


def _strip_think_blocks(text: str) -> str:
    """Remove closed ``<think>...</think>`` and ``<thought>...</thought>`` blocks linearly."""
    lower = text.lower()
    out: list[str] = []
    pos = 0
    while pos < len(text):
        idx_think = lower.find("<think>", pos)
        idx_thought = lower.find("<thought>", pos)
        candidates = [
            (idx, tag)
            for idx, tag in ((idx_think, "<think>"), (idx_thought, "<thought>"))
            if idx != -1
        ]
        if not candidates:
            out.append(text[pos:])
            break
        open_idx, open_tag = min(candidates, key=lambda item: item[0])
        search_from = open_idx + len(open_tag)
        close_think = lower.find("</think>", search_from)
        close_thought = lower.find("</thought>", search_from)
        close_candidates = [
            (idx, tag)
            for idx, tag in ((close_think, "</think>"), (close_thought, "</thought>"))
            if idx != -1
        ]
        if not close_candidates:
            out.append(text[pos:])
            break
        close_idx, close_tag = min(close_candidates, key=lambda item: item[0])
        out.append(text[pos:open_idx])
        pos = close_idx + len(close_tag)
    return "".join(out)


def _extract_fenced_json_block(cleaned: str) -> str | None:
    """Extract the first fenced ````` ```json { ... } ``` ````` block without regex backtracking."""
    pos = 0
    while True:
        fence_start = cleaned.find("```", pos)
        if fence_start == -1:
            return None
        cursor = fence_start + 3
        if cleaned[cursor : cursor + 4].lower() == "json":
            cursor += 4
        while cursor < len(cleaned) and cleaned[cursor].isspace():
            cursor += 1
        if cursor >= len(cleaned) or cleaned[cursor] != "{":
            pos = fence_start + 3
            continue
        fence_end = cleaned.find("```", cursor + 1)
        if fence_end == -1:
            return None
        candidate = cleaned[cursor:fence_end].strip()
        if candidate.endswith("}"):
            return candidate
        pos = fence_end + 3


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Robustly extract a JSON object from LLM output, stripping <think>/<thought> blocks and markdown fences."""
    cleaned = _strip_think_blocks(raw_text or "").strip()
    fenced = _extract_fenced_json_block(cleaned)
    if fenced is not None:
        cleaned = fenced
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    if not cleaned:
        raise ValueError(
            "LLM returned an empty response instead of JSON (thinking tokens may have exhausted max_tokens)."
        )
    return json.loads(cleaned)


def _inline_json_schema_defs(schema: dict[str, Any]) -> dict[str, Any]:
    """Recursively inline Pydantic ``$defs``/``$ref`` blocks for fast llama.cpp/Ollama GBNF compilation."""
    defs = schema.get("$defs")
    if not isinstance(defs, dict) or not defs:
        out = dict(schema)
        out.pop("$defs", None)
        return out

    def _resolve(node: Any, seen: frozenset[str]) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                def_name = ref[len("#/$defs/") :]
                if def_name in defs and def_name not in seen:
                    resolved = _resolve(dict(defs[def_name]), seen | {def_name})
                    for k, v in node.items():
                        if k != "$ref" and k not in resolved:
                            resolved[k] = _resolve(v, seen)
                    return resolved
            return {
                k: _resolve(v, seen)
                for k, v in node.items()
                if k != "$defs"
            }
        if isinstance(node, list):
            return [_resolve(item, seen) for item in node]
        return node

    return _resolve(schema, frozenset())


def prepare_structured_json_schema(
    schema_cls: type[Any],
    *,
    required_properties: list[str] | None = None,
    json_schema: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build an inlined JSON schema with explicit required properties for structured calls."""
    effective_schema = _inline_json_schema_defs(
        dict(json_schema) if json_schema is not None else schema_cls.model_json_schema()
    )
    if required_properties is not None:
        effective_schema["required"] = required_properties
    return effective_schema


def build_structured_retry_message(effective_schema: dict[str, Any]) -> dict[str, str]:
    """Build a fallback JSON-mode schema instruction message for structured retries."""
    return {
        "role": "system",
        "content": (
            "Output ONLY a valid JSON object conforming strictly to this JSON Schema "
            f"(do not wrap in markdown or include extra keys):\n{json.dumps(effective_schema)}"
        ),
    }


def _coerce_tool_arguments(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return dict(raw_args)
    if isinstance(raw_args, str):
        cleaned = raw_args.strip()
        if not cleaned:
            return {}
        try:
            parsed = json.loads(cleaned)
            return dict(parsed) if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            try:
                parsed = extract_json_object(cleaned)
                return dict(parsed) if isinstance(parsed, dict) else {}
            except Exception:
                return {}
    return {}


def _parse_tool_calls(raw_calls: Any) -> list[LlmToolCall]:
    if not isinstance(raw_calls, list):
        return []
    parsed: list[LlmToolCall] = []
    for item in raw_calls:
        if not isinstance(item, dict):
            continue
        fn = item.get("function") if isinstance(item.get("function"), dict) else item
        name = str(fn.get("name") or "").strip()
        if not name:
            continue
        call_id = str(item.get("id") or "").strip() or f"call_{uuid.uuid4().hex[:10]}"
        args = _coerce_tool_arguments(fn.get("arguments"))
        parsed.append(LlmToolCall(id=call_id, name=name, arguments=args))
    return parsed


def _format_messages_for_ollama_tools(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    formatted: list[dict[str, Any]] = []
    for m in messages:
        role = str(m.get("role") or "user")
        if role == "assistant" and isinstance(m.get("tool_calls"), list):
            ollama_calls: list[dict[str, Any]] = []
            for tc in m["tool_calls"]:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") if isinstance(tc.get("function"), dict) else tc
                name = str(fn.get("name") or "").strip()
                if not name:
                    continue
                ollama_calls.append(
                    {
                        "type": "function",
                        "function": {
                            "name": name,
                            "arguments": _coerce_tool_arguments(fn.get("arguments")),
                        },
                    }
                )
            entry: dict[str, Any] = {
                "role": "assistant",
                "content": str(m.get("content") or ""),
            }
            if ollama_calls:
                entry["tool_calls"] = ollama_calls
            formatted.append(entry)
        elif role == "tool":
            tool_msg: dict[str, Any] = {
                "role": "tool",
                "content": str(m.get("content") or ""),
            }
            tool_name = m.get("tool_name") or m.get("name")
            if tool_name:
                tool_msg["tool_name"] = str(tool_name)
            formatted.append(tool_msg)
        else:
            formatted.append(
                {
                    "role": role,
                    "content": str(m.get("content") or ""),
                }
            )
    return formatted


def _format_messages_for_openai_tools(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    formatted: list[dict[str, Any]] = []
    for m in messages:
        role = str(m.get("role") or "user")
        if role == "assistant" and isinstance(m.get("tool_calls"), list):
            oai_calls: list[dict[str, Any]] = []
            for tc in m["tool_calls"]:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") if isinstance(tc.get("function"), dict) else tc
                name = str(fn.get("name") or "").strip()
                if not name:
                    continue
                raw_args = fn.get("arguments")
                arg_str = (
                    raw_args
                    if isinstance(raw_args, str)
                    else json.dumps(_coerce_tool_arguments(raw_args))
                )
                oai_calls.append(
                    {
                        "id": str(tc.get("id") or f"call_{uuid.uuid4().hex[:10]}"),
                        "type": "function",
                        "function": {"name": name, "arguments": arg_str},
                    }
                )
            entry: dict[str, Any] = {
                "role": "assistant",
                "content": m.get("content") if m.get("content") is not None else "",
            }
            if oai_calls:
                entry["tool_calls"] = oai_calls
            formatted.append(entry)
        elif role == "tool":
            tool_msg: dict[str, Any] = {
                "role": "tool",
                "tool_call_id": str(m.get("tool_call_id") or ""),
                "content": str(m.get("content") or ""),
            }
            tool_name = m.get("name") or m.get("tool_name")
            if tool_name:
                tool_msg["name"] = str(tool_name)
            formatted.append(tool_msg)
        else:
            formatted.append(
                {
                    "role": role,
                    "content": str(m.get("content") or ""),
                }
            )
    return formatted
