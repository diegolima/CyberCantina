"""Shared snapshot hashing, CoW counters, inline-edit merging, and curated proposal errors."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from app.schemas.character import CharacterRecord
from app.schemas.note import UserNoteRecord
from app.schemas.persona import PersonaRecord
from app.schemas.world import WorldRecord
from app.schemas.workspace_gm import (
    MAX_INLINE_EDIT_CHARS,
    WorkspaceGmChangeItem,
)

# Subfields that may be overridden inline by the user inside `value_kind == "object"` changes.
# Structural/security keys (`id`, `world_id`, `location_id`, `container_id`, `depth`, `lore_id`)
# are strictly excluded so tampered requests cannot smuggle graph or ID mutations.
ALLOWLISTED_OBJECT_INLINE_SUBFIELDS: frozenset[str] = frozenset(
    {
        "title",
        "content",
        "entity_tags",
        "event_timestamp",
        "category",
        "name",
        "note",
        "flags",
        "keywords",
        "is_secret",
        "trigger_keywords",
        "context",
        "snippet",
        "summary",
        "deadline_cue",
        "mood_label",
        "valence",
        "arousal",
        "archetype",
        "benevolence",
        "belonging",
        "agency",
        "emotional_weight",
    }
)


class WorkspaceProposalError(Exception):
    """Base curated exception whose `.user_message` is safe for API responses."""

    status_code: int = 400

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


class ProposalValidationError(WorkspaceProposalError):
    """Raised when a proposal patch or inline edit violates schema or boundary rules."""

    status_code = 400


class ProposalNotFoundError(WorkspaceProposalError):
    """Raised when the target message, proposal, or asset is missing or unowned."""

    status_code = 404


class ProposalConflictError(WorkspaceProposalError):
    """Raised when optimistic concurrency or proposal state checks fail."""

    status_code = 409


class ProposalForbiddenError(WorkspaceProposalError):
    """Raised when the caller lacks permission to stage or apply a proposal."""

    status_code = 403


def _canonical_sha256(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compute_world_snapshot_hash(world: WorldRecord) -> str:
    """Compute canonical SHA-256 over the editable prose/rules/lore subset of a WorldRecord."""
    snap = {
        "id": world.id,
        "name": world.name,
        "global_rules": world.global_rules.model_dump(),
        "lore_nodes": [
            {
                "id": ln.id,
                "title": ln.title,
                "category": ln.category,
                "content": ln.content,
                "entity_tags": list(ln.entity_tags),
                "event_timestamp": ln.event_timestamp,
            }
            for ln in world.lore_nodes
        ],
        "locations": [
            {
                "id": loc.id,
                "name": loc.name,
                "summary": loc.summary,
                "description": loc.description,
                "environmental_tags": list(loc.environmental_tags),
                "starting_message": loc.starting_message,
                "lore_nodes": [
                    {
                        "id": ln.id,
                        "title": ln.title,
                        "category": ln.category,
                        "content": ln.content,
                        "entity_tags": list(ln.entity_tags),
                        "event_timestamp": ln.event_timestamp,
                    }
                    for ln in loc.lore_nodes
                ],
            }
            for loc in world.locations
        ],
        "containers": [
            {
                "id": cont.id,
                "parent_container_id": cont.parent_container_id,
                "depth": int(cont.depth),
                "name": cont.name,
                "icon": cont.icon,
                "description": cont.description,
                "environmental_tags": list(cont.environmental_tags),
                "lore_nodes": [
                    {
                        "id": ln.id,
                        "title": ln.title,
                        "category": ln.category,
                        "content": ln.content,
                        "entity_tags": list(ln.entity_tags),
                        "event_timestamp": ln.event_timestamp,
                    }
                    for ln in cont.lore_nodes
                ]
                if int(cont.depth) == 1
                else [],
            }
            for cont in (world.containers or [])
        ],
    }
    return _canonical_sha256(snap)


def compute_character_snapshot_hash(char: CharacterRecord) -> str:
    """Compute canonical SHA-256 over the editable subset + version of a CharacterRecord."""
    snap = {
        "id": char.id,
        "version": int(char.version),
        "world_id": char.world_id,
        "default_starting_location_id": char.default_starting_location_id,
        "default_routine": char.default_routine.model_dump() if char.default_routine else None,
        "name": char.name,
        "tagline": char.tagline,
        "character_bio": char.character_bio,
        "species": char.species,
        "sex": char.sex,
        "pronouns": char.pronouns,
        "age": char.age,
        "build_and_height": char.build_and_height,
        "distinctive_features": list(char.distinctive_features),
        "posture": char.posture,
        "mannerisms": list(char.mannerisms),
        "visual_aesthetic": char.visual_aesthetic,
        "personality_traits": list(char.personality_traits),
        "core_persona": char.core_persona,
        "moral_code": list(char.moral_code),
        "quirks_flaws": list(char.quirks_flaws),
        "communication_style": list(char.communication_style),
        "initial_message": char.initial_message,
        "equipped": [it.model_dump() for it in char.equipped],
        "inventory": [it.model_dump() for it in char.inventory],
        "voice_anchors": [va.model_dump() for va in char.voice_anchors],
        "baseline_psyche": char.baseline_psyche.model_dump(),
        "memory_shards": [ms.model_dump() for ms in char.memory_shards],
        "tags": list(char.tags),
        "address_aliases": list(char.address_aliases),
        "creator": char.creator,
        "creator_notes": char.creator_notes,
    }
    return _canonical_sha256(snap)


def compute_persona_snapshot_hash(persona: PersonaRecord) -> str:
    """Compute canonical SHA-256 over the editable subset + updated_at of a PersonaRecord."""
    snap = {
        "id": persona.id,
        "updated_at": persona.updated_at,
        "name": persona.name,
        "tagline": persona.tagline,
        "species": persona.species,
        "age": persona.age,
        "age_is_secret": bool(persona.age_is_secret),
        "sex": persona.sex,
        "pronouns": persona.pronouns,
        "persona_bio": persona.persona_bio,
        "tags": list(persona.tags),
        "build_and_height": persona.build_and_height,
        "distinctive_features": list(persona.distinctive_features),
        "equipped": [it.model_dump() for it in persona.equipped],
        "inventory": [it.model_dump() for it in persona.inventory],
        "lore_entries": [le.model_dump() for le in persona.lore_entries],
    }
    return _canonical_sha256(snap)


def compute_note_snapshot_hash(note: UserNoteRecord) -> str:
    """Compute canonical SHA-256 over one UserNoteRecord."""
    snap = {
        "id": note.id,
        "updated_at": note.updated_at,
        "title": note.title,
        "content": note.content,
        "tags": list(note.tags),
        "is_starred": bool(note.is_starred),
    }
    return _canonical_sha256(snap)


def merge_inline_edited_value(change: WorkspaceGmChangeItem, edited_values: dict[str, Any]) -> Any:
    """Resolve effective `after` value for a change item, strictly gating user inline edits."""
    if change.change_id not in edited_values:
        return change.after
    if not change.editable_inline or change.op == "remove_item":
        raise ProposalValidationError(
            f"Field '{change.label}' cannot be inline-edited for this operation."
        )

    raw_edit = edited_values[change.change_id]
    vk = change.value_kind
    if vk in ("string", "multiline"):
        if raw_edit is None:
            if change.nullable:
                return None
            raise ProposalValidationError(f"Edited value for '{change.label}' must be text.")
        if not isinstance(raw_edit, str):
            raise ProposalValidationError(f"Edited value for '{change.label}' must be text.")
        if len(raw_edit) > MAX_INLINE_EDIT_CHARS:
            raise ProposalValidationError(
                f"Edited value for '{change.label}' exceeds {MAX_INLINE_EDIT_CHARS} characters."
            )
        cleaned_str = raw_edit.strip() if vk == "string" else raw_edit
        if vk == "string" and change.nullable and cleaned_str == "":
            return None
        if vk == "string" and change.allowed_values and cleaned_str not in change.allowed_values:
            raise ProposalValidationError(
                f"Edited value for '{change.label}' must be one of the allowed options."
            )
        return cleaned_str
    if vk == "number":
        if raw_edit is None:
            if change.nullable:
                return None
            raise ProposalValidationError(f"Edited value for '{change.label}' cannot be empty.")
        if isinstance(raw_edit, bool) or not isinstance(raw_edit, (int, float)):
            raise ProposalValidationError(f"Edited value for '{change.label}' must be a valid number.")
        num = float(raw_edit)
        if not math.isfinite(num):
            raise ProposalValidationError(f"Edited value for '{change.label}' must be a finite number.")
        if change.min_value is not None and num < float(change.min_value):
            raise ProposalValidationError(
                f"Edited value for '{change.label}' cannot be less than {change.min_value}."
            )
        if change.max_value is not None and num > float(change.max_value):
            raise ProposalValidationError(
                f"Edited value for '{change.label}' cannot exceed {change.max_value}."
            )
        if isinstance(raw_edit, int) and (
            isinstance(change.after, int) or isinstance(change.before, int)
        ):
            return raw_edit
        return int(num) if (num.is_integer() and isinstance(change.after, int)) else raw_edit
    if vk == "boolean":
        if not isinstance(raw_edit, bool):
            raise ProposalValidationError(f"Edited value for '{change.label}' must be a boolean.")
        return raw_edit
    if vk == "string_list":
        if not isinstance(raw_edit, list):
            raise ProposalValidationError(f"Edited value for '{change.label}' must be a list of strings.")
        cleaned: list[str] = []
        for item in raw_edit[:40]:
            if not isinstance(item, str):
                raise ProposalValidationError(f"List entries for '{change.label}' must be text.")
            s = item.strip()
            if s:
                if len(s) > 300:
                    raise ProposalValidationError(f"List entry in '{change.label}' is too long.")
                cleaned.append(s)
        return cleaned
    if vk == "object":
        if not isinstance(raw_edit, dict):
            raise ProposalValidationError(f"Edited value for '{change.label}' must be a structured object.")
        if change.after is None:
            return None
        base = dict(change.after) if isinstance(change.after, dict) else {}
        for k, v in raw_edit.items():
            if k not in ALLOWLISTED_OBJECT_INLINE_SUBFIELDS:
                continue
            if isinstance(v, str) and len(v) > MAX_INLINE_EDIT_CHARS:
                raise ProposalValidationError(
                    f"Edited subfield '{k}' on '{change.label}' exceeds {MAX_INLINE_EDIT_CHARS} characters."
                )
            base[k] = v
        return base
    return change.after
