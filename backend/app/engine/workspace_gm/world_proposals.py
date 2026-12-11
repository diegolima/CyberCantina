"""World sparse-patch proposal builder and atomic CoW applier for Workspace Neuromancer."""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import ValidationError

from app.db.repository import CantinaRepository
from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalNotFoundError,
    ProposalValidationError,
    compute_world_snapshot_hash,
    merge_inline_edited_value,
)
from app.schemas.auth import UserProfile
from app.schemas.character import sanitize_character_markup
from app.schemas.world import (
    LocationContainer,
    LocationNode,
    LoreNode,
    WorldGlobalRules,
    WorldRecord,
    WorldUpdatePayload,
)
from app.schemas.workspace_gm import (
    MAX_CHANGES_PER_PROPOSAL,
    WorkspaceGmChangeItem,
    WorkspaceGmProposal,
    WorkspaceGmSourceRef,
)

_GLOBAL_RULE_STRING_FIELDS: dict[str, tuple[str, str]] = {
    "global_rules.genre": ("Genre", "string"),
    "global_rules.tone": ("Narrative Tone", "multiline"),
    "global_rules.setting_overview": ("Setting Overview", "multiline"),
    "global_rules.tech_or_magic_rules": ("Tech / Magic Rules", "multiline"),
    "global_rules.starting_timestamp": ("Starting World Timestamp", "string"),
    "global_rules.remote_comms_medium": ("Remote Comms Medium", "string"),
}

_GLOBAL_RULE_BOOL_FIELDS: dict[str, str] = {
    "global_rules.describe_on_first_visit": "Describe First-Visit Scenes",
    "global_rules.auto_spawn_props_on_search_crit": "Auto-Spawn Props on Search Crit",
    "global_rules.auto_extract_party_routines": "Auto-Extract Party Routines",
    "global_rules.auto_extract_appointments": "Auto-Extract Appointments",
    "global_rules.remote_comms_enabled": "Remote Comms Enabled",
}

_LOCATION_SCALAR_FIELDS: dict[str, tuple[str, str]] = {
    "location.name": ("Location Name", "string"),
    "location.summary": ("Location Summary", "multiline"),
    "location.description": ("Location Description", "multiline"),
    "location.starting_message": ("Location Starting Scene", "multiline"),
}

_CONTAINER_SCALAR_FIELDS: dict[str, tuple[str, str]] = {
    "container.name": ("Container Name", "string"),
    "container.description": ("Container Description", "multiline"),
}

_WORLD_FORBIDDEN_FIELDS: frozenset[str] = frozenset(
    {
        "locations",
        "containers",
        "edges",
        "props",
        "media",
        "unsupported_fields",
        "seed_update",
        "location.ui_x",
        "location.ui_y",
        "location.container_id",
        "location.props",
        "location.edges",
        "container.parent_container_id",
        "container.depth",
        "container.ui_x",
        "container.ui_y",
        "container.ghost_coords",
    }
)


def _find_world_owned(repo: CantinaRepository, user: UserProfile, id_or_name: str) -> WorldRecord:
    q = id_or_name.strip()
    q_cf = q.casefold()
    worlds = repo.list_worlds(owner_id=user.id)
    match = next((w for w in worlds if w.id == q), None)
    if match is None:
        match = next((w for w in worlds if w.name.strip().casefold() == q_cf), None)
    if match is None:
        raise ProposalNotFoundError("World not found or not accessible.")
    try:
        full = repo.get_world(match.id, base_only=True, owner_id=user.id)
    except KeyError as exc:
        raise ProposalNotFoundError("World not found or not accessible.") from exc
    if full.pending_deletion:
        raise ProposalNotFoundError("World is archived and cannot be edited.")
    return full


def _lore_to_diff_dict(ln: LoreNode) -> dict[str, Any]:
    return {
        "id": ln.id,
        "title": ln.title,
        "category": ln.category,
        "content": ln.content,
        "entity_tags": list(ln.entity_tags),
        "event_timestamp": ln.event_timestamp,
    }


def _sanitize_lore_tags(raw_tags: Any) -> list[str]:
    if raw_tags is None:
        return []
    if not isinstance(raw_tags, list):
        raise ProposalValidationError("Lore entity_tags must be a list of strings.")
    return [
        t
        for t in (sanitize_character_markup(str(x), single_line=True).strip() for x in raw_tags[:30])
        if t
    ]


