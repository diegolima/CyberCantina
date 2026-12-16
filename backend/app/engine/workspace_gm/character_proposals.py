"""Character sparse-patch proposal builder and atomic CoW applier for Workspace Neuromancer."""

from __future__ import annotations

import math
import uuid
from typing import Any

from pydantic import ValidationError

from app.db.repository import CantinaRepository
from app.engine.workspace_gm.character_lookup import (
    AmbiguousCharacterLookupError,
    resolve_owned_character,
)
from app.engine.workspace_gm.character_proposal_collections import (
    apply_item_bucket_edit,
    apply_memory_shard_edit,
    apply_voice_anchor_slot_edit,
    build_collection_change,
)
from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalNotFoundError,
    ProposalValidationError,
    compute_character_snapshot_hash,
    merge_inline_edited_value,
)
from app.schemas.affective import TemperamentConfig, WorldviewProfile, coerce_temperament_archetype
from app.schemas.auth import UserProfile
from app.schemas.character import (
    CharacterObjective,
    CharacterRecord,
    CharacterUpdatePayload,
    normalize_address_aliases,
    sanitize_character_markup,
)
from app.schemas.workspace_gm import (
    MAX_CHANGES_PER_PROPOSAL,
    WorkspaceGmChangeItem,
    WorkspaceGmProposal,
    WorkspaceGmSourceRef,
)

_SCALAR_FIELDS: dict[str, tuple[str, str, bool]] = {
    "name": ("Character Name", "string", True),
    "tagline": ("Tagline", "string", True),
    "character_bio": ("Character Bio", "multiline", False),
    "species": ("Species", "string", True),
    "sex": ("Sex / Presentation", "string", False),
    "pronouns": ("Pronouns", "string", False),
    "age": ("Age", "string", False),
    "build_and_height": ("Height (Metric)", "string", False),
    "posture": ("Posture", "string", False),
    "visual_aesthetic": ("Visual Aesthetic", "string", False),
    "core_persona": ("Core Persona", "multiline", True),
    "initial_message": ("Starting Greeting / Scene", "multiline", False),
    "creator": ("Creator", "string", False),
    "creator_notes": ("Creator Notes", "multiline", False),
}

_LIST_FIELDS: dict[str, str] = {
    "distinctive_features": "Distinctive Features",
    "mannerisms": "Mannerisms",
    "personality_traits": "Personality Traits",
    "moral_code": "Moral Code",
    "quirks_flaws": "Quirks & Flaws",
    "communication_style": "Communication Style",
    "tags": "Tags",
    "address_aliases": "Address Aliases",
}

_FORBIDDEN_FIELDS: frozenset[str] = frozenset(
    {
        "portraits",
        "gallery",
        "world_id",
        "character_scope",
        "physical_appearance",
        "modifications",
        "unsupported_fields",
        "version",
        "pending_deletion",
    }
)


def _find_character_owned(
    repo: CantinaRepository,
    user: UserProfile,
    id_or_name: str,
    *,
    world_id: str | None = None,
) -> tuple[CharacterRecord, dict[str, Any]]:
    try:
        full, worlds_by_id = resolve_owned_character(
            repo,
            user.id,
            id_or_name,
            world_id=world_id,
            allow_substring=False,
        )
    except AmbiguousCharacterLookupError as exc:
        raise ProposalValidationError(exc.user_message) from exc
    if full is None:
        raise ProposalNotFoundError("Character not found or not accessible.")
    return full, worlds_by_id


def _parse_finite_float(raw: Any, default: float, label: str) -> float:
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise ProposalValidationError(f"{label} must be a finite number.")
    try:
        val = float(raw)
    except (TypeError, ValueError) as exc:
        raise ProposalValidationError(f"{label} must be a finite number.") from exc
    if not math.isfinite(val):
        raise ProposalValidationError(f"{label} must be a finite number.")
    return val


