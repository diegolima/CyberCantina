"""Leaf reasoning-effort types, Smart-fast Auto resolution, and provider mapping helpers."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final, Literal

ReasoningEffort = Literal["auto", "off", "minimal", "low", "medium", "high"]
ExplicitReasoningEffort = Literal["off", "minimal", "low", "medium", "high"]

REASONING_EFFORT_VALUES: Final[tuple[ReasoningEffort, ...]] = (
    "auto",
    "off",
    "minimal",
    "low",
    "medium",
    "high",
)

EXPLICIT_REASONING_ORDER: Final[tuple[str, ...]] = (
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
)


def normalize_reasoning_effort(raw: Any) -> ReasoningEffort:
    """Coerce an arbitrary value to a valid ReasoningEffort, defaulting to ``'auto'``."""
    if isinstance(raw, str):
        cleaned = raw.strip().lower()
        if cleaned in REASONING_EFFORT_VALUES:
            return cleaned  # type: ignore[return-value]
    return "auto"


def normalize_optional_reasoning_effort(raw: Any) -> ReasoningEffort | None:
    """Coerce an optional persisted value to ``ReasoningEffort | None``."""
    if raw is None:
        return None
    if isinstance(raw, str):
        cleaned = raw.strip().lower()
        if cleaned in REASONING_EFFORT_VALUES:
            return cleaned  # type: ignore[return-value]
    return None


def resolve_effective_reasoning_effort(
    profile_effort: ReasoningEffort,
    *,
    default_suppress: bool,
    is_ollama: bool,
) -> ExplicitReasoningEffort | None:
    """Resolve effective reasoning policy for one call site.

    Explicit values apply uniformly across all calls on that profile. Under ``'auto'``,
    Ollama stays fast (``'off'`` -> ``think: false``), while cloud/OpenAI-compat follows
    ``default_suppress`` (``'off'`` when suppressed, ``None`` to leave provider default).
    """
    if profile_effort != "auto":
        return profile_effort
    if is_ollama:
        return "off"
    return "off" if default_suppress else None


def clamp_effort_to_supported(
    effort: Literal["minimal", "low", "medium", "high"],
    supported_efforts: Sequence[str] | None,
) -> str:
    """Clamp an explicit effort to the nearest supported tier; ties favor the lower tier."""
    supported = {
        str(item).strip().lower()
        for item in (supported_efforts or ())
        if str(item).strip().lower() in EXPLICIT_REASONING_ORDER
    }
    if not supported or effort in supported:
        return effort
    target_idx = EXPLICIT_REASONING_ORDER.index(effort)
    best_tier = effort
    best_dist = len(EXPLICIT_REASONING_ORDER) + 1
    best_idx = target_idx
    for idx, candidate in enumerate(EXPLICIT_REASONING_ORDER):
        if candidate not in supported:
            continue
        dist = abs(idx - target_idx)
        if dist < best_dist or (dist == best_dist and idx < best_idx):
            best_dist = dist
            best_idx = idx
            best_tier = candidate
    return best_tier


def map_ollama_think_value(
    effective_effort: ExplicitReasoningEffort | None,
) -> bool | str | None:
    """Map effective reasoning policy to Ollama ``/api/chat`` ``think`` payload value."""
    if effective_effort is None:
        return None
    if effective_effort == "off":
        return False
    if effective_effort == "minimal":
        return "low"
    return effective_effort