def _validate_lore_dict(
    raw: Any,
    *,
    world_id: str,
    location_id: str | None,
    container_id: str | None,
    existing: LoreNode | None = None,
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ProposalValidationError("Lore node payload must be a structured object.")
    merged = _lore_to_diff_dict(existing) if existing is not None else {}
    for key in ("title", "category", "content", "entity_tags", "event_timestamp"):
        if key in raw:
            merged[key] = raw[key]
    lore_id = existing.id if existing is not None else f"lore_{uuid.uuid4().hex[:10]}"
    title_clean = sanitize_character_markup(str(merged.get("title") or ""), single_line=True)
    content_clean = sanitize_character_markup(str(merged.get("content") or ""))
    tags_clean = _sanitize_lore_tags(merged.get("entity_tags"))
    raw_ts = merged.get("event_timestamp")
    ts_clean = (
        sanitize_character_markup(str(raw_ts), single_line=True).strip() or None
        if raw_ts is not None
        else None
    )
    try:
        validated = LoreNode(
            id=lore_id,
            world_id=world_id,
            location_id=location_id,
            container_id=container_id,
            title=title_clean,
            category=merged.get("category", "culture"),
            content=content_clean,
            entity_tags=tags_clean,
            event_timestamp=ts_clean,
        )
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError("Lore entry failed World lore scope/tag validation.") from exc
    return _lore_to_diff_dict(validated)


def _find_location(world: WorldRecord, loc_id: str | None) -> LocationNode:
    if not loc_id:
        raise ProposalValidationError("Location patch requires target location ID.")
    loc = next((x for x in world.locations if x.id == loc_id and not x.created_at_turn_id), None)
    if loc is None:
        raise ProposalNotFoundError("Target location was not found in this world.")
    return loc


def _find_level1_container(world: WorldRecord, cont_id: str | None) -> LocationContainer:
    if not cont_id:
        raise ProposalValidationError("Container patch requires target container ID.")
    cont = next((c for c in (world.containers or []) if c.id == cont_id), None)
    if cont is None:
        raise ProposalNotFoundError("Target container was not found in this world.")
    if int(cont.depth) != 1:
        raise ProposalValidationError(
            "Container edits and lore are only permitted on Level 1 (depth=1) containers."
        )
    return cont


def _build_world_lore_change(
    world: WorldRecord,
    *,
    field: str,
    op: str,
    value: Any,
    target_id: str | None,
    parent_id: str | None,
    rationale: str,
    change_id: str,
) -> WorkspaceGmChangeItem | None:
    if field == "lore_nodes":
        location_id, container_id, scope_label = None, None, "World Lore"
        lore_list = world.lore_nodes
    elif field == "location.lore_nodes":
        loc = _find_location(world, parent_id)
        location_id, container_id, scope_label = loc.id, None, f"Location ({loc.name}) Lore"
        lore_list = loc.lore_nodes
    else:
        cont = _find_level1_container(world, parent_id)
        if int(cont.depth) != 1:
            raise ProposalValidationError(
                "Lore nodes are only permitted on Level 1 (depth=1) containers."
            )
        location_id, container_id, scope_label = None, cont.id, f"Container ({cont.name}) Lore"
        lore_list = cont.lore_nodes

    if op == "add_item":
        after_dict = _validate_lore_dict(
            value, world_id=world.id, location_id=location_id, container_id=container_id
        )
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="add_item",
            label=f"Add {scope_label}: {after_dict['title']}",
            target_id=after_dict["id"],
            parent_id=parent_id,
            value_kind="object",
            before=None,
            after=after_dict,
            editable_inline=True,
            rationale=rationale,
        )

    existing = next((ln for ln in lore_list if ln.id == target_id), None)
    if existing is None:
        raise ProposalNotFoundError(f"Lore node '{target_id}' was not found in {scope_label}.")
    before_dict = _lore_to_diff_dict(existing)

    if op == "remove_item":
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="remove_item",
            label=f"Remove {scope_label}: {existing.title}",
            target_id=existing.id,
            parent_id=parent_id,
            value_kind="object",
            before=before_dict,
            after=None,
            editable_inline=False,
            rationale=rationale,
        )

    if op == "update_item":
        after_dict = _validate_lore_dict(
            value,
            world_id=world.id,
            location_id=location_id,
            container_id=container_id,
            existing=existing,
        )
        if after_dict == before_dict:
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="update_item",
            label=f"Update {scope_label}: {existing.title}",
            target_id=existing.id,
            parent_id=parent_id,
            value_kind="object",
            before=before_dict,
            after=after_dict,
            editable_inline=True,
            rationale=rationale,
        )

    raise ProposalValidationError(f"Unsupported operation '{op}' for {field}.")