def _build_psyche_change(
    char: CharacterRecord, field: str, op: str, value: Any, rationale: str, change_id: str
) -> WorkspaceGmChangeItem | None:
    if op != "set":
        raise ProposalValidationError(f"Field '{field}' only supports 'set' operation.")
    bp = char.baseline_psyche
    if field == "baseline_psyche.mood":
        if not isinstance(value, dict):
            raise ProposalValidationError("baseline_psyche.mood must be an object with mood_label/valence/arousal.")
        before = {"mood_label": bp.mood_label, "valence": bp.valence, "arousal": bp.arousal}
        raw_val = value.get("valence", bp.valence) if "valence" in value else bp.valence
        raw_aro = value.get("arousal", bp.arousal) if "arousal" in value else bp.arousal
        if "valence" in value and value.get("valence") is None:
            raise ProposalValidationError("Mood valence cannot be null.")
        if "arousal" in value and value.get("arousal") is None:
            raise ProposalValidationError("Mood arousal cannot be null.")
        after = {
            "mood_label": sanitize_character_markup(
                str(value.get("mood_label", bp.mood_label)), single_line=True
            ).strip()
            or bp.mood_label,
            "valence": max(-1.0, min(1.0, _parse_finite_float(raw_val, bp.valence, "Mood valence"))),
            "arousal": max(0.0, min(1.0, _parse_finite_float(raw_aro, bp.arousal, "Mood arousal"))),
        }
        return (
            None
            if after == before
            else WorkspaceGmChangeItem(
                change_id=change_id,
                field_path=field,
                op="set",
                label="Baseline Mood (Label / Valence / Arousal)",
                value_kind="object",
                before=before,
                after=after,
                editable_inline=True,
                rationale=rationale,
            )
        )

    if field == "baseline_psyche.temperament":
        arch_raw = value.get("archetype") if isinstance(value, dict) else value
        arch = coerce_temperament_archetype(str(arch_raw or ""))
        if bp.temperament.archetype == arch:
            return None
        cfg = TemperamentConfig.model_validate(arch)
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="set",
            label="CARE Temperament Archetype",
            value_kind="string",
            before=bp.temperament.archetype,
            after=cfg.archetype,
            editable_inline=False,
            rationale=rationale,
        )

    if field == "baseline_psyche.initial_worldview":
        if not isinstance(value, dict):
            raise ProposalValidationError("baseline_psyche.initial_worldview must be an object.")
        before = bp.initial_worldview.model_dump()
        wv = WorldviewProfile.model_validate(
            {
                "benevolence": value.get("benevolence", bp.initial_worldview.benevolence),
                "belonging": value.get("belonging", bp.initial_worldview.belonging),
                "agency": value.get("agency", bp.initial_worldview.agency),
            }
        )
        after = wv.model_dump()
        return (
            None
            if after == before
            else WorkspaceGmChangeItem(
                change_id=change_id,
                field_path=field,
                op="set",
                label="Initial Worldview (Benevolence / Belonging / Agency)",
                value_kind="object",
                before=before,
                after=after,
                editable_inline=True,
                rationale=rationale,
            )
        )

    if field in ("baseline_psyche.core_drive", "baseline_psyche.core_fear", "baseline_psyche.default_want", "baseline_psyche.default_plan"):
        sub = field.split(".", 1)[1]
        before_s = str(getattr(bp, sub, "") or "")
        clean = sanitize_character_markup(str(value or ""), single_line=(sub != "default_plan"))
        if sub != "default_plan":
            clean = clean.strip()
        if not clean.strip():
            raise ProposalValidationError(f"'{sub}' cannot be empty.")
        if clean == before_s:
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="set",
            label=sub.replace("_", " ").title(),
            value_kind="multiline" if sub == "default_plan" else "string",
            before=before_s,
            after=clean,
            editable_inline=True,
            rationale=rationale,
        )

    if field == "baseline_psyche.default_objective":
        before_obj = bp.default_objective.model_dump() if bp.default_objective else None
        if value is None:
            if before_obj is None:
                return None
            return WorkspaceGmChangeItem(
                change_id=change_id,
                field_path=field,
                op="set",
                label="Starting Arc Objective",
                value_kind="object",
                before=before_obj,
                after=None,
                editable_inline=False,
                rationale=rationale,
            )
        obj = CharacterObjective.from_raw(value)
        if obj is None:
            raise ProposalValidationError("Objective requires a non-empty summary.")
        after_obj = obj.model_copy(update={"set_at_turn_depth": None}).model_dump()
        if after_obj == before_obj:
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="set",
            label="Starting Arc Objective",
            value_kind="object",
            before=before_obj,
            after=after_obj,
            editable_inline=True,
            rationale=rationale,
        )

    raise ProposalValidationError(f"Unsupported baseline_psyche field '{field}'.")


