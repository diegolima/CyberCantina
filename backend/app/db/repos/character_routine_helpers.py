"""Validation, serialization, and remapping helpers for character default routines."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from pydantic import ValidationError

from app.schemas.party import (
    CharacterDefaultRoutineSpec,
    MovementLinkOverride,
    RoutineEntry,
)


def parse_character_default_routine_json(raw: Any) -> CharacterDefaultRoutineSpec | None:
    """Parse stored default_routine_json defensively into a CharacterDefaultRoutineSpec."""
    if raw is None:
        return None
    if isinstance(raw, CharacterDefaultRoutineSpec):
        return raw
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return None
        try:
            data = json.loads(stripped)
        except (ValueError, TypeError):
            return None
    elif isinstance(raw, dict):
        data = raw
    else:
        return None
    if not isinstance(data, dict) or not data.get("routine_entries"):
        return None
    try:
        return CharacterDefaultRoutineSpec.model_validate(data)
    except (ValidationError, ValueError, TypeError):
        return None


def serialize_character_default_routine(
    routine: CharacterDefaultRoutineSpec | None,
) -> str | None:
    """Serialize a CharacterDefaultRoutineSpec to compact JSON or None."""
    if routine is None or not routine.routine_entries:
        return None
    return routine.model_dump_json()


def _load_base_world_location_ids(conn: sqlite3.Connection, world_id: str) -> set[str]:
    rows = conn.execute(
        """
        SELECT id
        FROM location_nodes
        WHERE world_id = ? AND created_at_turn_id IS NULL AND superseded_at_turn_id IS NULL
        """,
        (world_id,),
    ).fetchall()
    return {str(r["id"]) for r in rows}


def _load_base_world_edge_pairs(conn: sqlite3.Connection, world_id: str) -> set[tuple[str, str]]:
    rows = conn.execute(
        """
        SELECT from_location_id, to_location_id
        FROM location_edges
        WHERE world_id = ? AND created_at_turn_id IS NULL AND superseded_at_turn_id IS NULL
        """,
        (world_id,),
    ).fetchall()
    return {(str(r["from_location_id"]), str(r["to_location_id"])) for r in rows}


def validate_and_normalize_character_default_routine(
    conn: sqlite3.Connection,
    world_id: str | None,
    raw_routine: CharacterDefaultRoutineSpec | dict[str, Any] | None,
) -> CharacterDefaultRoutineSpec | None:
    """Validate every stop and link override against world_id's active base locations."""
    if raw_routine is None:
        return None
    spec = (
        raw_routine
        if isinstance(raw_routine, CharacterDefaultRoutineSpec)
        else CharacterDefaultRoutineSpec.model_validate(raw_routine)
    )
    if not world_id:
        raise ValueError(
            "Cannot set a default daily routine on a character without an assigned world."
        )
    valid_loc_ids = _load_base_world_location_ids(conn, world_id)
    for entry in spec.routine_entries:
        if entry.location_id not in valid_loc_ids:
            raise ValueError(
                f"Default routine location '{entry.location_id}' is not a valid base location for world '{world_id}'."
            )
    for ov in [*spec.known_secret_links, *spec.bypass_blocked_links]:
        if ov.from_location_id not in valid_loc_ids or ov.to_location_id not in valid_loc_ids:
            raise ValueError(
                f"Default routine link override '{ov.from_location_id} -> {ov.to_location_id}' references a location outside world '{world_id}'."
            )
    return spec


def sanitize_character_default_routine(
    conn: sqlite3.Connection,
    world_id: str | None,
    raw_routine: CharacterDefaultRoutineSpec | dict[str, Any] | None,
    *,
    prune_missing_edges: bool = True,
) -> CharacterDefaultRoutineSpec | None:
    """Prune stale stops/overrides against world_id's active base graph, returning None if empty."""
    if raw_routine is None or not world_id:
        return None
    spec = parse_character_default_routine_json(
        raw_routine.model_dump() if isinstance(raw_routine, CharacterDefaultRoutineSpec) else raw_routine
    )
    if spec is None:
        return None
    valid_loc_ids = _load_base_world_location_ids(conn, world_id)
    valid_edge_pairs = _load_base_world_edge_pairs(conn, world_id) if prune_missing_edges else None
    remapped = remap_and_prune_character_default_routine(
        spec,
        valid_loc_ids=valid_loc_ids,
        valid_edge_pairs=valid_edge_pairs,
    )
    return parse_character_default_routine_json(remapped)


def resolve_character_update_world_and_routine(
    conn: sqlite3.Connection,
    orig: Any,
    payload: Any,
    target_world_id: str | None,
) -> CharacterDefaultRoutineSpec | None:
    """Resolve and validate target default_routine for update_character using fields_set parity."""
    fields_set = getattr(payload, "model_fields_set", set())
    orig_routine = getattr(orig, "default_routine", None)
    if "default_routine" in fields_set:
        raw_routine = getattr(payload, "default_routine", None)
        if raw_routine is None:
            return None
        if not target_world_id:
            raise ValueError(
                "Cannot set a default daily routine on a character without an assigned world."
            )
        if (
            target_world_id != orig.world_id
            and orig_routine is not None
            and isinstance(raw_routine, CharacterDefaultRoutineSpec)
            and raw_routine.model_dump() == orig_routine.model_dump()
        ):
            return sanitize_character_default_routine(conn, target_world_id, raw_routine)
        return validate_and_normalize_character_default_routine(conn, target_world_id, raw_routine)
    if target_world_id != orig.world_id:
        return None
    return sanitize_character_default_routine(conn, target_world_id, orig_routine, prune_missing_edges=False)


