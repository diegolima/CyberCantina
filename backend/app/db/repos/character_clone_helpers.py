"""Extracted character row hydration, SQL insert, and campaign usage helpers."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.db.repos.character_routine_helpers import (
    parse_character_default_routine_json,
    sanitize_character_default_routine,
)
from app.errors import DomainBadRequestError
from app.schemas.affective import (
    coerce_temperament_archetype,
    default_worldview_for_archetype,
    temperament_config_for_archetype,
)
from app.schemas.character import (
    BaselinePsyche,
    CharacterRecord,
    CharacterScope,
    CharacterUpdatePayload,
    CharacterWizardDraft,
    GalleryImage,
    ItemInstance,
    MemoryShard,
    VoiceAnchor,
    WorldCastCreatePayload,
    normalize_address_aliases,
)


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
    return {
        "id": character_id,
        "character_scope": character_scope,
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
    """Count distinct campaigns referencing character_id as focus or participant."""
    usage_row = conn.execute(
        """
        SELECT COUNT(DISTINCT campaign_id) AS cnt
        FROM (
            SELECT campaign_id FROM campaign_characters WHERE character_id = ?
            UNION
            SELECT id AS campaign_id FROM campaigns WHERE character_id = ?
        )
        """,
        (character_id, character_id),
    ).fetchone()
    return int(usage_row["cnt"]) if usage_row else 0


def parse_character_row_record(
    row: sqlite3.Row,
    parsed_shards: list[MemoryShard],
) -> CharacterRecord:
    """Construct a CharacterRecord from a SQLite characters row and pre-filtered shards."""
    row_keys = row.keys()
    raw_scope = (
        str(row["character_scope"]).strip()
        if "character_scope" in row_keys and row["character_scope"]
        else "library"
    )
    character_scope: CharacterScope = (
        "world_bundled" if raw_scope == "world_bundled" else "library"
    )
    raw_aliases = (
        json.loads(row["address_aliases_json"] or "[]")
        if "address_aliases_json" in row_keys and row["address_aliases_json"]
        else []
    )
    raw_origin_campaign = (
        str(row["origin_campaign_id"]).strip() or None
        if "origin_campaign_id" in row_keys and row["origin_campaign_id"]
        else None
    )
    return CharacterRecord(
        id=row["id"],
        world_id=row["world_id"],
        character_scope=character_scope,
        origin_campaign_id=raw_origin_campaign,
        default_starting_location_id=(
            row["default_starting_location_id"]
            if "default_starting_location_id" in row_keys
            else None
        ),
        default_routine=(
            parse_character_default_routine_json(row["default_routine_json"])
            if "default_routine_json" in row_keys and row["world_id"]
            else None
        ),
        name=row["name"],
        tagline=row["tagline"],
        species=row["species"] if "species" in row_keys and row["species"] else "Human",
        sex=row["sex"] if "sex" in row_keys and row["sex"] else "",
        pronouns=row["pronouns"] if "pronouns" in row_keys and row["pronouns"] else "",
        age=row["age"] if "age" in row_keys and row["age"] else "",
        character_bio=(
            row["character_bio"]
            if "character_bio" in row_keys and row["character_bio"]
            else ""
        ),
        physical_appearance=(
            row["physical_appearance"]
            if "physical_appearance" in row_keys and row["physical_appearance"]
            else ""
        ),
        build_and_height=(
            row["build_and_height"]
            if "build_and_height" in row_keys and row["build_and_height"]
            else ""
        ),
        distinctive_features=(
            json.loads(row["distinctive_features_json"] or "[]")
            if "distinctive_features_json" in row_keys and row["distinctive_features_json"]
            else []
        ),
        posture=row["posture"] if "posture" in row_keys and row["posture"] else "",
        mannerisms=(
            json.loads(row["mannerisms_json"] or "[]")
            if "mannerisms_json" in row_keys and row["mannerisms_json"]
            else []
        ),
        modifications=(
            json.loads(row["modifications_json"] or "[]")
            if "modifications_json" in row_keys and row["modifications_json"]
            else []
        ),
        visual_aesthetic=(
            row["visual_aesthetic"]
            if "visual_aesthetic" in row_keys and row["visual_aesthetic"]
            else ""
        ),
        personality_traits=(
            json.loads(row["personality_traits_json"] or "[]")
            if "personality_traits_json" in row_keys and row["personality_traits_json"]
            else []
        ),
        core_persona=row["core_persona"],
        moral_code=(
            json.loads(row["moral_code_json"] or "[]")
            if "moral_code_json" in row_keys and row["moral_code_json"]
            else []
        ),
        quirks_flaws=(
            json.loads(row["quirks_flaws_json"] or "[]")
            if "quirks_flaws_json" in row_keys and row["quirks_flaws_json"]
            else []
        ),
        communication_style=(
            json.loads(row["communication_style_json"] or "[]")
            if "communication_style_json" in row_keys and row["communication_style_json"]
            else []
        ),
        initial_message=row["initial_message"] if "initial_message" in row_keys else "",
        equipped=json.loads(row["equipped_json"] or "[]") if "equipped_json" in row_keys else [],
        inventory=json.loads(row["inventory_json"] or "[]") if "inventory_json" in row_keys else [],
        voice_anchors=[
            VoiceAnchor.model_validate(v)
            for v in json.loads(row["voice_anchors_json"] or "[]")
        ],
        baseline_psyche=BaselinePsyche.model_validate_json(row["baseline_psyche_json"]),
        memory_shards=parsed_shards,
        tags=json.loads(row["tags_json"] or "[]") if "tags_json" in row_keys and row["tags_json"] else [],
        address_aliases=normalize_address_aliases(raw_aliases if isinstance(raw_aliases, list) else []),
        creator=row["creator"] if "creator" in row_keys and row["creator"] else "",
        creator_notes=(
            row["creator_notes"]
            if "creator_notes" in row_keys and row["creator_notes"]
            else ""
        ),
        portraits=(
            json.loads(row["portraits_json"] or "{}")
            if "portraits_json" in row_keys and row["portraits_json"]
            else {}
        ),
        gallery=(
            [
                GalleryImage.model_validate(img)
                for img in json.loads(row["gallery_json"] or "[]")
            ]
            if "gallery_json" in row_keys and row["gallery_json"]
            else []
        ),
        unsupported_fields=(
            json.loads(row["unsupported_fields_json"] or "{}")
            if "unsupported_fields_json" in row_keys and row["unsupported_fields_json"]
            else {}
        ),
        version=row["version"] if "version" in row_keys and row["version"] is not None else 1,
        pending_deletion=(
            bool(row["pending_deletion"]) if "pending_deletion" in row_keys else False
        ),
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
    conn.execute(
        """
        INSERT INTO characters (
            id, owner_id, character_scope, origin_campaign_id, world_id, default_starting_location_id, default_routine_json, name, tagline, species, sex, pronouns, age,
            character_bio, physical_appearance, build_and_height, distinctive_features_json,
            posture, mannerisms_json, modifications_json, visual_aesthetic,
            personality_traits_json, core_persona, moral_code_json, quirks_flaws_json,
            communication_style_json, initial_message, equipped_json, inventory_json,
            voice_anchors_json, baseline_psyche_json, memory_shards_json, tags_json, address_aliases_json,
            creator, creator_notes, portraits_json, gallery_json, unsupported_fields_json,
            version, created_at
        )
        VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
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