def _resolve_character_default_starting_location(
    repo: CantinaRepository,
    char: CharacterRecord,
    raw_value: Any,
    *,
    owner_id: str | None = None,
) -> tuple[str | None, str | None]:
    """Resolve and validate a character's default_starting_location_id against its linked world."""
    if raw_value is None:
        return None, None
    if isinstance(raw_value, dict):
        raw_value = raw_value.get("id") or raw_value.get("name")
        if raw_value is None:
            return None, None
    if not isinstance(raw_value, str):
        raise ProposalValidationError("Default starting location must be a location ID, name, or null.")
    query = raw_value.strip()
    if not query:
        return None, None
    if not char.world_id:
        raise ProposalValidationError(
            "Character must be linked to a Home World before setting a default starting location."
        )
    try:
        world = repo.get_world(char.world_id, base_only=True, owner_id=owner_id)
    except KeyError as exc:
        raise ProposalValidationError("Linked world could not be loaded.") from exc

    q_cf = query.casefold()
    matched = next(
        (loc for loc in world.locations if loc.id == query),
        None,
    ) or next(
        (loc for loc in world.locations if loc.name.strip().casefold() == q_cf),
        None,
    )
    if matched is None:
        raise ProposalValidationError(
            f"Location '{query}' was not found in world '{world.name}'."
        )
    if char.character_scope != "world_bundled":
        if matched.is_starting_location:
            raise ProposalValidationError(
                "Use null to follow the Player Starting Location, or choose a flagged Character Starting Location."
            )
        if not matched.is_character_starting_location:
            raise ProposalValidationError(
                f"Location '{matched.name}' is not flagged as a Character Starting Location in '{world.name}'."
            )
    return matched.id, matched.name


