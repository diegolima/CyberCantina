"""Process-local TTL/LRU capability cache and non-sampler HTTP 400/422 classification.

Remembers accepted ``SAMPLER_FALLBACK_TIERS`` stripping and OpenRouter/NanoGPT ``reasoning``
step-downs per ``(provider_scope, root_url, model)`` so subsequent calls avoid repeat 400 retries.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
import time
from typing import Any, Final, Literal, cast

from app.providers.reasoning import ExplicitReasoningEffort
from app.providers.samplers import (
    SAMPLER_FALLBACK_TIERS,
    UNWINDOWED_UNSAFE_PENALTY_KEYS,
    is_long_form_sampler_call,
    strip_unwindowed_penalties_from_payload,
)

ReasoningDowngradeMode = Literal["minimal", "low", "exclude", "omit"]

_REASONING_RANK: Final[dict[str, int]] = {
    "none": 0,
    "minimal": 1,
    "low": 2,
    "exclude": 3,
    "omit": 4,
}

_NON_SAMPLER_BAD_REQUEST_MARKERS: Final[tuple[str, ...]] = (
    # Context / token limits
    "context_length_exceeded",
    "context length exceeded",
    "maximum context length",
    "context window",
    "too many tokens",
    "token limit",
    # Quota / billing
    "insufficient_quota",
    "exceeded your current quota",
    "billing",
    "credit balance",
    "payment required",
    # Auth / key
    "invalid_api_key",
    "invalid api key",
    "incorrect api key",
    # Missing model (never bare "does not exist" to avoid aborting sampler-parameter 400s)
    "model_not_found",
    "model not found",
    "no such model",
)


def is_non_sampler_bad_request_error(error_text_lower: str) -> bool:
    """Return True when HTTP 400/422 text indicates a fatal non-sampler error."""
    if not error_text_lower:
        return False
    if any(marker in error_text_lower for marker in _NON_SAMPLER_BAD_REQUEST_MARKERS):
        return True
    return "model" in error_text_lower and "does not exist" in error_text_lower


def _classify_reasoning_mode(payload: dict[str, Any]) -> str:
    if "reasoning" not in payload:
        return "omit"
    reasoning_cfg = payload.get("reasoning")
    if isinstance(reasoning_cfg, dict):
        effort = str(reasoning_cfg.get("effort") or "").strip().lower()
        if effort in ("none", "minimal", "low"):
            return effort
        if reasoning_cfg.get("exclude"):
            return "exclude"
    return "none"


def _apply_reasoning_mode(payload: dict[str, Any], mode: ReasoningDowngradeMode) -> None:
    if mode == "minimal":
        payload["reasoning"] = {"effort": "minimal", "exclude": True}
    elif mode == "low":
        payload["reasoning"] = {"effort": "low", "exclude": True}
    elif mode == "exclude":
        payload["reasoning"] = {"exclude": True}
    elif mode == "omit":
        payload.pop("reasoning", None)


@dataclass(slots=True)
class ModelCapabilityHint:
    """Cached transport downgrades learned from a prior successful HTTP 200 retry."""

    stripped_sampler_tiers: int = 0
    reasoning_mode: ReasoningDowngradeMode | None = None
    reasoning_param_unsupported: bool = False
    expires_at: float = 0.0


class TransportCapabilityCache:
    """Bounded monotonic TTL/LRU cache of runtime transport capability downgrades."""

    def __init__(
        self,
        *,
        max_entries: int = 256,
        ttl_seconds: float = 1800.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_entries = max(1, int(max_entries))
        self._ttl_seconds = max(0.0, float(ttl_seconds))
        self._clock = clock
        self._entries: OrderedDict[tuple[str, str, str], ModelCapabilityHint] = OrderedDict()

    @staticmethod
    def make_key(provider_scope: str, root_url: str, model: str) -> tuple[str, str, str]:
        """Build a normalized cache key ``(provider_scope, root_url, model)``."""
        return (
            provider_scope.strip().lower(),
            root_url.strip().rstrip("/").lower(),
            model.strip().lower(),
        )

    def get(
        self, provider_scope: str, root_url: str, model: str
    ) -> ModelCapabilityHint | None:
        """Fetch a non-expired capability hint and refresh its LRU position."""
        key = self.make_key(provider_scope, root_url, model)
        entry = self._entries.get(key)
        if entry is None:
            return None
        if self._clock() >= entry.expires_at:
            self._entries.pop(key, None)
            return None
        self._entries.move_to_end(key)
        return entry

    def apply_to_payload(
        self,
        payload: dict[str, Any],
        *,
        provider_scope: str,
        root_url: str,
        model: str,
        disable_reasoning: bool,
        reasoning_effort: ExplicitReasoningEffort | None = None,
        long_form: bool = False,
    ) -> dict[str, Any]:
        """Apply cached sampler-tier stripping and monotonic reasoning step-downs."""
        hint = self.get(provider_scope, root_url, model)
        if hint is None:
            return dict(payload)

        out = dict(payload)
        if hint.stripped_sampler_tiers > 0:
            for tier_keys in SAMPLER_FALLBACK_TIERS[: hint.stripped_sampler_tiers]:
                for key in tier_keys:
                    out.pop(key, None)
            out = strip_unwindowed_penalties_from_payload(out, long_form=long_form)

        effective_effort: ExplicitReasoningEffort | None = (
            reasoning_effort if reasoning_effort is not None else ("off" if disable_reasoning else None)
        )
        if hint.reasoning_param_unsupported:
            out.pop("reasoning", None)
            out.pop("reasoning_effort", None)
        elif effective_effort == "off":
            if "reasoning" in out and hint.reasoning_mode is not None:
                current_rank = _REASONING_RANK.get(_classify_reasoning_mode(out), 0)
                cached_rank = _REASONING_RANK.get(hint.reasoning_mode, 0)
                if cached_rank > current_rank:
                    _apply_reasoning_mode(out, hint.reasoning_mode)
            elif hint.reasoning_mode == "omit":
                out.pop("reasoning_effort", None)

        return out

    def record_downgrade(
        self,
        *,
        provider_scope: str,
        root_url: str,
        model: str,
        initial_payload: dict[str, Any],
        final_payload: dict[str, Any],
        disable_reasoning: bool,
        reasoning_effort: ExplicitReasoningEffort | None = None,
        long_form: bool = False,
    ) -> None:
        """Record sampler/reasoning downgrades after HTTP 200 retry success."""
        raw_max = initial_payload.get("max_tokens")
        init_max = raw_max if isinstance(raw_max, int) and not isinstance(raw_max, bool) else None
        cascade_dropped_unwindowed = is_long_form_sampler_call(
            max_tokens=init_max, long_form=long_form
        ) and ("repeat_last_n" in initial_payload and "repeat_last_n" not in final_payload)
        stripped_tiers = 0
        for idx, tier_keys in enumerate(SAMPLER_FALLBACK_TIERS):
            effective_keys = (
                [k for k in tier_keys if k not in UNWINDOWED_UNSAFE_PENALTY_KEYS]
                if cascade_dropped_unwindowed and idx > 0
                else tier_keys
            )
            if any(k in initial_payload and k not in final_payload for k in effective_keys):
                stripped_tiers = idx + 1

        effective_effort: ExplicitReasoningEffort | None = (
            reasoning_effort if reasoning_effort is not None else ("off" if disable_reasoning else None)
        )
        omitted_reasoning_param = (
            ("reasoning" in initial_payload and "reasoning" not in final_payload)
            or ("reasoning_effort" in initial_payload and "reasoning_effort" not in final_payload)
        )
        new_param_unsupported = omitted_reasoning_param and effective_effort != "off"
        new_reasoning_mode: ReasoningDowngradeMode | None = None
        if effective_effort == "off":
            if "reasoning" in initial_payload:
                init_mode = _classify_reasoning_mode(initial_payload)
                final_mode = _classify_reasoning_mode(final_payload)
                if (
                    _REASONING_RANK.get(final_mode, 0) > _REASONING_RANK.get(init_mode, 0)
                    and final_mode in ("minimal", "low", "exclude", "omit")
                ):
                    new_reasoning_mode = cast(ReasoningDowngradeMode, final_mode)
            elif "reasoning_effort" in initial_payload and "reasoning_effort" not in final_payload:
                new_reasoning_mode = "omit"

        if stripped_tiers == 0 and new_reasoning_mode is None and not new_param_unsupported:
            return

        key = self.make_key(provider_scope, root_url, model)
        existing = self.get(provider_scope, root_url, model)
        merged_tiers = max(
            existing.stripped_sampler_tiers if existing is not None else 0,
            stripped_tiers,
        )
        existing_reasoning = existing.reasoning_mode if existing is not None else None
        merged_reasoning = existing_reasoning
        if new_reasoning_mode is not None:
            if merged_reasoning is None or (
                _REASONING_RANK[new_reasoning_mode] > _REASONING_RANK[merged_reasoning]
            ):
                merged_reasoning = new_reasoning_mode
        merged_unsupported = bool(
            (existing.reasoning_param_unsupported if existing is not None else False)
            or new_param_unsupported
        )

        self._entries[key] = ModelCapabilityHint(
            stripped_sampler_tiers=merged_tiers,
            reasoning_mode=merged_reasoning,
            reasoning_param_unsupported=merged_unsupported,
            expires_at=self._clock() + self._ttl_seconds,
        )
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def invalidate_provider(self, provider_id_or_scope: str) -> None:
        """Remove all cached entries matching ``provider_id_or_scope``."""
        scope = provider_id_or_scope.strip().lower()
        if not scope:
            return
        for key in [k for k in self._entries if k[0] == scope]:
            self._entries.pop(key, None)

    def clear(self) -> None:
        """Remove all entries from the cache."""
        self._entries.clear()


transport_capability_cache = TransportCapabilityCache()