def _build_world_location_change(
    world: WorldRecord,
    *,
    field: str,
    value: Any,
    target_id: str | None,
    rationale: str,
    change_id: str,
) -> WorkspaceGmChangeItem | None:
    loc = _find_location(world, target_id)
    if field == "location.environmental_tags":
        if not isinstance(value, list):
            raise ProposalValidationError("Location environmental_tags must be a list of strings.")
        clean_tags = [
            t
            for t in (sanitize_character_markup(str(x), single_line=True).strip() for x in value)
            if t
        ]
        if clean_tags == list(loc.environmental_tags):
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="set",
            label=f"{loc.name} — Environmental Tags",
            target_id=loc.id,
            value_kind="string_list",
            before=list(loc.environmental_tags),
            after=clean_tags,
            editable_inline=True,
            rationale=rationale,
        )
    label, vk = _LOCATION_SCALAR_FIELDS[field]
    subkey = field.split(".", 1)[1]
    before_val = str(getattr(loc, subkey, "") or "")
    clean = sanitize_character_markup(str(value or ""), single_line=(vk == "string"))
    if subkey == "name" and not clean.strip():
        raise ProposalValidationError("Location name cannot be empty.")
    if clean == before_val:
        return None
    return WorkspaceGmChangeItem(
        change_id=change_id,
        field_path=field,
        op="set",
        label=f"{loc.name} — {label}",
        target_id=loc.id,
        value_kind=vk,  # type: ignore[arg-type]
        before=before_val,
        after=clean.strip() if vk == "string" else clean,
        editable_inline=True,
        rationale=rationale,
    )


def _build_world_container_change(
    world: WorldRecord,
    *,
    field: str,
    value: Any,
    target_id: str | None,
    rationale: str,
    change_id: str,
) -> WorkspaceGmChangeItem | None:
    cont = _find_level1_container(world, target_id)
    if field == "container.environmental_tags":
        if not isinstance(value, list):
            raise ProposalValidationError("Container environmental_tags must be a list of strings.")
        clean_tags = [
            t
            for t in (sanitize_character_markup(str(x), single_line=True).strip() for x in value)
            if t
        ]
        if clean_tags == list(cont.environmental_tags):
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path=field,
            op="set",
            label=f"{cont.name} — Environmental Tags",
            target_id=cont.id,
            value_kind="string_list",
            before=list(cont.environmental_tags),
            after=clean_tags,
            editable_inline=True,
            rationale=rationale,
        )
    label, vk = _CONTAINER_SCALAR_FIELDS[field]
    subkey = field.split(".", 1)[1]
    before_val = str(getattr(cont, subkey, "") or "")
    clean = sanitize_character_markup(str(value or ""), single_line=(vk == "string"))
    if subkey == "name" and not clean.strip():
        raise ProposalValidationError("Container name cannot be empty.")
    if clean == before_val:
        return None
    return WorkspaceGmChangeItem(
        change_id=change_id,
        field_path=field,
        op="set",
        label=f"{cont.name} — {label}",
        target_id=cont.id,
        value_kind=vk,  # type: ignore[arg-type]
        before=before_val,
        after=clean.strip() if vk == "string" else clean,
        editable_inline=True,
        rationale=rationale,
    )


