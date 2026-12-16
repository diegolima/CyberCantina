"""Extracted character row hydration, SQL insert, and campaign usage helpers."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.db.repos.character_routine_helpers import (
    parse_character_default_routine_json,
    sanitize_character_default_routine,
    serialize_character_default_routine,
)
from app.schemas.character import (
    BaselinePsyche,
    CharacterRecord,
    CharacterScope,
    GalleryImage,
    MemoryShard,
    PersonaLoreEntry,
    VoiceAnchor,
    dump_items_json,
    normalize_address_aliases,
)


def _row_json_col(row: sqlite3.Row, row_keys: Any, col: str, default: Any) -> Any:
    if col in row_keys and row[col]:
        return json.loads(row[col])
    return default


def _row_str_col(row: sqlite3.Row, row_keys: Any, col: str, default: str = "") -> str:
    return row[col] if col in row_keys and row[col] else default


def _normalize_optional_location_id(location_id: str | None) -> str | None:
    """Normalize a nullable location ID by stripping whitespace and converting blanks to None."""
    return (str(location_id).strip() or None) if location_id is not None else None


def _validate_world_character_starting_location_id(
    conn: sqlite3.Connection,
    world_id: str | None,
    location_id: str | None,
    *,
    character_scope: str = "library",
) -> str | None:
    """Ensure location_id is a valid base starting location belonging to world_id."""
    clean_id = _normalize_optional_location_id(location_id)
    if clean_id is None:
        return None
    if not world_id:
        raise ValueError(
            "Cannot set a default starting location on a character without an assigned world."
        )
    row = conn.execute(
        """
        SELECT world_id, created_at_turn_id, superseded_at_turn_id,
               is_starting_location, is_character_starting_location
        FROM location_nodes
        WHERE id = ?
        """,
        (clean_id,),
    ).fetchone()
    if (
        not row
        or row["world_id"] != world_id
        or row["created_at_turn_id"] is not None
        or row["superseded_at_turn_id"] is not None
    ):
        kind_label = (
            "base location"
            if character_scope == "world_bundled"
            else "character starting location"
        )
        raise ValueError(
            f"Location '{clean_id}' is not a valid {kind_label} for world '{world_id}'."
        )
    if character_scope != "world_bundled" and (
        bool(row["is_starting_location"]) or not bool(row["is_character_starting_location"])
    ):
        raise ValueError(
            f"Location '{clean_id}' is not a valid character starting location for world '{world_id}'."
        )
    return clean_id


def _sanitize_world_character_starting_location_id(
    conn: sqlite3.Connection,
    world_id: str | None,
    location_id: str | None,
    *,
    character_scope: str = "library",
) -> str | None:
    """Return location_id if valid as a starting location in world_id, else None."""
    try:
        return _validate_world_character_starting_location_id(
            conn, world_id, location_id, character_scope=character_scope
        )
    except ValueError:
        return None


def _resolve_character_update_world_and_default_loc(
    conn: sqlite3.Connection,
    orig: Any,
    payload: Any,
) -> tuple[str | None, str | None]:
    """Resolve and validate (target_world_id, target_default_starting_location_id) for update_character."""
    character_scope = str(getattr(orig, "character_scope", "library") or "library")
    fields_set = getattr(payload, "model_fields_set", set())
    if "world_id" in fields_set:
        raw_world = getattr(payload, "world_id", None)
        target_world_id = str(raw_world).strip() or None if isinstance(raw_world, str) else raw_world
    else:
        target_world_id = orig.world_id

    if character_scope == "world_bundled" and not target_world_id:
        raise ValueError("World-bundled characters must belong to a world.")

    orig_default_loc = _normalize_optional_location_id(getattr(orig, "default_starting_location_id", None))
    if "default_starting_location_id" in fields_set:
        raw_loc = _normalize_optional_location_id(getattr(payload, "default_starting_location_id", None))
        if target_world_id != orig.world_id and raw_loc is not None and raw_loc == orig_default_loc:
            return target_world_id, _sanitize_world_character_starting_location_id(
                conn, target_world_id, raw_loc, character_scope=character_scope
            )
    elif target_world_id != orig.world_id:
        raw_loc = None
    else:
        raw_loc = orig_default_loc

    return target_world_id, _validate_world_character_starting_location_id(
        conn, target_world_id, raw_loc, character_scope=character_scope
    )


def _build_character_version_snapshot(
    *,
    character_id: str,
    character_scope: str = "library",
    origin_campaign_id: str | None = None,
    world_id: str | None,
    default_starting_location_id: str | None,
    default_routine: Any = None,
    source: Any,
    physical_appearance: str,
    modifications: list[str],
    equipped: list[Any],
    inventory: list[Any],
    tags: list[str],
    address_aliases: list[str] | None = None,
    creator: str,
    creator_notes: str,
    unsupported_fields: dict[str, Any],
    version: int,
    created_at: str,
) -> dict[str, Any]:
    """Build a serializable CharacterRecord-compatible version snapshot dictionary."""
    resolved_aliases = (
        list(address_aliases)
        if address_aliases is not None
        else list(getattr(source, "address_aliases", []) or [])
    )
    raw_lore = getattr(source, "lore_entries", []) or []
    return {
        "id": character_id,
        "character_scope": character_scope,
        "origin_campaign_id": origin_campaign_id,
        "world_id": world_id,
        "default_starting_location_id": default_starting_location_id,
        "default_routine": (
            default_routine.model_dump()
            if hasattr(default_routine, "model_dump")
            else default_routine
        ),
        "name": source.name,
        "tagline": source.tagline,
        "species": source.species,
        "sex": source.sex,
        "pronouns": source.pronouns,
        "age": source.age,
        "age_is_secret": bool(getattr(source, "age_is_secret", False)),
        "character_bio": source.character_bio,
        "physical_appearance": physical_appearance,
        "build_and_height": source.build_and_height,
        "distinctive_features": list(source.distinctive_features),
        "posture": source.posture,
        "mannerisms": list(source.mannerisms),
        "modifications": list(modifications),
        "visual_aesthetic": source.visual_aesthetic,
        "personality_traits": list(source.personality_traits),
        "core_persona": source.core_persona,
        "moral_code": list(source.moral_code),
        "quirks_flaws": list(source.quirks_flaws),
        "communication_style": list(source.communication_style),
        "initial_message": source.initial_message,
        "equipped": [it.model_dump() for it in equipped],
        "inventory": [it.model_dump() for it in inventory],
        "voice_anchors": [v.model_dump() for v in source.voice_anchors],
        "baseline_psyche": json.loads(source.baseline_psyche.model_dump_json()),
        "memory_shards": [m.model_dump() for m in source.memory_shards],
        "lore_entries": [
            le.model_dump() if hasattr(le, "model_dump") else dict(le)
            for le in raw_lore
        ],
        "tags": list(tags),
        "address_aliases": resolved_aliases,
        "creator": creator,
        "creator_notes": creator_notes,
        "unsupported_fields": dict(unsupported_fields),
        "version": version,
        "pending_deletion": False,
        "created_at": created_at,
    }


def count_character_campaign_usage_conn(
    conn: sqlite3.Connection,
    character_id: str,
) -> int:
    """Count distinct campaigns referencing character_id as focus, persona, POV, or participant."""
    usage_row = conn.execute(
        """
        SELECT COUNT(DISTINCT campaign_id) AS cnt
        FROM (
            SELECT campaign_id FROM campaign_characters WHERE character_id = ?
            UNION
            SELECT id AS campaign_id FROM campaigns
            WHERE character_id = ? OR persona_character_id = ? OR active_pov_actor_id = ?
            UNION
            SELECT campaign_id FROM turn_nodes WHERE pov_actor_id = ?
        )
        """,
        (character_id, character_id, character_id, character_id, character_id),
    ).fetchone()
    return int(usage_row["cnt"]) if usage_row else 0


def parse_character_row_record(
    row: sqlite3.Row,
    parsed_shards: list[MemoryShard],
) -> CharacterRecord:
    """Construct a CharacterRecord from a SQLite characters row and pre-filtered shards."""
    row_keys = row.keys()
    raw_scope = str(_row_str_col(row, row_keys, "character_scope", "library")).strip()
    character_scope: CharacterScope = (
        raw_scope if raw_scope in ("world_bundled", "campaign_persona") else "library"  # type: ignore[assignment]
    )
    raw_aliases = _row_json_col(row, row_keys, "address_aliases_json", [])
    raw_origin = (
        str(row["origin_campaign_id"]).strip() or None
        if "origin_campaign_id" in row_keys and row["origin_campaign_id"]
        else None
    )
    raw_lore = _row_json_col(row, row_keys, "lore_entries_json", [])
    return CharacterRecord(
        id=row["id"],
        world_id=row["world_id"],
        character_scope=character_scope,
        origin_campaign_id=raw_origin,
        default_starting_location_id=(
            row["default_starting_location_id"] if "default_starting_location_id" in row_keys else None
        ),
        default_routine=(
            parse_character_default_routine_json(row["default_routine_json"])
            if "default_routine_json" in row_keys and row["world_id"]
            else None
        ),
        name=row["name"],
        tagline=row["tagline"],
        species=_row_str_col(row, row_keys, "species", "Human"),
        sex=_row_str_col(row, row_keys, "sex"),
        pronouns=_row_str_col(row, row_keys, "pronouns"),
        age=_row_str_col(row, row_keys, "age"),
        age_is_secret=(
            bool(row["age_is_secret"])
            if "age_is_secret" in row_keys and row["age_is_secret"] is not None
            else False
        ),
        character_bio=_row_str_col(row, row_keys, "character_bio"),
        physical_appearance=_row_str_col(row, row_keys, "physical_appearance"),
        build_and_height=_row_str_col(row, row_keys, "build_and_height"),
        distinctive_features=_row_json_col(row, row_keys, "distinctive_features_json", []),
        posture=_row_str_col(row, row_keys, "posture"),
        mannerisms=_row_json_col(row, row_keys, "mannerisms_json", []),
        modifications=_row_json_col(row, row_keys, "modifications_json", []),
        visual_aesthetic=_row_str_col(row, row_keys, "visual_aesthetic"),
        personality_traits=_row_json_col(row, row_keys, "personality_traits_json", []),
        core_persona=row["core_persona"],
        moral_code=_row_json_col(row, row_keys, "moral_code_json", []),
        quirks_flaws=_row_json_col(row, row_keys, "quirks_flaws_json", []),
        communication_style=_row_json_col(row, row_keys, "communication_style_json", []),
        initial_message=row["initial_message"] if "initial_message" in row_keys else "",
        equipped=_row_json_col(row, row_keys, "equipped_json", []),
        inventory=_row_json_col(row, row_keys, "inventory_json", []),
        voice_anchors=[
            VoiceAnchor.model_validate(v)
            for v in json.loads(row["voice_anchors_json"] or "[]")
        ],
        baseline_psyche=BaselinePsyche.model_validate_json(row["baseline_psyche_json"]),
        memory_shards=parsed_shards,
        lore_entries=[
            PersonaLoreEntry.model_validate(entry)
            for entry in raw_lore
            if isinstance(entry, dict)
        ],
        tags=_row_json_col(row, row_keys, "tags_json", []),
        address_aliases=normalize_address_aliases(raw_aliases if isinstance(raw_aliases, list) else []),
        creator=_row_str_col(row, row_keys, "creator"),
        creator_notes=_row_str_col(row, row_keys, "creator_notes"),
        portraits=_row_json_col(row, row_keys, "portraits_json", {}),
        gallery=[
            GalleryImage.model_validate(img)
            for img in _row_json_col(row, row_keys, "gallery_json", [])
        ],
        unsupported_fields=_row_json_col(row, row_keys, "unsupported_fields_json", {}),
        version=row["version"] if "version" in row_keys and row["version"] is not None else 1,
        pending_deletion=bool(row["pending_deletion"]) if "pending_deletion" in row_keys else False,
        created_at=row["created_at"],
    )


def insert_character_row_conn(
    conn: sqlite3.Connection,
    *,
    character_id: str,
    owner_id: str | None,
    character_scope: CharacterScope = "library",
    origin_campaign_id: str | None = None,
    world_id: str | None,
    default_loc_id: str | None,
    default_routine_json: str | None,
    draft: Any,
    equipped_json: str,
    inventory_json: str,
    clean_tags: list[str],
    address_aliases_json: str | None = None,
    creator_str: str,
    creator_notes_str: str,
    portraits_json: str,
    gallery_json: str,
    now: str,
) -> None:
    """Insert a new row into `characters` from normalized fields."""
    resolved_aliases_json = (
        address_aliases_json
        if address_aliases_json is not None
        else json.dumps(normalize_address_aliases(getattr(draft, "address_aliases", []) or []))
    )
    clean_origin_campaign_id = (
        str(origin_campaign_id).strip() or None if origin_campaign_id is not None else None
    )
    raw_lore = getattr(draft, "lore_entries", []) or []
    lore_entries_json = json.dumps(
        [
            le.model_dump() if hasattr(le, "model_dump") else dict(le)
            for le in raw_lore
        ]
    )
    age_is_secret_int = 1 if bool(getattr(draft, "age_is_secret", False)) else 0
    conn.execute(
        """
        INSERT INTO characters (
            id, owner_id, character_scope, origin_campaign_id, world_id, default_starting_location_id, default_routine_json, name, tagline, species, sex, pronouns, age, age_is_secret,
            character_bio, physical_appearance, build_and_height, distinctive_features_json,
            posture, mannerisms_json, modifications_json, visual_aesthetic,
            personality_traits_json, core_persona, moral_code_json, quirks_flaws_json,
            communication_style_json, initial_message, equipped_json, inventory_json,
            voice_anchors_json, baseline_psyche_json, memory_shards_json, lore_entries_json, tags_json, address_aliases_json,
            creator, creator_notes, portraits_json, gallery_json, unsupported_fields_json,
            version, created_at
        )
        VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            1, ?
        )
        """,
        (
            character_id,
            owner_id,
            character_scope,
            clean_origin_campaign_id,
            world_id,
            default_loc_id,
            default_routine_json,
            draft.name,
            draft.tagline,
            draft.species,
            draft.sex,
            draft.pronouns,
            draft.age,
            age_is_secret_int,
            draft.character_bio,
            draft.physical_appearance,
            draft.build_and_height,
            json.dumps(draft.distinctive_features),
            draft.posture,
            json.dumps(draft.mannerisms),
            json.dumps(draft.modifications),
            draft.visual_aesthetic,
            json.dumps(draft.personality_traits),
            draft.core_persona,
            json.dumps(draft.moral_code),
            json.dumps(draft.quirks_flaws),
            json.dumps(draft.communication_style),
            draft.initial_message,
            equipped_json,
            inventory_json,
            json.dumps([v.model_dump() for v in draft.voice_anchors]),
            draft.baseline_psyche.model_dump_json(),
            json.dumps([m.model_dump() for m in draft.memory_shards]),
            lore_entries_json,
            json.dumps(clean_tags),
            resolved_aliases_json,
            creator_str,
            creator_notes_str,
            portraits_json,
            gallery_json,
            json.dumps(draft.unsupported_fields or {}),
            now,
        ),
    )


def build_restore_core_snap_fields_conn(
    conn: sqlite3.Connection,
    snap: CharacterRecord,
    current_char: CharacterRecord,
    *,
    slugify_tag_fn: Any,
) -> tuple[tuple[Any, ...], str]:
    """Serialize core character columns and unsupported_fields for version restore."""
    restored_world_id = snap.world_id or (
        current_char.world_id if current_char.character_scope == "world_bundled" else None
    )
    restored_default_loc_id = _sanitize_world_character_starting_location_id(
        conn,
        restored_world_id,
        snap.default_starting_location_id,
        character_scope=current_char.character_scope,
    )
    restored_default_routine = sanitize_character_default_routine(
        conn, restored_world_id, snap.default_routine
    )
    core_fields = (
        restored_world_id,
        restored_default_loc_id,
        serialize_character_default_routine(restored_default_routine),
        snap.name,
        snap.tagline,
        snap.species,
        snap.sex,
        snap.pronouns,
        snap.age,
        1 if snap.age_is_secret else 0,
        snap.character_bio,
        snap.physical_appearance,
        snap.build_and_height,
        json.dumps(snap.distinctive_features),
        snap.posture,
        json.dumps(snap.mannerisms),
        json.dumps(snap.modifications),
        snap.visual_aesthetic,
        json.dumps(snap.personality_traits),
        snap.core_persona,
        json.dumps(snap.moral_code),
        json.dumps(snap.quirks_flaws),
        json.dumps(snap.communication_style),
        snap.initial_message,
        dump_items_json(snap.equipped),
        dump_items_json(snap.inventory),
        json.dumps([v.model_dump() for v in snap.voice_anchors]),
        snap.baseline_psyche.model_dump_json(),
        json.dumps([m.model_dump() for m in snap.memory_shards]),
        json.dumps([le.model_dump() for le in snap.lore_entries]),
        json.dumps([slugify_tag_fn(t) for t in snap.tags if t and t.strip()]),
        json.dumps(normalize_address_aliases(snap.address_aliases)),
        snap.creator,
        snap.creator_notes,
    )
    return core_fields, json.dumps(snap.unsupported_fields or {})


def __getattr__(name: str) -> Any:
    if name in (
        "build_character_draft_from_world_cast_payload",
        "build_world_cast_update_payload",
        "build_draft_from_character_record",
        "prepare_library_copy_draft_conn",
        "prepare_world_cast_import_draft_conn",
    ):
        from app.db.repos import character_draft_helpers

        return getattr(character_draft_helpers, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