def _build_character_single_change(
    repo: CantinaRepository, char: CharacterRecord, patch: dict[str, Any], idx: int, *, owner_id: str | None = None
) -> WorkspaceGmChangeItem | None:
    field = str(patch.get("field") or "").strip()
    op = str(patch.get("op") or "set").strip()
    value = patch.get("value")
    target_id = str(patch["target_id"]).strip() if patch.get("target_id") else None
    rationale = str(patch.get("rationale") or "").strip()[:240]
    change_id = f"chg_{idx + 1:02d}"

    if field in _FORBIDDEN_FIELDS:
        raise ProposalValidationError(f"Field '{field}' is read-only and cannot be edited here.")
    if field.startswith("baseline_psyche."):
        return _build_psyche_change(char, field, op, value, rationale, change_id)
    if field in ("equipped", "inventory", "voice_anchors", "memory_shards"):
        return build_collection_change(
            repo,
            char,
            field=field,
            op=op,
            value=value,
            target_id=target_id,
            rationale=rationale,
            change_id=change_id,
        )
    if op != "set":
        raise ProposalValidationError(f"Field '{field}' only supports 'set' operation.")

    if field == "default_starting_location_id":
        after_id, after_name = _resolve_character_default_starting_location(
            repo, char, value, owner_id=owner_id
        )
        before_id = char.default_starting_location_id
        if after_id == before_id:
            return None
        before_obj: dict[str, str] | None = None
        if before_id:
            try:
                _, before_name = _resolve_character_default_starting_location(
                    repo, char, before_id, owner_id=owner_id
                )
                before_obj = {"id": before_id, "name": before_name or before_id}
            except ProposalValidationError:
                before_obj = {"id": before_id, "name": before_id}
        after_obj = {"id": after_id, "name": after_name or after_id} if after_id else None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path="default_starting_location_id",
            op="set",
            label="Default Starting Location",
            value_kind="object",
            before=before_obj,
            after=after_obj,
            editable_inline=False,
            nullable=True,
            rationale=rationale,
        )

    if field in _SCALAR_FIELDS:
        label, vk, non_empty = _SCALAR_FIELDS[field]
        before_val = str(getattr(char, field, "") or "")
        preserve_italics = field == "initial_message"
        clean = sanitize_character_markup(
            str(value or ""),
            single_line=(vk == "string"),
            preserve_italics=preserve_italics,
        )
        if vk == "string":
            clean = clean.strip()
        if non_empty and not clean.strip():
            raise ProposalValidationError(f"'{label}' cannot be empty.")
        if clean == before_val:
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="set",
            label=label,
            value_kind=vk,  # type: ignore[arg-type]
            before=before_val,
            after=clean,
            editable_inline=True,
            rationale=rationale,
        )

    if field in _LIST_FIELDS:
        if not isinstance(value, list):
            raise ProposalValidationError(f"'{field}' must be a list of strings.")
        before_list = list(getattr(char, field, []) or [])
        if field == "address_aliases":
            clean_list = normalize_address_aliases([str(x) for x in value])
        else:
            clean_list = [
                s
                for s in (sanitize_character_markup(str(x), single_line=True).strip() for x in value)
                if s
            ]
        if clean_list == before_list:
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="set",
            label=_LIST_FIELDS[field],
            value_kind="string_list",
            before=before_list,
            after=clean_list,
            editable_inline=True,
            rationale=rationale,
        )

    raise ProposalValidationError(f"Unsupported Character field '{field}'.")


def build_character_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    *,
    id_or_name: str,
    summary: str,
    patches: list[dict[str, Any]],
    world_id: str | None = None,
) -> tuple[WorkspaceGmProposal, WorkspaceGmSourceRef]:
    """Validate Character sparse patches and construct a batched checklist proposal."""
    if not patches:
        raise ProposalValidationError("At least one change patch is required.")
    if len(patches) > MAX_CHANGES_PER_PROPOSAL:
        raise ProposalValidationError(f"Too many patches (max {MAX_CHANGES_PER_PROPOSAL}).")

    char, worlds_by_id = _find_character_owned(repo, user, id_or_name, world_id=world_id)
    changes: list[WorkspaceGmChangeItem] = []
    for idx, patch in enumerate(patches):
        if not isinstance(patch, dict):
            raise ProposalValidationError("Each patch entry must be an object.")
        item = _build_character_single_change(repo, char, patch, idx, owner_id=user.id)
        if item is not None:
            changes.append(item)

    if not changes:
        raise ProposalValidationError("Proposed edits matched existing values (no changes needed).")

    campaigns_using = repo.count_campaigns_using_character(char.id)
    target_world = worlds_by_id.get(char.world_id) if char.world_id else None
    proposal = WorkspaceGmProposal(
        proposal_id=f"cprop_{uuid.uuid4().hex[:12]}",
        domain="asset",
        target_kind="character",
        operation="update",
        target_id=char.id,
        target_label=char.name,
        target_scope=char.character_scope,
        target_world_id=char.world_id if char.character_scope == "world_bundled" else None,
        target_world_name=(
            target_world.name
            if char.character_scope == "world_bundled" and target_world is not None
            else None
        ),
        summary=(summary or f"Proposed updates to {char.name}").strip()[:500],
        will_fork_cow=campaigns_using > 0,
        campaigns_using=campaigns_using,
        base_snapshot_hash=compute_character_snapshot_hash(char),
        base_version=int(char.version),
        status="pending",
        changes=changes,
    )
    src = WorkspaceGmSourceRef(kind="character", id=char.id, label=char.name)
    return proposal, src