def _map_location_id(
    raw_id: str,
    *,
    valid_loc_ids: set[str],
    loc_id_map: dict[str, str] | None,
    old_loc_name_by_id: dict[str, str] | None,
    new_loc_id_by_name: dict[str, str] | None,
) -> str | None:
    if loc_id_map is not None:
        mapped = loc_id_map.get(raw_id)
    elif old_loc_name_by_id is not None and new_loc_id_by_name is not None:
        old_name = old_loc_name_by_id.get(raw_id, "").strip().casefold()
        mapped = new_loc_id_by_name.get(old_name) if old_name else None
    else:
        mapped = raw_id
    return mapped if mapped and mapped in valid_loc_ids else None


def _remap_link_overrides(
    overrides: list[MovementLinkOverride],
    *,
    valid_loc_ids: set[str],
    valid_edge_pairs: set[tuple[str, str]] | None,
    loc_id_map: dict[str, str] | None,
    old_loc_name_by_id: dict[str, str] | None,
    new_loc_id_by_name: dict[str, str] | None,
) -> list[MovementLinkOverride]:
    out: list[MovementLinkOverride] = []
    for ov in overrides:
        u = _map_location_id(
            ov.from_location_id,
            valid_loc_ids=valid_loc_ids,
            loc_id_map=loc_id_map,
            old_loc_name_by_id=old_loc_name_by_id,
            new_loc_id_by_name=new_loc_id_by_name,
        )
        v = _map_location_id(
            ov.to_location_id,
            valid_loc_ids=valid_loc_ids,
            loc_id_map=loc_id_map,
            old_loc_name_by_id=old_loc_name_by_id,
            new_loc_id_by_name=new_loc_id_by_name,
        )
        if not u or not v or u == v:
            continue
        if valid_edge_pairs is not None:
            edge_exists = (u, v) in valid_edge_pairs or (
                ov.bidirectional and (v, u) in valid_edge_pairs
            )
            if not edge_exists:
                continue
        out.append(
            MovementLinkOverride(
                from_location_id=u,
                to_location_id=v,
                bidirectional=ov.bidirectional,
            )
        )
    return out


def remap_and_prune_character_default_routine(
    raw_routine: str | CharacterDefaultRoutineSpec | dict[str, Any] | None,
    *,
    valid_loc_ids: set[str],
    valid_edge_pairs: set[tuple[str, str]] | None = None,
    loc_id_map: dict[str, str] | None = None,
    old_loc_name_by_id: dict[str, str] | None = None,
    new_loc_id_by_name: dict[str, str] | None = None,
) -> str | None:
    """Remap stop IDs and link overrides, prune invalid/deleted items, and serialize (or None)."""
    spec = parse_character_default_routine_json(raw_routine)
    if spec is None:
        return None
    kept_entries: list[RoutineEntry] = []
    for entry in spec.routine_entries:
        mapped_loc = _map_location_id(
            entry.location_id,
            valid_loc_ids=valid_loc_ids,
            loc_id_map=loc_id_map,
            old_loc_name_by_id=old_loc_name_by_id,
            new_loc_id_by_name=new_loc_id_by_name,
        )
        if not mapped_loc:
            continue
        kept_entries.append(
            RoutineEntry(
                target_time=entry.target_time,
                location_id=mapped_loc,
                label=entry.label,
                days_of_week=entry.days_of_week,
            )
        )
    if not kept_entries:
        return None
    kept_secret = _remap_link_overrides(
        spec.known_secret_links,
        valid_loc_ids=valid_loc_ids,
        valid_edge_pairs=valid_edge_pairs,
        loc_id_map=loc_id_map,
        old_loc_name_by_id=old_loc_name_by_id,
        new_loc_id_by_name=new_loc_id_by_name,
    )
    kept_blocked = _remap_link_overrides(
        spec.bypass_blocked_links,
        valid_loc_ids=valid_loc_ids,
        valid_edge_pairs=valid_edge_pairs,
        loc_id_map=loc_id_map,
        old_loc_name_by_id=old_loc_name_by_id,
        new_loc_id_by_name=new_loc_id_by_name,
    )
    try:
        rebuilt = CharacterDefaultRoutineSpec(
            routine_entries=kept_entries,
            unit_speed_modifier=spec.unit_speed_modifier,
            known_secret_links=kept_secret,
            bypass_blocked_links=kept_blocked,
        )
    except (ValidationError, ValueError):
        return None
    return serialize_character_default_routine(rebuilt)
