"""Leaf spatial link override and directed-edge key schemas."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, model_validator

DoorDecision = Literal[
    "admit_once",
    "unlock_door",
    "step_out",
    "talk_through_door",
    "ignore_silent",
]


def directed_edge_key(from_location_id: str, to_location_id: str) -> str:
    """Return canonical directed location-pair key invariant across CoW edge_id edits."""
    return f"{str(from_location_id or '').strip()}->{str(to_location_id or '').strip()}"


def parse_directed_edge_key(raw: str) -> tuple[str, str] | None:
    """Parse canonical `'from_id->to_id'` key into endpoint IDs, returning None if malformed."""
    text = str(raw or "").strip()
    if "->" not in text:
        return None
    left, right = text.split("->", 1)
    left_id = left.strip()
    right_id = right.strip()
    if not left_id or not right_id or left_id == right_id:
        return None
    return left_id, right_id


class MovementLinkOverride(BaseModel):
    """Per-unit or per-item override allowing traversal over a specific secret or blocked link."""

    from_location_id: str
    to_location_id: str
    bidirectional: bool = True

    @model_validator(mode="after")
    def _normalize_ids(self) -> MovementLinkOverride:
        self.from_location_id = str(self.from_location_id or "").strip()
        self.to_location_id = str(self.to_location_id or "").strip()
        if not self.from_location_id or not self.to_location_id:
            raise ValueError("MovementLinkOverride endpoints must be non-empty location IDs.")
        if self.from_location_id == self.to_location_id:
            raise ValueError("MovementLinkOverride endpoints must reference two distinct locations.")
        return self


def _dedupe_schema_link_overrides(
    overrides: Sequence[MovementLinkOverride | dict[str, Any]],
) -> list[MovementLinkOverride]:
    seen: set[tuple[str, str, bool]] = set()
    out: list[MovementLinkOverride] = []
    for raw_ov in overrides:
        ov = raw_ov if isinstance(raw_ov, MovementLinkOverride) else MovementLinkOverride.model_validate(raw_ov)
        if ov.from_location_id == ov.to_location_id:
            continue
        key = (ov.from_location_id, ov.to_location_id, bool(ov.bidirectional))
        if key not in seen:
            seen.add(key)
            out.append(ov)
    return out


def coerce_edge_block_overrides(raw: Any) -> dict[str, bool]:
    """Normalize branch-scoped directed edge block overrides (`{'from->to': bool}`)."""
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, bool] = {}
    for raw_k, raw_v in raw.items():
        parsed = parse_directed_edge_key(str(raw_k or ""))
        if parsed is None:
            continue
        cleaned[directed_edge_key(parsed[0], parsed[1])] = bool(raw_v)
    return cleaned