async def apply_character_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    proposal: WorkspaceGmProposal,
    *,
    selected_items: list[WorkspaceGmChangeItem],
    edited_values: dict[str, Any],
) -> tuple[bool, str, dict[str, Any]]:
    """Verify optimistic concurrency and apply selected Character patches via CoW-safe `aupdate_character`."""
    if not proposal.target_id:
        raise ProposalValidationError("Proposal is missing target Character ID.")
    try:
        orig = repo.get_character(proposal.target_id, owner_id=user.id)
    except KeyError as exc:
        raise ProposalNotFoundError("Character not found or not accessible.") from exc
    if orig.pending_deletion:
        raise ProposalConflictError(
            "This character was archived by a newer copy. Ask Neuromancer for an updated proposal."
        )
    if orig.origin_campaign_id is not None:
        raise ProposalConflictError(
            "Campaign-created NPCs cannot be edited from Workspace Neuromancer."
        )
    if orig.character_scope == "world_bundled":
        if not orig.world_id:
            raise ProposalConflictError("This world-bundled character is missing its parent world.")
        try:
            parent_world = repo.get_world(orig.world_id, base_only=True, owner_id=user.id)
        except KeyError as exc:
            raise ProposalConflictError(
                "This character's parent world was archived or replaced. Ask Neuromancer for a fresh proposal."
            ) from exc
        if getattr(parent_world, "pending_deletion", False):
            raise ProposalConflictError(
                "This character's parent world was archived or replaced. Ask Neuromancer for a fresh proposal."
            )
    if (
        (proposal.base_version is not None and int(orig.version) != int(proposal.base_version))
        or compute_character_snapshot_hash(orig) != proposal.base_snapshot_hash
    ):
        raise ProposalConflictError(
            "This character changed after the proposal was generated. Ask Neuromancer for a fresh proposal."
        )

    data: dict[str, Any] = {
        "world_id": orig.world_id,
        "default_starting_location_id": orig.default_starting_location_id,
        "default_routine": orig.default_routine.model_dump() if orig.default_routine else None,
        "name": orig.name,
        "tagline": orig.tagline,
        "character_bio": orig.character_bio,
        "physical_appearance": orig.physical_appearance,
        "species": orig.species,
        "sex": orig.sex,
        "pronouns": orig.pronouns,
        "age": orig.age,
        "build_and_height": orig.build_and_height,
        "distinctive_features": list(orig.distinctive_features),
        "posture": orig.posture,
        "mannerisms": list(orig.mannerisms),
        "modifications": list(orig.modifications),
        "visual_aesthetic": orig.visual_aesthetic,
        "personality_traits": list(orig.personality_traits),
        "core_persona": orig.core_persona,
        "moral_code": list(orig.moral_code),
        "quirks_flaws": list(orig.quirks_flaws),
        "communication_style": list(orig.communication_style),
        "initial_message": orig.initial_message,
        "equipped": [it.model_dump() for it in orig.equipped],
        "inventory": [it.model_dump() for it in orig.inventory],
        "voice_anchors": [va.model_dump() for va in orig.voice_anchors],
        "baseline_psyche": orig.baseline_psyche.model_dump(),
        "memory_shards": [ms.model_dump() for ms in orig.memory_shards],
        "tags": list(orig.tags),
        "address_aliases": list(orig.address_aliases),
        "creator": orig.creator,
        "creator_notes": orig.creator_notes,
        "unsupported_fields": dict(orig.unsupported_fields or {}),
    }

    va_slots: list[tuple[int | None, dict[str, Any]]] = [
        (idx, va.model_dump()) for idx, va in enumerate(orig.voice_anchors)
    ]

    for chg in selected_items:
        eff_val = merge_inline_edited_value(chg, edited_values)
        fp = chg.field_path
        if fp == "default_starting_location_id":
            resolved_id, _ = _resolve_character_default_starting_location(
                repo, orig, eff_val, owner_id=user.id
            )
            data["default_starting_location_id"] = resolved_id
        elif fp in _SCALAR_FIELDS:
            clean = sanitize_character_markup(
                str(eff_val or ""),
                single_line=(_SCALAR_FIELDS[fp][1] == "string"),
                preserve_italics=(fp == "initial_message"),
            )
            if _SCALAR_FIELDS[fp][1] == "string":
                clean = clean.strip()
            if _SCALAR_FIELDS[fp][2] and not clean.strip():
                raise ProposalValidationError(f"{_SCALAR_FIELDS[fp][0]} cannot be empty.")
            data[fp] = clean
        elif fp in _LIST_FIELDS:
            if fp == "address_aliases":
                data[fp] = normalize_address_aliases([str(x) for x in (eff_val or [])])
            else:
                data[fp] = [
                    s
                    for s in (sanitize_character_markup(str(x), single_line=True).strip() for x in (eff_val or []))
                    if s
                ]
        elif fp.startswith("baseline_psyche."):
            _apply_psyche_field(data["baseline_psyche"], fp, eff_val)
        elif fp in ("equipped", "inventory"):
            apply_item_bucket_edit(repo, orig, data[fp], chg, eff_val)
        elif fp == "voice_anchors":
            apply_voice_anchor_slot_edit(va_slots, orig.voice_anchors, chg, eff_val)
        elif fp == "memory_shards":
            apply_memory_shard_edit(data["memory_shards"], chg, eff_val)

    data["voice_anchors"] = [entry for _, entry in va_slots]

    try:
        # Deliberately omit `portraits` and `gallery` so update_character preserves & CoW-reconciles them
        payload = CharacterUpdatePayload.model_validate(data)
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError("Selected Character updates failed schema validation.") from exc

    updated = await repo.aupdate_character(orig.id, payload, owner_id=user.id)
    return (updated.id != orig.id, updated.id, updated.model_dump())


