"""Shared typed helpers for Pydantic v2 constrained JSON schema generation."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from pydantic import JsonValue
from pydantic.config import JsonDict


def require_schema_properties(
    *,
    exclude: tuple[str, ...] = (),
) -> Callable[[JsonDict], None]:
    """Return a Pydantic ``json_schema_extra`` hook marking schema properties required."""

    def _apply(schema: JsonDict) -> None:
        props = schema.get("properties")
        if isinstance(props, dict):
            required: list[JsonValue] = (
                [k for k in props if k not in exclude]
                if exclude
                else list(props.keys())
            )
            schema["required"] = required

    return _apply


def require_schema_keys(keys: Sequence[str]) -> Callable[[JsonDict], None]:
    """Return a Pydantic ``json_schema_extra`` hook requiring an explicit key allowlist."""
    target_keys = tuple(keys)

    def _apply(schema: JsonDict) -> None:
        props = schema.get("properties")
        if isinstance(props, dict):
            required: list[JsonValue] = [k for k in target_keys if k in props]
            schema["required"] = required

    return _apply