def build_character_draft_from_world_cast_payload(
    payload: WorldCastCreatePayload,
) -> CharacterWizardDraft:
    """Convert a streamlined or full WorldCastCreatePayload into a validated CharacterWizardDraft."""
    if payload.baseline_psyche is not None:
        baseline_psyche = payload.baseline_psyche.model_copy(deep=True)
        if payload.temperament_archetype:
            arch = coerce_temperament_archetype(payload.temperament_archetype)
            baseline_psyche.temperament = temperament_config_for_archetype(arch)
    else:
        arch = coerce_temperament_archetype(payload.temperament_archetype or "")
        defaults = WorldCastCreatePayload.default_psyche_fields(payload.tagline)
        baseline_psyche = BaselinePsyche(
            mood_label="Composed",
            core_drive=defaults["core_drive"],
            core_fear=defaults["core_fear"],
            default_want=defaults["default_want"],
            default_plan=defaults["default_plan"],
            initial_worldview=default_worldview_for_archetype(arch),
            temperament=temperament_config_for_archetype(arch),
        )
    return CharacterWizardDraft(
        default_starting_location_id=payload.default_starting_location_id,
        default_routine=payload.default_routine,
        name=payload.name,
        tagline=payload.tagline,
        species=payload.species,
        sex=payload.sex,
        pronouns=payload.pronouns,
        age=payload.age,
        character_bio=payload.character_bio,
        build_and_height=payload.build_and_height,
        distinctive_features=list(payload.distinctive_features),
        posture=payload.posture,
        mannerisms=list(payload.mannerisms),
        visual_aesthetic=payload.visual_aesthetic,
        personality_traits=list(payload.personality_traits),
        core_persona=payload.core_persona,
        moral_code=list(payload.moral_code),
        quirks_flaws=list(payload.quirks_flaws),
        communication_style=list(payload.communication_style),
        initial_message=payload.initial_message,
        equipped=list(payload.equipped),
        inventory=list(payload.inventory),
        voice_anchors=list(payload.voice_anchors),
        baseline_psyche=baseline_psyche,
        memory_shards=list(payload.memory_shards),
        tags=list(payload.tags),
        address_aliases=list(payload.address_aliases),
        creator=payload.creator,
        creator_notes=payload.creator_notes,
        portraits=dict(payload.portraits),
        gallery=list(payload.gallery),
        unsupported_fields=dict(payload.unsupported_fields or {}),
    )