def _build_world_scalar_change(
    world: WorldRecord, *, field: str, value: Any, rationale: str, change_id: str
) -> WorkspaceGmChangeItem | None:
    if field == "name":
        clean = sanitize_character_markup(str(value or ""), single_line=True).strip()
        if not clean or len(clean) > 160:
            raise ProposalValidationError("World name must be between 1 and 160 characters.")
        if clean == world.name:
            return None
        return WorkspaceGmChangeItem(
            change_id=change_id,
            field_path="name",
            op="set",
            label="World Name",
            value_kind="string",
            before=world.name,
            after=clean,
            editable_inline=True,
            rationale=rationale,
        )
    if field in _GLOBAL_RULE_STRING_FIELDS:
        label, vk = _GLOBAL_RULE_STRING_FIELDS[field]
        subkey = field.split(".", 1)[1]
        before_val = str(getattr(world.global_rules, subkey, "") or "")
        clean = sanitize_character_markup(str(value or ""), single_line=(vk == "string"))
        if vk == "string":
            clean = clean.strip()
        if subkey == "remote_comms_medium":
            clean = clean[:60].strip()
        if subkey in ("genre", "setting_overview") and not clean:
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
    if not isinstance(value, bool):
        raise ProposalValidationError(f"'{field}' must be a boolean.")
    subkey = field.split(".", 1)[1]
    before_val = bool(getattr(world.global_rules, subkey, False))
    if value == before_val:
        return None
    return WorkspaceGmChangeItem(
        change_id=change_id,
        field_path=field,
        op="set",
        label=_GLOBAL_RULE_BOOL_FIELDS[field],
        value_kind="boolean",
        before=before_val,
        after=value,
        editable_inline=False,
        rationale=rationale,
    )


def _build_world_single_change(
    world: WorldRecord, patch: dict[str, Any], idx: int
) -> WorkspaceGmChangeItem | None:
    field = str(patch.get("field") or "").strip()
    op = str(patch.get("op") or "set").strip()
    value = patch.get("value")
    target_id = str(patch["target_id"]).strip() if patch.get("target_id") else None
    parent_id = str(patch["parent_id"]).strip() if patch.get("parent_id") else None
    rationale = str(patch.get("rationale") or "").strip()[:240]
    change_id = f"chg_{idx + 1:02d}"

    if field in _WORLD_FORBIDDEN_FIELDS:
        raise ProposalValidationError(
            f"Field '{field}' controls map topology, props, or media and is read-only."
        )
    if field in ("lore_nodes", "location.lore_nodes", "container.lore_nodes"):
        return _build_world_lore_change(
            world,
            field=field,
            op=op,
            value=value,
            target_id=target_id,
            parent_id=parent_id,
            rationale=rationale,
            change_id=change_id,
        )
    if op != "set":
        raise ProposalValidationError(f"Field '{field}' only supports 'set' operation.")
    if field == "name" or field in _GLOBAL_RULE_STRING_FIELDS or field in _GLOBAL_RULE_BOOL_FIELDS:
        return _build_world_scalar_change(
            world, field=field, value=value, rationale=rationale, change_id=change_id
        )
    if field in _LOCATION_SCALAR_FIELDS or field == "location.environmental_tags":
        return _build_world_location_change(
            world, field=field, value=value, target_id=target_id, rationale=rationale, change_id=change_id
        )
    if field in _CONTAINER_SCALAR_FIELDS or field == "container.environmental_tags":
        return _build_world_container_change(
            world, field=field, value=value, target_id=target_id, rationale=rationale, change_id=change_id
        )
    raise ProposalValidationError(f"Unsupported or read-only World field '{field}'.")


def build_world_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    *,
    id_or_name: str,
    summary: str,
    patches: list[dict[str, Any]],
) -> tuple[WorkspaceGmProposal, WorkspaceGmSourceRef]:
    """Validate World sparse patches and construct a batched checklist proposal."""
    if not patches:
        raise ProposalValidationError("At least one change patch is required.")
    if len(patches) > MAX_CHANGES_PER_PROPOSAL:
        raise ProposalValidationError(f"Too many patches (max {MAX_CHANGES_PER_PROPOSAL}).")

    world = _find_world_owned(repo, user, id_or_name)
    changes: list[WorkspaceGmChangeItem] = []
    for idx, patch in enumerate(patches):
        if not isinstance(patch, dict):
            raise ProposalValidationError("Each patch entry must be an object.")
        item = _build_world_single_change(world, patch, idx)
        if item is not None:
            changes.append(item)

    if not changes:
        raise ProposalValidationError("Proposed edits matched existing values (no changes needed).")

    campaigns_using = repo.count_campaigns_using_world(world.id)
    proposal = WorkspaceGmProposal(
        proposal_id=f"wprop_{uuid.uuid4().hex[:12]}",
        domain="asset",
        target_kind="world",
        operation="update",
        target_id=world.id,
        target_label=world.name,
        summary=(summary or f"Proposed updates to {world.name}").strip()[:500],
        will_fork_cow=campaigns_using > 0,
        campaigns_using=campaigns_using,
        base_snapshot_hash=compute_world_snapshot_hash(world),
        status="pending",
        changes=changes,
    )
    src = WorkspaceGmSourceRef(kind="world", id=world.id, label=world.name)
    return proposal, src