def _apply_psyche_field(bp_dict: dict[str, Any], field: str, eff_val: Any) -> None:
    if field == "baseline_psyche.mood":
        if not isinstance(eff_val, dict):
            raise ProposalValidationError("Mood payload must be an object.")
        if "valence" in eff_val and eff_val.get("valence") is None:
            raise ProposalValidationError("Mood valence cannot be null.")
        if "arousal" in eff_val and eff_val.get("arousal") is None:
            raise ProposalValidationError("Mood arousal cannot be null.")
        bp_dict["mood_label"] = sanitize_character_markup(
            str(eff_val.get("mood_label") or bp_dict.get("mood_label") or ""), single_line=True
        ).strip()
        bp_dict["valence"] = max(
            -1.0,
            min(
                1.0,
                _parse_finite_float(
                    eff_val.get("valence", bp_dict.get("valence", 0.0)),
                    float(bp_dict.get("valence", 0.0)),
                    "Mood valence",
                ),
            ),
        )
        bp_dict["arousal"] = max(
            0.0,
            min(
                1.0,
                _parse_finite_float(
                    eff_val.get("arousal", bp_dict.get("arousal", 0.4)),
                    float(bp_dict.get("arousal", 0.4)),
                    "Mood arousal",
                ),
            ),
        )
    elif field == "baseline_psyche.temperament":
        bp_dict["temperament"] = TemperamentConfig.model_validate(eff_val).model_dump()
    elif field == "baseline_psyche.initial_worldview":
        if not isinstance(eff_val, dict):
            raise ProposalValidationError("Worldview payload must be an object.")
        bp_dict["initial_worldview"] = WorldviewProfile.model_validate(eff_val).model_dump()
    elif field == "baseline_psyche.default_objective":
        if eff_val is None:
            bp_dict["default_objective"] = None
        else:
            obj = CharacterObjective.from_raw(eff_val)
            if obj is None:
                raise ProposalValidationError("Objective requires a non-empty summary.")
            bp_dict["default_objective"] = obj.model_copy(update={"set_at_turn_depth": None}).model_dump()
    else:
        sub = field.split(".", 1)[1]
        clean = sanitize_character_markup(str(eff_val or ""), single_line=(sub != "default_plan"))
        if not clean.strip():
            raise ProposalValidationError(f"{sub} cannot be empty.")
        bp_dict[sub] = clean.strip() if sub != "default_plan" else clean
