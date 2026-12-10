"""Leaf module defining Actor prose sampler schemas, canonical presets, and wire capability filtering.

Zero ``app.*`` imports so ``app.config``, ``app.schemas``, ``app.providers``, and ``app.engine.llm``
can all share this module without introducing ``tach.toml`` dependency cycles.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final, Literal

from pydantic import BaseModel, Field, field_validator

SamplerPresetId = Literal["default", "balanced", "anti_cliche", "grounded", "custom"]
SamplerWireFormat = Literal["ollama", "openai", "canonical"]

_SAMPLER_NUMERIC_FIELDS: Final[tuple[str, ...]] = (
    "top_p",
    "min_p",
    "top_k",
    "frequency_penalty",
    "presence_penalty",
    "repeat_penalty",
    "repeat_last_n",
    "dry_multiplier",
    "dry_base",
    "dry_allowed_length",
    "xtc_probability",
    "xtc_threshold",
)

SAMPLER_PRESETS: Final[dict[SamplerPresetId, dict[str, int | float]]] = {
    "default": {},
    "balanced": {
        "min_p": 0.05,
        "frequency_penalty": 0.10,
        "presence_penalty": 0.10,
        "repeat_penalty": 1.03,
        "repeat_last_n": 128,
        "dry_multiplier": 0.5,
        "dry_base": 1.75,
        "dry_allowed_length": 2,
    },
    "anti_cliche": {
        "min_p": 0.06,
        "frequency_penalty": 0.20,
        "presence_penalty": 0.25,
        "repeat_penalty": 1.06,
        "repeat_last_n": 256,
        "dry_multiplier": 0.8,
        "dry_base": 1.75,
        "dry_allowed_length": 2,
        "xtc_probability": 0.10,
        "xtc_threshold": 0.15,
    },
    "grounded": {
        "top_p": 0.85,
        "min_p": 0.08,
        "frequency_penalty": 0.08,
        "presence_penalty": 0.05,
        "repeat_penalty": 1.03,
        "repeat_last_n": 64,
    },
    "custom": {},
}

OLLAMA_SAMPLER_KEYS: Final[frozenset[str]] = frozenset(
    {
        "top_p",
        "min_p",
        "top_k",
        "frequency_penalty",
        "presence_penalty",
        "repeat_penalty",
        "repeat_last_n",
    }
)

WEBGPU_SAMPLER_KEYS: Final[frozenset[str]] = frozenset(
    {
        "top_p",
        "frequency_penalty",
        "presence_penalty",
        "repetition_penalty",
    }
)

OPENROUTER_SAMPLER_CEILING: Final[frozenset[str]] = frozenset(
    {
        "top_p",
        "min_p",
        "top_k",
        "frequency_penalty",
        "presence_penalty",
        "repetition_penalty",
    }
)

NANOGPT_SAMPLER_KEYS: Final[frozenset[str]] = frozenset(
    {
        "top_p",
        "min_p",
        "top_k",
        "frequency_penalty",
        "presence_penalty",
        "repetition_penalty",
    }
)

OPENAI_COMPAT_SAMPLER_KEYS: Final[frozenset[str]] = frozenset(
    {
        "top_p",
        "min_p",
        "top_k",
        "frequency_penalty",
        "presence_penalty",
        "repetition_penalty",
        "repeat_last_n",
        "dry_multiplier",
        "dry_base",
        "dry_allowed_length",
        "xtc_probability",
        "xtc_threshold",
    }
)

AIHORDE_SAMPLER_KEYS: Final[frozenset[str]] = OPENAI_COMPAT_SAMPLER_KEYS

UNWINDOWED_LONG_FORM_MAX_TOKENS: Final[int] = 1024
UNWINDOWED_UNSAFE_PENALTY_KEYS: Final[frozenset[str]] = frozenset(
    {"frequency_penalty", "repeat_penalty", "repetition_penalty"}
)
_NAMED_SAMPLER_PRESETS: Final[frozenset[str]] = frozenset(
    {"balanced", "anti_cliche", "grounded"}
)

# Ordered progressive stripping tiers on HTTP 400/422 for OpenAI-compatible gateways.
SAMPLER_FALLBACK_TIERS: Final[tuple[tuple[str, ...], ...]] = (
    (
        "dry_multiplier",
        "dry_base",
        "dry_allowed_length",
        "xtc_probability",
        "xtc_threshold",
        "repeat_last_n",
    ),
    ("min_p", "top_k", "repetition_penalty"),
    ("frequency_penalty", "presence_penalty", "top_p"),
)


class ProseSamplerConfig(BaseModel):
    """Decoding & anti-repetition sampler configuration for Actor prose generation."""

    preset: SamplerPresetId = Field(default="default")
    top_p: float | None = Field(default=None, ge=0.05, le=1.0, allow_inf_nan=False)
    min_p: float | None = Field(default=None, ge=0.0, le=0.5, allow_inf_nan=False)
    top_k: int | None = Field(default=None, ge=0, le=200)
    frequency_penalty: float | None = Field(default=None, ge=-2.0, le=2.0, allow_inf_nan=False)
    presence_penalty: float | None = Field(default=None, ge=-2.0, le=2.0, allow_inf_nan=False)
    repeat_penalty: float | None = Field(default=None, ge=0.8, le=2.0, allow_inf_nan=False)
    repeat_last_n: int | None = Field(default=None, ge=0, le=2048)
    dry_multiplier: float | None = Field(default=None, ge=0.0, le=5.0, allow_inf_nan=False)
    dry_base: float | None = Field(default=None, ge=1.0, le=4.0, allow_inf_nan=False)
    dry_allowed_length: int | None = Field(default=None, ge=1, le=20)
    xtc_probability: float | None = Field(default=None, ge=0.0, le=1.0, allow_inf_nan=False)
    xtc_threshold: float | None = Field(default=None, ge=0.0, le=0.5, allow_inf_nan=False)

    @field_validator("preset", mode="before")
    @classmethod
    def _clean_preset(cls, value: object) -> str:
        raw = str(value or "default").strip().lower()
        return raw if raw in SAMPLER_PRESETS else "default"


def normalize_prose_samplers(
    cfg: ProseSamplerConfig | dict[str, object] | None,
) -> ProseSamplerConfig | None:
    """Canonicalize sampler config: 'default' or empty 'custom' -> None; named presets overwrite fields."""
    if cfg is None:
        return None
    parsed = cfg if isinstance(cfg, ProseSamplerConfig) else ProseSamplerConfig.model_validate(cfg)
    if parsed.preset == "default":
        return None
    if parsed.preset in ("balanced", "anti_cliche", "grounded"):
        preset_vals = SAMPLER_PRESETS[parsed.preset]
        return ProseSamplerConfig.model_validate({"preset": parsed.preset, **preset_vals})
    # Custom preset: collapse to None when every numeric field is None.
    has_any = any(getattr(parsed, field) is not None for field in _SAMPLER_NUMERIC_FIELDS)
    return parsed if has_any else None


def resolve_sampler_values(
    cfg: ProseSamplerConfig | None,
) -> dict[str, int | float]:
    """Resolve canonical sampler dict (using ``repeat_penalty``) with dependent-parameter gating."""
    normalized = normalize_prose_samplers(cfg)
    if normalized is None:
        return {}

    raw: dict[str, int | float] = {}
    source = (
        SAMPLER_PRESETS[normalized.preset]
        if normalized.preset in ("balanced", "anti_cliche", "grounded")
        else {
            field: getattr(normalized, field)
            for field in _SAMPLER_NUMERIC_FIELDS
            if getattr(normalized, field) is not None
        }
    )
    for k, v in source.items():
        if v is not None:
            raw[k] = v

    dry_mult = raw.get("dry_multiplier")
    if dry_mult is None or float(dry_mult) <= 0.0:
        raw.pop("dry_base", None)
        raw.pop("dry_allowed_length", None)

    xtc_prob = raw.get("xtc_probability")
    if xtc_prob is None or float(xtc_prob) <= 0.0:
        raw.pop("xtc_threshold", None)

    rep_pen = raw.get("repeat_penalty")
    if rep_pen is None or float(rep_pen) == 1.0:
        raw.pop("repeat_last_n", None)

    return raw


def _ceiling_for_provider(provider_type: str, target_format: SamplerWireFormat) -> frozenset[str]:
    if target_format == "ollama":
        return OLLAMA_SAMPLER_KEYS
    if provider_type == "webgpu":
        return WEBGPU_SAMPLER_KEYS
    if provider_type == "openrouter":
        return OPENROUTER_SAMPLER_CEILING
    if provider_type == "aihorde":
        return AIHORDE_SAMPLER_KEYS
    if provider_type == "nanogpt":
        return NANOGPT_SAMPLER_KEYS
    return OPENAI_COMPAT_SAMPLER_KEYS


def _gate_dependent_wire_keys(wire: dict[str, int | float]) -> dict[str, int | float]:
    """Ensure dependent sampler keys are never sent when their gate key was filtered out."""
    dry_mult = wire.get("dry_multiplier")
    if dry_mult is None or float(dry_mult) <= 0.0:
        wire.pop("dry_base", None)
        wire.pop("dry_allowed_length", None)

    xtc_prob = wire.get("xtc_probability")
    if xtc_prob is None or float(xtc_prob) <= 0.0:
        wire.pop("xtc_threshold", None)

    rep_val = wire.get("repetition_penalty") if "repetition_penalty" in wire else wire.get("repeat_penalty")
    if rep_val is None or float(rep_val) == 1.0:
        wire.pop("repeat_last_n", None)

    return wire


def is_long_form_sampler_call(
    max_tokens: int | None = None,
    long_form: bool = False,
) -> bool:
    """Return True when output can exceed short-turn length (> 1,024 tokens or explicit long_form)."""
    if long_form:
        return True
    if max_tokens is not None and not isinstance(max_tokens, bool):
        try:
            return int(max_tokens) > UNWINDOWED_LONG_FORM_MAX_TOKENS
        except (TypeError, ValueError):
            return False
    return False


def is_windowed_sampler_provider(
    provider_type: str,
    target_format: SamplerWireFormat,
    supported_parameters: Sequence[str] | None = None,
) -> bool:
    """Return True when the target provider/format supports a ``repeat_last_n`` sliding window."""
    if target_format == "ollama":
        return True
    if target_format == "canonical" and provider_type in ("ollama", "browser_ollama"):
        return True
    if provider_type in ("openrouter", "nanogpt", "webgpu"):
        return False
    if supported_parameters:
        cleaned = {str(p).strip() for p in supported_parameters if isinstance(p, str) and p.strip()}
        if cleaned:
            return "repeat_last_n" in cleaned
    return True


def strip_unwindowed_penalties_from_payload(
    payload: dict[str, Any],
    *,
    max_tokens: int | None = None,
    long_form: bool = False,
) -> dict[str, Any]:
    """Drop unwindowed cumulative penalties from a long-form wire payload lacking ``repeat_last_n``."""
    raw_max = max_tokens if max_tokens is not None else payload.get("max_tokens")
    eff_max = raw_max if isinstance(raw_max, int) and not isinstance(raw_max, bool) else None
    if not is_long_form_sampler_call(max_tokens=eff_max, long_form=long_form):
        return dict(payload)
    if "repeat_last_n" in payload:
        return dict(payload)
    out = dict(payload)
    for key in UNWINDOWED_UNSAFE_PENALTY_KEYS:
        out.pop(key, None)
    return out


def resolve_wire_samplers(
    cfg: ProseSamplerConfig | None,
    *,
    target_format: SamplerWireFormat,
    provider_type: str,
    model: str,
    supported_parameters: Sequence[str] | None = None,
    max_tokens: int | None = None,
    long_form: bool = False,
) -> dict[str, int | float]:
    """Filter and translate canonical sampler values for a specific transport, provider, and model."""
    normalized = normalize_prose_samplers(cfg)
    canonical = resolve_sampler_values(normalized)
    if not canonical:
        return {}

    is_named_preset = normalized is not None and normalized.preset in _NAMED_SAMPLER_PRESETS
    is_long_form = is_long_form_sampler_call(max_tokens=max_tokens, long_form=long_form)
    is_native_ollama = target_format == "ollama" or (
        target_format == "canonical" and provider_type in ("ollama", "browser_ollama")
    )
    windowed = is_windowed_sampler_provider(
        provider_type, target_format, supported_parameters=supported_parameters
    )

    supported_set: set[str] | None = None
    if supported_parameters:
        cleaned = {str(p).strip() for p in supported_parameters if isinstance(p, str) and p.strip()}
        if cleaned:
            supported_set = cleaned

    if target_format == "canonical":
        if supported_set is None:
            wire = dict(canonical)
        else:
            wire = {}
            for key, val in canonical.items():
                if key == "repeat_penalty":
                    if "repeat_penalty" not in supported_set and "repetition_penalty" not in supported_set:
                        continue
                elif key not in supported_set:
                    continue
                wire[key] = val
    else:
        is_claude = "claude" in (model or "").lower()
        ceiling = _ceiling_for_provider(provider_type, target_format)

        wire = {}
        for key, val in canonical.items():
            wire_key = (
                "repetition_penalty"
                if key == "repeat_penalty" and (target_format == "openai" or provider_type == "webgpu")
                else key
            )
            if wire_key not in ceiling:
                continue
            if target_format == "openai" and is_claude and wire_key == "top_p":
                continue
            if supported_set is not None:
                if wire_key in ("repeat_penalty", "repetition_penalty"):
                    if "repeat_penalty" not in supported_set and "repetition_penalty" not in supported_set:
                        continue
                elif wire_key not in supported_set:
                    continue
            wire[wire_key] = val

    wire = _gate_dependent_wire_keys(wire)
    if (not windowed and (is_named_preset or is_long_form)) or (
        not is_native_ollama and is_long_form and "repeat_last_n" not in wire
    ):
        for key in UNWINDOWED_UNSAFE_PENALTY_KEYS:
            wire.pop(key, None)
        wire = _gate_dependent_wire_keys(wire)
    return wire