def _apply_lore_collection_edit(
    lore_list: list[LoreNode],
    *,
    world_id: str,
    location_id: str | None,
    container_id: str | None,
    chg: WorkspaceGmChangeItem,
    eff_after: Any,
) -> list[LoreNode]:
    out = [ln.model_copy(deep=True) for ln in lore_list]
    if chg.op == "remove_item":
        return [ln for ln in out if ln.id != chg.target_id]
    if chg.op == "add_item":
        if not isinstance(eff_after, dict):
            raise ProposalValidationError("Invalid lore node payload.")
        title_clean = sanitize_character_markup(str(eff_after.get("title") or ""), single_line=True)
        content_clean = sanitize_character_markup(str(eff_after.get("content") or ""))
        tags_clean = _sanitize_lore_tags(eff_after.get("entity_tags"))
        raw_ts = eff_after.get("event_timestamp")
        ts_clean = (
            sanitize_character_markup(str(raw_ts), single_line=True).strip() or None
            if raw_ts is not None
            else None
        )
        try:
            node = LoreNode(
                id=chg.target_id or f"lore_{uuid.uuid4().hex[:10]}",
                world_id=world_id,
                location_id=location_id,
                container_id=container_id,
                title=title_clean,
                category=eff_after.get("category", "culture"),
                content=content_clean,
                entity_tags=tags_clean,
                event_timestamp=ts_clean,
            )
        except (ValidationError, ValueError) as exc:
            raise ProposalValidationError("Edited lore entry failed validation.") from exc
        out.append(node)
        return out
    if chg.op == "update_item":
        idx = next((i for i, ln in enumerate(out) if ln.id == chg.target_id), None)
        if idx is None or not isinstance(eff_after, dict):
            raise ProposalConflictError("Target lore node no longer exists.")
        validated = _validate_lore_dict(
            eff_after,
            world_id=world_id,
            location_id=location_id,
            container_id=container_id,
            existing=out[idx],
        )
        out[idx] = LoreNode(
            id=out[idx].id,
            world_id=world_id,
            location_id=location_id,
            container_id=container_id,
            title=validated["title"],
            category=validated["category"],
            content=validated["content"],
            entity_tags=validated["entity_tags"],
            event_timestamp=validated["event_timestamp"],
        )
        return out
    return out


