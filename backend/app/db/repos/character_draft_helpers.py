"""Extracted character draft conversion and library/cast cloning helpers."""

from __future__ import annotations

import sqlite3
from typing import Any

from app.db.repos.character_clone_helpers import (
    _sanitize_world_character_starting_location_id,
)
from app.db.repos.character_routine_helpers import sanitize_character_default_routine
from app.errors import DomainBadRequestError
from app.schemas.affective import (
    coerce_temperament_archetype,
    default_worldview_for_archetype,
    temperament_config_for_archetype,
)
from app.schemas.character import (
    BaselinePsyche,
    CharacterRecord,
    CharacterUpdatePayload,
    CharacterWizardDraft,
    ItemInstance,
    WorldCastCreatePayload,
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
        age_is_secret=payload.age_is_secret,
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
        lore_entries=[le.model_copy(deep=True) for le in payload.lore_entries],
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
    """Convert a WorldCastCreatePayload update into a full CharacterUpdatePayload."""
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
        age_is_secret=(
            payload.age_is_secret if "age_is_secret" in fset else orig.age_is_secret
        ),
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
        lore_entries=(
            [le.model_copy(deep=True) for le in payload.lore_entries]
            if "lore_entries" in fset
            else [le.model_copy(deep=True) for le in orig.lore_entries]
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
        age_is_secret=src.age_is_secret,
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
        lore_entries=[le.model_copy(deep=True) for le in src.lore_entries],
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