def build_world_cast_update_payload(
    orig: CharacterRecord,
    world_id: str,
    payload: WorldCastCreatePayload,
) -> CharacterUpdatePayload:
    """Convert a WorldCastCreatePayload update into a full CharacterUpdatePayload.

    Preserves omitted full-sheet fields from ``orig`` when a streamlined Quick-Edit
    payload updates only basic fields.
    """
    fset = payload.model_fields_set
    if payload.baseline_psyche is not None:
        baseline_psyche = payload.baseline_psyche.model_copy(deep=True)
        if payload.temperament_archetype:
            arch = coerce_temperament_archetype(payload.temperament_archetype)
            baseline_psyche.temperament = temperament_config_for_archetype(arch)
    else:
        baseline_psyche = orig.baseline_psyche.model_copy(deep=True)
        if payload.temperament_archetype:
            arch = coerce_temperament_archetype(payload.temperament_archetype)
            baseline_psyche.temperament = temperament_config_for_archetype(arch)
    return CharacterUpdatePayload(
        world_id=world_id,
        default_starting_location_id=(
            payload.default_starting_location_id
            if "default_starting_location_id" in fset
            else orig.default_starting_location_id
        ),
        default_routine=(
            payload.default_routine if "default_routine" in fset else orig.default_routine
        ),
        name=payload.name,
        tagline=payload.tagline,
        species=payload.species if "species" in fset else orig.species,
        sex=payload.sex if "sex" in fset else orig.sex,
        pronouns=payload.pronouns if "pronouns" in fset else orig.pronouns,
        age=payload.age if "age" in fset else orig.age,
        character_bio=(
            payload.character_bio if "character_bio" in fset else orig.character_bio
        ),
        physical_appearance=orig.physical_appearance,
        build_and_height=(
            payload.build_and_height
            if "build_and_height" in fset
            else orig.build_and_height
        ),
        distinctive_features=(
            list(payload.distinctive_features)
            if "distinctive_features" in fset
            else list(orig.distinctive_features)
        ),
        posture=payload.posture if "posture" in fset else orig.posture,
        mannerisms=(
            list(payload.mannerisms) if "mannerisms" in fset else list(orig.mannerisms)
        ),
        modifications=list(orig.modifications),
        visual_aesthetic=(
            payload.visual_aesthetic
            if "visual_aesthetic" in fset
            else orig.visual_aesthetic
        ),
        personality_traits=(
            list(payload.personality_traits)
            if "personality_traits" in fset
            else list(orig.personality_traits)
        ),
        core_persona=payload.core_persona,
        moral_code=(
            list(payload.moral_code) if "moral_code" in fset else list(orig.moral_code)
        ),
        quirks_flaws=(
            list(payload.quirks_flaws)
            if "quirks_flaws" in fset
            else list(orig.quirks_flaws)
        ),
        communication_style=(
            list(payload.communication_style)
            if "communication_style" in fset
            else list(orig.communication_style)
        ),
        initial_message=(
            payload.initial_message
            if "initial_message" in fset
            else orig.initial_message
        ),
        equipped=list(payload.equipped) if "equipped" in fset else list(orig.equipped),
        inventory=list(payload.inventory) if "inventory" in fset else list(orig.inventory),
        voice_anchors=(
            list(payload.voice_anchors)
            if "voice_anchors" in fset
            else list(orig.voice_anchors)
        ),
        baseline_psyche=baseline_psyche,
        memory_shards=(
            list(payload.memory_shards)
            if "memory_shards" in fset
            else list(orig.memory_shards)
        ),
        tags=list(payload.tags) if "tags" in fset else list(orig.tags),
        address_aliases=(
            list(payload.address_aliases)
            if "address_aliases" in fset
            else list(orig.address_aliases)
        ),
        creator=payload.creator if "creator" in fset else orig.creator,
        creator_notes=(
            payload.creator_notes if "creator_notes" in fset else orig.creator_notes
        ),
        portraits=dict(payload.portraits) if "portraits" in fset else dict(orig.portraits),
        gallery=list(payload.gallery) if "gallery" in fset else list(orig.gallery),
        unsupported_fields=(
            dict(payload.unsupported_fields or {})
            if "unsupported_fields" in fset
            else dict(orig.unsupported_fields or {})
        ),
    )