async def apply_world_proposal(
    repo: CantinaRepository,
    user: UserProfile,
    proposal: WorkspaceGmProposal,
    *,
    selected_items: list[WorkspaceGmChangeItem],
    edited_values: dict[str, Any],
) -> tuple[bool, str, dict[str, Any]]:
    """Verify optimistic concurrency and apply selected World changes via CoW-safe `aupdate_world`."""
    if not proposal.target_id:
        raise ProposalValidationError("Proposal is missing target World ID.")
    try:
        orig = repo.get_world(proposal.target_id, base_only=True, owner_id=user.id)
    except KeyError as exc:
        raise ProposalNotFoundError("World not found or not accessible.") from exc
    if orig.pending_deletion:
        raise ProposalConflictError(
            "This world was archived by a newer copy. Ask Neuromancer for an updated proposal."
        )
    if compute_world_snapshot_hash(orig) != proposal.base_snapshot_hash:
        raise ProposalConflictError(
            "This world changed after the proposal was generated. Ask Neuromancer for a fresh proposal."
        )

    name = orig.name
    rules_data = orig.global_rules.model_dump()
    world_lore = [ln.model_copy(deep=True) for ln in orig.lore_nodes]
    containers = [c.model_copy(deep=True) for c in (orig.containers or []) if not c.created_at_turn_id]
    locations = [loc.model_copy(deep=True) for loc in orig.locations if not loc.created_at_turn_id]
    edges = [e.model_copy(deep=True) for e in orig.edges if not e.created_at_turn_id]

    for chg in selected_items:
        eff_val = merge_inline_edited_value(chg, edited_values)
        fp = chg.field_path
        if fp == "name":
            clean = sanitize_character_markup(str(eff_val or ""), single_line=True).strip()
            if not clean:
                raise ProposalValidationError("World name cannot be empty.")
            name = clean
        elif fp.startswith("global_rules."):
            subkey = fp.split(".", 1)[1]
            if isinstance(eff_val, str):
                eff_val = sanitize_character_markup(
                    eff_val, single_line=(subkey in ("genre", "starting_timestamp"))
                )
                if subkey in ("genre", "setting_overview") and not eff_val.strip():
                    raise ProposalValidationError(f"{subkey} cannot be empty.")
            rules_data[subkey] = eff_val
        elif fp == "lore_nodes":
            world_lore = _apply_lore_collection_edit(
                world_lore,
                world_id=orig.id,
                location_id=None,
                container_id=None,
                chg=chg,
                eff_after=eff_val,
            )
        elif fp.startswith("location."):
            if fp == "location.lore_nodes":
                loc_obj = next((x for x in locations if x.id == chg.parent_id), None)
                if loc_obj is None:
                    raise ProposalConflictError("Target location no longer exists.")
                loc_obj.lore_nodes = _apply_lore_collection_edit(
                    loc_obj.lore_nodes,
                    world_id=orig.id,
                    location_id=loc_obj.id,
                    container_id=None,
                    chg=chg,
                    eff_after=eff_val,
                )
            else:
                loc_obj = next((x for x in locations if x.id == chg.target_id), None)
                if loc_obj is None:
                    raise ProposalConflictError("Target location no longer exists.")
                subkey = fp.split(".", 1)[1]
                if subkey == "environmental_tags":
                    loc_obj.environmental_tags = [
                        clean_t
                        for clean_t in (
                            sanitize_character_markup(str(t), single_line=True).strip()
                            for t in (eff_val or [])
                        )
                        if clean_t
                    ]
                else:
                    clean_s = sanitize_character_markup(
                        str(eff_val or ""), single_line=(subkey == "name")
                    )
                    if subkey == "name" and not clean_s.strip():
                        raise ProposalValidationError("Location name cannot be empty.")
                    setattr(loc_obj, subkey, clean_s.strip() if subkey == "name" else clean_s)
        elif fp.startswith("container."):
            if fp == "container.lore_nodes":
                cont_obj = next((c for c in containers if c.id == chg.parent_id), None)
                if cont_obj is None or int(cont_obj.depth) != 1:
                    raise ProposalConflictError("Target Level-1 container no longer exists.")
                cont_obj.lore_nodes = _apply_lore_collection_edit(
                    cont_obj.lore_nodes,
                    world_id=orig.id,
                    location_id=None,
                    container_id=cont_obj.id,
                    chg=chg,
                    eff_after=eff_val,
                )
            else:
                cont_obj = next((c for c in containers if c.id == chg.target_id), None)
                if cont_obj is None:
                    raise ProposalConflictError("Target container no longer exists.")
                subkey = fp.split(".", 1)[1]
                if subkey == "environmental_tags":
                    cont_obj.environmental_tags = [
                        clean_t
                        for clean_t in (
                            sanitize_character_markup(str(t), single_line=True).strip()
                            for t in (eff_val or [])
                        )
                        if clean_t
                    ]
                else:
                    clean_s = sanitize_character_markup(
                        str(eff_val or ""), single_line=(subkey == "name")
                    )
                    if subkey == "name" and not clean_s.strip():
                        raise ProposalValidationError("Container name cannot be empty.")
                    setattr(cont_obj, subkey, clean_s.strip() if subkey == "name" else clean_s)

    try:
        payload = WorldUpdatePayload(
            name=name,
            global_rules=WorldGlobalRules.model_validate(rules_data),
            containers=containers,
            locations=locations,
            edges=edges,
            lore_nodes=world_lore,
            unsupported_fields=dict(orig.unsupported_fields or {}),
        )
    except (ValidationError, ValueError) as exc:
        raise ProposalValidationError("Selected World updates failed World schema validation.") from exc

    updated = await repo.aupdate_world(orig.id, payload, owner_id=user.id)
    return (updated.id != orig.id, updated.id, updated.model_dump())
