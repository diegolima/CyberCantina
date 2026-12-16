"""Workspace Neuromancer world-bundled NPC creation proposal builder and atomic applier."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
import uuid

from pydantic import ValidationError

from app.db.repository import CantinaRepository
from app.engine.npc_draft_hydration import (
    TEMPERAMENT_ARCHETYPE_VALUES,
    coerce_memory_shards,
    coerce_voice_anchors,
    hydrate_quick_edit_world_cast_payload,
    normalize_compact_npc_fields,
)
from app.engine.workspace_gm.character_lookup import (
    list_owned_active_worlds_map,
    resolve_world_filter,
)
from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalNotFoundError,
    ProposalValidationError,
    compute_world_snapshot_hash,
    merge_inline_edited_value,
)
from app.schemas.affective import coerce_temperament_archetype
from app.schemas.auth import UserProfile
from app.schemas.character import coerce_item_list, normalize_address_aliases, sanitize_character_markup
from app.schemas.world import WorldRecord
from app.schemas.workspace_gm import (
    MAX_CHANGES_PER_PROPOSAL,
    WorkspaceGmChangeItem,
    WorkspaceGmProposal,
    WorkspaceGmSourceRef,
)

REQUIRED_CREATE_CAST_FIELDS: frozenset[str] = frozenset({"name", "tagline", "core_persona"})


def _resolve_base_world_location(
    world: WorldRecord,
    raw_loc: Any,
) -> tuple[str | None, str]:
    """Resolve an optional starting location ID or name against active base world locations."""
    if raw_loc is None:
        return None, ""
    q = str(raw_loc).strip()
    if not q:
        return None, ""
    base_locs = [loc for loc in world.locations if not loc.created_at_turn_id]
    for loc in base_locs:
        if loc.id == q:
            return loc.id, loc.name
    q_cf = q.casefold()
    for loc in base_locs:
        if loc.name.strip().casefold() == q_cf:
            return loc.id, loc.name
    substr = [loc for loc in base_locs if q_cf in loc.name.casefold()]
    if len(substr) == 1:
        return substr[0].id, substr[0].name
    raise ProposalValidationError(
        f"Starting location '{q}' was not found in World '{world.name}'."
    )


def _check_base_cast_duplicate_notice(
    repo: CantinaRepository,
    world_id: str,
    *,
    owner_id: str,
    name: str,
    aliases: list[str],
) -> str | None:
    candidate_keys = {name.strip().casefold()} | {a.strip().casefold() for a in aliases if a.strip()}
    for member in repo.list_world_cast(world_id, owner_id=owner_id):
        existing_keys = {member.name.strip().casefold()} | {
            a.strip().casefold() for a in (member.address_aliases or []) if a.strip()
        }
        if candidate_keys & existing_keys:
            return (
                f"Note: '{member.name}' already uses a matching name or alias in this world's cast."
            )
    return None


def _append_structured_create_items(
    *,
    add_fn: Any,
    next_id_fn: Any,
    compact: Any,
) -> None:
    """Append VoiceAnchor, MemoryShard, and equipped objects as individual `add_item` rows."""
    va_items = list(compact.voice_anchors)
    ms_items = list(compact.memory_shards)
    eq_items = list(compact.equipped)

    def _entry_rows(items: list[Any], fp: str, prefix: str, key_attr: str, why: str) -> list[WorkspaceGmChangeItem]:
        return [
            WorkspaceGmChangeItem(
                change_id=next_id_fn(),
                field_path=fp,
                op="add_item",
                label=f"{prefix} · {getattr(it, key_attr)}",
                value_kind="object",
                before=None,
                after=it.model_dump(),
                rationale=why,
            )
            for it in items
        ]

    ordered = (
        _entry_rows(va_items[:2], "voice_anchors", "Voice Anchor", "context", "Signature speech anchor.")
        + _entry_rows(ms_items[:2], "memory_shards", "Memory Shard", "title", "Backstory memory shard.")
        + _entry_rows(va_items[2:], "voice_anchors", "Voice Anchor", "context", "Signature speech anchor.")
        + _entry_rows(ms_items[2:], "memory_shards", "Memory Shard", "title", "Backstory memory shard.")
        + _entry_rows(eq_items, "equipped", "Equipped", "name", "Equipped personal gear.")
    )
    for item in ordered:
        if not add_fn(item):
            break


def _build_create_changes_list(
    *,
    compact: Any,
    world: WorldRecord,
    resolved_loc_id: str | None,
    resolved_loc_name: str,
) -> list[WorkspaceGmChangeItem]:
    """Build <= 15 change items with individual object items for voice_anchors/memory_shards/equipped."""
    changes: list[WorkspaceGmChangeItem] = []
    idx = 0

    def _next_id() -> str:
        nonlocal idx
        idx += 1
        return f"chg_{idx}"

    def _add(item: WorkspaceGmChangeItem) -> bool:
        if len(changes) >= MAX_CHANGES_PER_PROPOSAL:
            return False
        changes.append(item)
        return True

    _add(
        WorkspaceGmChangeItem(
            change_id=_next_id(),
            field_path="name",
            op="set",
            label="Character Name",
            value_kind="string",
            before=None,
            after=compact.name,
            rationale="Required cast member name.",
        )
    )
    _add(
        WorkspaceGmChangeItem(
            change_id=_next_id(),
            field_path="tagline",
            op="set",
            label="Tagline",
            value_kind="string",
            before=None,
            after=compact.tagline,
            rationale="Short identifying role/hook.",
        )
    )
    _add(
        WorkspaceGmChangeItem(
            change_id=_next_id(),
            field_path="core_persona",
            op="set",
            label="Core Persona",
            value_kind="multiline",
            before=None,
            after=compact.core_persona,
            rationale="Core personality and behavior profile.",
        )
    )

    if resolved_loc_id:
        base_loc_ids = [loc.id for loc in world.locations if not loc.created_at_turn_id]
        _add(
            WorkspaceGmChangeItem(
                change_id=_next_id(),
                field_path="default_starting_location_id",
                op="set",
                label="Starting Location",
                value_kind="string",
                before=None,
                after=resolved_loc_id,
                allowed_values=base_loc_ids,
                nullable=True,
                rationale=f"Place cast member at '{resolved_loc_name}'.",
            )
        )

    if compact.temperament_archetype and compact.temperament_archetype != "balanced":
        _add(
            WorkspaceGmChangeItem(
                change_id=_next_id(),
                field_path="temperament_archetype",
                op="set",
                label="CARE Temperament",
                value_kind="string",
                before=None,
                after=compact.temperament_archetype,
                allowed_values=list(TEMPERAMENT_ARCHETYPE_VALUES),
                rationale="Affective temperament archetype.",
            )
        )

    optional_scalars: list[tuple[str, str, str, str]] = [
        ("species", "Species", compact.species, "Character species."),
        ("pronouns", "Pronouns", compact.pronouns, "Character pronouns."),
        ("sex", "Sex / Presentation", compact.sex, "Character presentation."),
        ("age", "Age", compact.age, "Character age."),
    ]
    for fp, label, val, why in optional_scalars:
        if val and (fp != "species" or val != "Human"):
            _add(
                WorkspaceGmChangeItem(
                    change_id=_next_id(),
                    field_path=fp,
                    op="set",
                    label=label,
                    value_kind="string",
                    before=None,
                    after=val,
                    rationale=why,
                )
            )

    optional_lists: list[tuple[str, str, list[str], str]] = [
        ("address_aliases", "Address Aliases", list(compact.address_aliases), "Recognized aliases/titles."),
        ("personality_traits", "Personality Traits", list(compact.personality_traits), "Key traits."),
        ("communication_style", "Communication Style", list(compact.communication_style), "Speech patterns."),
        ("distinctive_features", "Distinctive Features", list(compact.distinctive_features), "Notable visual cues."),
    ]
    for fp, label, vals, why in optional_lists:
        if vals:
            _add(
                WorkspaceGmChangeItem(
                    change_id=_next_id(),
                    field_path=fp,
                    op="set",
                    label=label,
                    value_kind="string_list",
                    before=None,
                    after=vals,
                    rationale=why,
                )
            )

    _append_structured_create_items(add_fn=_add, next_id_fn=_next_id, compact=compact)
    return changes


def build_world_cast_create_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    *,
    world_id_or_name: str,
    summary: str,
    draft_args: Mapping[str, Any],
) -> tuple[WorkspaceGmProposal, WorkspaceGmSourceRef, str | None]:
    """Validate and stage a `world_bundled` cast creation proposal for an active owned World."""
    if not world_id_or_name.strip():
        raise ProposalValidationError("Specify the World ID or name where this cast member belongs.")
    worlds_by_id = list_owned_active_worlds_map(repo, user.id)
    world_summary = resolve_world_filter(worlds_by_id, world_id_or_name)
    if world_summary is None:
        raise ProposalNotFoundError(
            f"Owned active World '{world_id_or_name}' was not found."
        )
    world = repo.get_world(world_summary.id, owner_id=user.id, base_only=True)
    if getattr(world, "pending_deletion", False):
        raise ProposalConflictError("Archived Worlds cannot receive new cast members.")

    try:
        compact = normalize_compact_npc_fields(draft_args)
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError(
            "Character creation proposal requires non-empty name, tagline, and core_persona."
        ) from exc

    resolved_loc_id, resolved_loc_name = _resolve_base_world_location(
        world,
        draft_args.get("default_starting_location_id"),
    )
    dup_notice = _check_base_cast_duplicate_notice(
        repo,
        world.id,
        owner_id=user.id,
        name=compact.name,
        aliases=list(compact.address_aliases),
    )

    changes = _build_create_changes_list(
        compact=compact,
        world=world,
        resolved_loc_id=resolved_loc_id,
        resolved_loc_name=resolved_loc_name,
    )
    clean_summary = sanitize_character_markup(summary or "", single_line=True)[:420].strip()
    if not clean_summary:
        clean_summary = f"Create supporting cast member '{compact.name}' in {world.name}."
    if dup_notice:
        clean_summary = f"{clean_summary} ({dup_notice})"[:500]

    proposal = WorkspaceGmProposal(
        proposal_id=f"wprop_{uuid.uuid4().hex[:12]}",
        domain="asset",
        target_kind="character",
        operation="create",
        target_id=None,
        target_label=compact.name,
        target_scope="world_bundled",
        target_world_id=world.id,
        target_world_name=world.name,
        summary=clean_summary,
        will_fork_cow=False,
        campaigns_using=0,
        base_snapshot_hash=compute_world_snapshot_hash(world),
        status="pending",
        changes=changes,
    )
    src = WorkspaceGmSourceRef(kind="world", id=world.id, label=world.name)
    return proposal, src, dup_notice


async def apply_world_cast_create_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    proposal: WorkspaceGmProposal,
    *,
    selected_items: list[WorkspaceGmChangeItem],
    edited_values: dict[str, Any],
) -> tuple[bool, str, dict[str, Any]]:
    """Verify active parent world snapshot and create a base `world_bundled` NPC."""
    world_id = (proposal.target_world_id or "").strip()
    if not world_id:
        raise ProposalValidationError("World creation proposal is missing its target World ID.")
    try:
        world = repo.get_world(world_id, owner_id=user.id, base_only=True)
    except KeyError as exc:
        raise ProposalConflictError(
            "Target World no longer exists or has been CoW-replaced."
        ) from exc
    if getattr(world, "pending_deletion", False):
        raise ProposalConflictError(
            "Target World was archived or updated before this proposal was applied."
        )
    if (
        proposal.base_snapshot_hash
        and compute_world_snapshot_hash(world) != proposal.base_snapshot_hash
    ):
        raise ProposalConflictError(
            "Target World changed since this proposal was staged. Ask Neuromancer to refresh the proposal."
        )

    fields_dict: dict[str, Any] = {}
    voice_anchors_raw: list[Any] = []
    memory_shards_raw: list[Any] = []
    equipped_raw: list[Any] = []

    for chg in selected_items:
        eff_val = merge_inline_edited_value(chg, edited_values)
        fp = chg.field_path
        if fp == "voice_anchors":
            if eff_val is not None:
                voice_anchors_raw.append(eff_val)
        elif fp == "memory_shards":
            if eff_val is not None:
                memory_shards_raw.append(eff_val)
        elif fp == "equipped":
            if eff_val is not None:
                equipped_raw.append(eff_val)
        elif fp == "default_starting_location_id":
            fields_dict[fp] = eff_val
        elif fp == "temperament_archetype":
            fields_dict[fp] = coerce_temperament_archetype(eff_val)
        elif fp == "address_aliases":
            fields_dict[fp] = normalize_address_aliases(
                [str(x) for x in eff_val] if isinstance(eff_val, list) else []
            )
        elif fp in ("personality_traits", "communication_style", "distinctive_features"):
            fields_dict[fp] = [str(x) for x in eff_val] if isinstance(eff_val, list) else []
        else:
            fields_dict[fp] = eff_val

    for req_field in ("name", "tagline", "core_persona"):
        val = str(fields_dict.get(req_field) or "").strip()
        if not val:
            raise ProposalValidationError(
                f"Required creation field '{req_field}' must remain selected and non-empty."
            )

    resolved_loc_id, _ = _resolve_base_world_location(
        world, fields_dict.get("default_starting_location_id")
    )
    if voice_anchors_raw:
        fields_dict["voice_anchors"] = coerce_voice_anchors(voice_anchors_raw, max_items=3)
    if memory_shards_raw:
        fields_dict["memory_shards"] = coerce_memory_shards(memory_shards_raw, max_items=4)
    if equipped_raw:
        fields_dict["equipped"] = coerce_item_list(equipped_raw, strict_artifact_link=False)[:6]

    try:
        payload = hydrate_quick_edit_world_cast_payload(
            fields_dict,
            default_starting_location_id=resolved_loc_id,
        )
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError(
            "World cast creation fields failed validation."
        ) from exc

    created = await repo.acreate_world_bundled_character(
        world.id,
        payload,
        owner_id=user.id,
    )
    return (False, created.id, created.model_dump())