def build_draft_from_character_record(
    src: CharacterRecord,
    *,
    name: str | None = None,
    default_starting_location_id: str | None = None,
    default_routine: Any = None,
    strip_foreign_lore_world: bool = False,
) -> CharacterWizardDraft:
    """Clone an existing CharacterRecord into a fresh CharacterWizardDraft."""
    def _clean_items(items: list[ItemInstance]) -> list[ItemInstance]:
        if not strip_foreign_lore_world:
            return [it.model_copy(deep=True) for it in items]
        out: list[ItemInstance] = []
        for it in items:
            copy_it = it.model_copy(deep=True)
            if copy_it.lore_id:
                copy_it.lore_id = None
                copy_it.flags = [f for f in copy_it.flags if f != "artifact"]
            out.append(copy_it)
        return out

    return CharacterWizardDraft(
        default_starting_location_id=default_starting_location_id,
        default_routine=default_routine,
        name=(name.strip() if name and name.strip() else src.name),
        tagline=src.tagline,
        species=src.species,
        sex=src.sex,
        pronouns=src.pronouns,
        age=src.age,
        character_bio=src.character_bio,
        physical_appearance=src.physical_appearance,
        build_and_height=src.build_and_height,
        distinctive_features=list(src.distinctive_features),
        posture=src.posture,
        mannerisms=list(src.mannerisms),
        modifications=list(src.modifications),
        visual_aesthetic=src.visual_aesthetic,
        personality_traits=list(src.personality_traits),
        core_persona=src.core_persona,
        moral_code=list(src.moral_code),
        quirks_flaws=list(src.quirks_flaws),
        communication_style=list(src.communication_style),
        initial_message=src.initial_message,
        equipped=_clean_items(src.equipped),
        inventory=_clean_items(src.inventory),
        voice_anchors=[v.model_copy(deep=True) for v in src.voice_anchors],
        baseline_psyche=src.baseline_psyche.model_copy(deep=True),
        memory_shards=[m.model_copy(deep=True) for m in src.memory_shards],
        tags=list(src.tags),
        address_aliases=list(src.address_aliases),
        creator=src.creator,
        creator_notes=src.creator_notes,
        portraits=dict(src.portraits),
        gallery=[g.model_copy(deep=True) for g in src.gallery],
        unsupported_fields=dict(src.unsupported_fields or {}),
    )


def prepare_library_copy_draft_conn(
    conn: sqlite3.Connection,
    src: CharacterRecord,
    *,
    name: str | None = None,
    clear_world_link: bool = False,
) -> tuple[CharacterWizardDraft, str | None]:
    """Build a library CharacterWizardDraft cloned from src, sanitizing world/routine refs."""
    target_world_id = None if clear_world_link else src.world_id
    if target_world_id:
        sanitized_loc_id = _sanitize_world_character_starting_location_id(
            conn,
            target_world_id,
            src.default_starting_location_id,
            character_scope="library",
        )
        sanitized_routine = sanitize_character_default_routine(
            conn, target_world_id, src.default_routine
        )
    else:
        sanitized_loc_id = None
        sanitized_routine = None
    draft = build_draft_from_character_record(
        src,
        name=name,
        default_starting_location_id=sanitized_loc_id,
        default_routine=sanitized_routine,
        strip_foreign_lore_world=(target_world_id is None),
    )
    return draft, target_world_id


def prepare_world_cast_import_draft_conn(
    conn: sqlite3.Connection,
    world_id: str,
    src: CharacterRecord,
) -> CharacterWizardDraft:
    """Build a world_bundled CharacterWizardDraft cloned from src into world_id."""
    if src.character_scope != "library":
        raise DomainBadRequestError("Only library characters can be imported into world cast.")
    same_world = src.world_id == world_id
    if same_world:
        sanitized_loc_id = _sanitize_world_character_starting_location_id(
            conn,
            world_id,
            src.default_starting_location_id,
            character_scope="world_bundled",
        )
        sanitized_routine = sanitize_character_default_routine(
            conn, world_id, src.default_routine
        )
    else:
        sanitized_loc_id = None
        sanitized_routine = None
    return build_draft_from_character_record(
        src,
        default_starting_location_id=sanitized_loc_id,
        default_routine=sanitized_routine,
        strip_foreign_lore_world=not same_world,
    )
