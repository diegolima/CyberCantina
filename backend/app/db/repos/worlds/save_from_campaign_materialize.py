"""Pure materialization and base-world diff helpers for saving a campaign world."""

from __future__ import annotations

from dataclasses import dataclass
import sqlite3
from typing import Any

from app.db.repos.worlds.history_clock_filter import (
    filter_lore_nodes_for_save,
    is_history_lore_within_starting_clock,
)
from app.engine.movement import compute_non_secret_reachable_location_ids
from app.engine.spatial_access import resolve_effective_edge_blocked
from app.schemas.turn import CampaignRecord, TurnNodeRecord, WorldStateSnapshot
from app.schemas.world import (
    CampaignSaveWorldDelta,
    LocationContainer,
    LocationEdge,
    LocationNode,
    LocationProp,
    LoreNode,
    WorldGlobalRules,
    WorldRecord,
    is_edge_revealed,
    resolve_revealed_edge_pairs,
    sanitize_location_anchors,
    sanitize_world_unsupported_fields,
    validate_container_hierarchy_integrity,
    validate_world_reachability,
)

_CURATED_NON_SPOILER_VALIDATION_ERROR = (
    "Cannot save world: one or more locations are disconnected from the starting "
    "location or have an invalid container hierarchy. Enable GM Mode or inspect "
    "passages on the map to repair them."
)


@dataclass
class _CampaignBranchContext:
    campaign: CampaignRecord
    leaf_turn: TurnNodeRecord
    valid_turn_ids: set[str]
    base_world: WorldRecord
    branch_world: WorldRecord
    world_owner_id: str | None
    world_pending_deletion: bool
    world_seed_key: str | None


@dataclass
class _MaterializedWorldData:
    global_rules: WorldGlobalRules
    unsupported_fields: dict[str, Any]
    containers: list[LocationContainer]
    locations: list[LocationNode]
    edges: list[LocationEdge]
    world_lore: list[LoreNode]
    major_events_available: int
    major_events_included: int
    surviving_artifact_ids: set[str]
    surviving_artifact_titles: dict[str, str]
    validation_errors: list[str]


def _resolve_unique_world_copy_name(
    conn: sqlite3.Connection,
    owner_id: str | None,
    base_name: str,
) -> str:
    """Generate a unique '<Name> (Campaign Copy [N])' without importing seed_updates."""
    clean_base = (base_name or "World").strip() or "World"
    if owner_id is not None:
        rows = conn.execute(
            "SELECT name FROM worlds WHERE owner_id = ? AND pending_deletion = 0",
            (owner_id,),
        ).fetchall()
    else:
        rows = conn.execute("SELECT name FROM worlds WHERE pending_deletion = 0").fetchall()
    existing_lower = {str(r["name"] or "").strip().lower() for r in rows}

    candidate = f"{clean_base} (Campaign Copy)"
    if len(candidate) > 160:
        candidate = f"{clean_base[:142].rstrip()} (Campaign Copy)"
    if candidate.lower() not in existing_lower:
        return candidate
    idx = 2
    while True:
        suffix = f" (Campaign Copy {idx})"
        numbered = f"{clean_base[: 160 - len(suffix)].rstrip()}{suffix}"
        if numbered.lower() not in existing_lower:
            return numbered
        idx += 1


def _materialize_campaign_props_for_location(
    loc: LocationNode,
    leaf_snap: WorldStateSnapshot,
) -> list[LocationProp]:
    """Merge base/campaign props + GM spawned_props, restore claimed props, drop auto-spawned junk."""
    gm_spawned_by_id: dict[str, LocationProp] = {}
    for sp in leaf_snap.spawned_props or []:
        if sp.location_id != loc.id or sp.auto_spawned:
            continue
        gm_spawned_by_id[sp.id] = LocationProp(
            id=sp.id,
            name=sp.name,
            note=sp.note,
            directives=getattr(sp, "directives", "") or "",
            flags=list(sp.flags),
            lore_id=sp.lore_id,
            is_hidden=bool(sp.is_hidden),
            auto_spawned=False,
            unlocks_links=[
                ov.model_copy() for ov in (getattr(sp, "unlocks_links", None) or ())
            ],
        )

    merged: list[LocationProp] = []
    for base_prop in getattr(loc, "props", None) or []:
        gm_override = gm_spawned_by_id.pop(base_prop.id, None)
        merged.append(
            gm_override
            if gm_override is not None
            else base_prop.model_copy(update={"auto_spawned": False})
        )
    merged.extend(gm_spawned_by_id.values())
    return merged


def _sanitize_props_for_save(
    loc: LocationNode,
    leaf_snap: WorldStateSnapshot,
    lore_alias_map: dict[str, str],
    surviving_artifact_ids: set[str],
) -> list[LocationProp]:
    """Materialize location props and remap surviving artifact lore references."""
    sanitized: list[LocationProp] = []
    for prop in _materialize_campaign_props_for_location(loc, leaf_snap):
        mapped_lore_id: str | None = None
        if prop.lore_id:
            cand = lore_alias_map.get(prop.lore_id, prop.lore_id)
            if cand in surviving_artifact_ids:
                mapped_lore_id = cand
        next_flags = [f for f in prop.flags if f != "artifact"]
        if mapped_lore_id:
            next_flags.append("artifact")
        sanitized.append(
            prop.model_copy(
                update={
                    "lore_id": mapped_lore_id,
                    "flags": next_flags,
                    "auto_spawned": False,
                }
            )
        )
    return sanitized


def _strip_lore_provenance(
    lore: LoreNode,
    *,
    lore_id: str | None = None,
    category_override: str | None = None,
    force_non_major: bool = False,
) -> LoreNode:
    eff_cat = category_override or lore.category
    eff_major = (
        False
        if (force_non_major or lore.container_id is not None or eff_cat != "history")
        else bool(lore.is_major_event)
    )
    eff_ts = lore.event_timestamp if eff_cat == "history" else None
    return lore.model_copy(
        update={
            "id": lore_id or lore.id,
            "campaign_id": None,
            "created_at_turn_id": None,
            "origin_lore_id": None,
            "is_major_event": eff_major,
            "event_timestamp": eff_ts,
            "category": eff_cat,
        }
    )


def _materialize_world_lore(
    branch_world: WorldRecord,
    *,
    include_major_events: bool,
    next_timestamp: str,
    use_current_clock: bool,
    allow_future_history: bool,
) -> tuple[list[LoreNode], dict[str, str], int, int]:
    surviving_world_lore: list[LoreNode] = []
    used_lore_ids: set[str] = set()
    lore_alias_map: dict[str, str] = {}
    filtered_world_lore, major_avail, major_inc = filter_lore_nodes_for_save(
        branch_world.lore_nodes,
        include_major_events=include_major_events,
        target_starting_timestamp=next_timestamp,
        use_current_clock=use_current_clock,
        allow_future_history=allow_future_history,
    )
    for ln in filtered_world_lore:
        preferred_id = (
            ln.origin_lore_id
            if ln.origin_lore_id and ln.origin_lore_id not in used_lore_ids
            else ln.id
        )
        used_lore_ids.add(preferred_id)
        if ln.id != preferred_id:
            lore_alias_map[ln.id] = preferred_id
        surviving_world_lore.append(
            _strip_lore_provenance(
                ln,
                lore_id=preferred_id,
                category_override="history" if ln.is_major_event else None,
            )
        )
    return surviving_world_lore, lore_alias_map, major_avail, major_inc


def _materialize_locations_and_containers(
    branch_world: WorldRecord,
    leaf_snap: WorldStateSnapshot,
    *,
    lore_alias_map: dict[str, str],
    surviving_artifact_ids: set[str],
    include_major_events: bool,
    next_timestamp: str,
    use_current_clock: bool,
    allow_future_history: bool,
) -> tuple[list[LocationContainer], list[LocationNode], int, int]:
    clean_containers = [
        cont.model_copy(
            update={
                "created_at_turn_id": None,
                "lore_nodes": [
                    _strip_lore_provenance(cl, force_non_major=True)
                    for cl in (cont.lore_nodes or [])
                    if allow_future_history
                    or is_history_lore_within_starting_clock(
                        cl, next_timestamp, use_current_clock=use_current_clock
                    )
                ]
                if cont.depth == 1
                else [],
            }
        )
        for cont in branch_world.containers
    ]

    clean_locations: list[LocationNode] = []
    loc_major_avail = 0
    loc_major_inc = 0
    for loc in branch_world.locations:
        sanitized_props = _sanitize_props_for_save(
            loc, leaf_snap, lore_alias_map, surviving_artifact_ids
        )
        filtered_loc_lore, l_avail, l_inc = filter_lore_nodes_for_save(
            loc.lore_nodes or [],
            include_major_events=include_major_events,
            target_starting_timestamp=next_timestamp,
            use_current_clock=use_current_clock,
            allow_future_history=allow_future_history,
        )
        loc_major_avail += l_avail
        loc_major_inc += l_inc
        clean_locations.append(
            loc.model_copy(
                update={
                    "created_at_turn_id": None,
                    "superseded_at_turn_id": None,
                    "is_visited": False,
                    "lore_nodes": [
                        _strip_lore_provenance(
                            ll,
                            category_override="history" if ll.is_major_event else None,
                        )
                        for ll in filtered_loc_lore
                    ],
                    "props": sanitized_props,
                }
            )
        )
    return clean_containers, clean_locations, loc_major_avail, loc_major_inc


def _bake_branch_lock_overrides_for_save(
    clean_edges: list[LocationEdge],
    clean_locations: list[LocationNode],
    leaf_snap: WorldStateSnapshot,
    *,
    unlock_lore: bool,
) -> list[LocationEdge]:
    """Bake active `edge_block_overrides` onto materialized edges cleanly (spoiler-safe)."""
    overrides = leaf_snap.edge_block_overrides or {}
    if not overrides:
        return clean_edges
    allowed_bake_edge_ids: set[str] | None = None
    if not unlock_lore:
        rev_ids = set(leaf_snap.revealed_edge_ids or ())
        rev_pairs = resolve_revealed_edge_pairs(clean_edges, rev_ids)
        visited_locs = set(leaf_snap.visited_location_ids or ())
        starter_loc = next(
            (loc.id for loc in clean_locations if loc.is_starting_location),
            leaf_snap.active_location_id,
        )
        vis_loc_ids = compute_non_secret_reachable_location_ids(
            clean_locations,
            clean_edges,
            start_location_id=starter_loc,
            revealed_edge_ids=rev_ids,
            revealed_edge_pairs=rev_pairs,
            visited_location_ids=visited_locs,
            current_location_id=leaf_snap.active_location_id,
        )
        allowed_bake_edge_ids = {
            e.id
            for e in clean_edges
            if e.from_location_id in vis_loc_ids
            and e.to_location_id in vis_loc_ids
            and (
                not e.is_secret
                or is_edge_revealed(
                    e.id, e.from_location_id, e.to_location_id, rev_ids, rev_pairs
                )
            )
        }
    baked_edges: list[LocationEdge] = []
    for edge in clean_edges:
        if allowed_bake_edge_ids is None or edge.id in allowed_bake_edge_ids:
            eff = resolve_effective_edge_blocked(
                edge.from_location_id,
                edge.to_location_id,
                bool(edge.is_blocked),
                overrides,
            )
            if eff != bool(edge.is_blocked):
                baked_edges.append(edge.model_copy(update={"is_blocked": eff}))
                continue
        baked_edges.append(edge)
    return baked_edges


def build_materialized_world_data(
    ctx: _CampaignBranchContext,
    *,
    include_major_events: bool,
    use_current_clock: bool,
    allow_future_history: bool = False,
    bake_branch_lock_overrides: bool = False,
) -> _MaterializedWorldData:
    """Flatten active branch topology, lore, and props into clean base-world models."""
    branch_world = ctx.branch_world
    leaf_snap = ctx.leaf_turn.world_snapshot
    unlock_lore = bool(ctx.campaign.world_settings.unlock_lore)
    next_timestamp = ctx.base_world.global_rules.starting_timestamp
    if use_current_clock and (leaf_snap.world_timestamp or "").strip():
        next_timestamp = leaf_snap.world_timestamp.strip()

    surviving_world_lore, lore_alias_map, w_avail, w_inc = _materialize_world_lore(
        branch_world,
        include_major_events=include_major_events,
        next_timestamp=next_timestamp,
        use_current_clock=use_current_clock,
        allow_future_history=allow_future_history,
    )
    surviving_artifact_ids = {
        ln.id for ln in surviving_world_lore if ln.category == "artifact"
    }
    surviving_artifact_titles = {
        ln.id: ln.title for ln in surviving_world_lore if ln.category == "artifact"
    }

    clean_containers, clean_locations, l_avail, l_inc = _materialize_locations_and_containers(
        branch_world,
        leaf_snap,
        lore_alias_map=lore_alias_map,
        surviving_artifact_ids=surviving_artifact_ids,
        include_major_events=include_major_events,
        next_timestamp=next_timestamp,
        use_current_clock=use_current_clock,
        allow_future_history=allow_future_history,
    )

    clean_loc_ids = {loc.id for loc in clean_locations}
    clean_edges = [
        edge.model_copy(
            update={"created_at_turn_id": None, "superseded_at_turn_id": None}
        )
        for edge in branch_world.edges
        if edge.from_location_id in clean_loc_ids and edge.to_location_id in clean_loc_ids
    ]
    if bake_branch_lock_overrides:
        clean_edges = _bake_branch_lock_overrides_for_save(
            clean_edges,
            clean_locations,
            leaf_snap,
            unlock_lore=unlock_lore,
        )
    sanitize_location_anchors(clean_containers, clean_locations)

    global_rules = ctx.base_world.global_rules.model_copy(
        update={"starting_timestamp": next_timestamp}
    )
    unsupported_fields = sanitize_world_unsupported_fields(
        ctx.base_world.unsupported_fields,
        strict=True,
    )

    validation_errors: list[str] = []
    try:
        validate_container_hierarchy_integrity(
            world_id=ctx.base_world.id,
            containers=clean_containers,
            locations=clean_locations,
        )
        validate_world_reachability(locations=clean_locations, edges=clean_edges)
    except ValueError as exc:
        validation_errors.append(
            str(exc) if unlock_lore else _CURATED_NON_SPOILER_VALIDATION_ERROR
        )

    return _MaterializedWorldData(
        global_rules=global_rules,
        unsupported_fields=unsupported_fields,
        containers=clean_containers,
        locations=clean_locations,
        edges=clean_edges,
        world_lore=surviving_world_lore,
        major_events_available=w_avail + l_avail,
        major_events_included=w_inc + l_inc,
        surviving_artifact_ids=surviving_artifact_ids,
        surviving_artifact_titles=surviving_artifact_titles,
        validation_errors=validation_errors,
    )


def compute_base_world_delta(
    *,
    base_world: WorldRecord,
    leaf_snap: WorldStateSnapshot,
    unlock_lore: bool,
    vis_locs: list[LocationNode],
    vis_conts: list[LocationContainer],
    vis_edges: list[LocationEdge],
    vis_world_lore: list[LoreNode],
    vis_loc_lore_ids: set[str],
    vis_cont_lore_ids: set[str],
    vis_props_by_loc: dict[str, list[LocationProp]],
) -> CampaignSaveWorldDelta:
    """Compute spoiler-safe base-world diff metrics for Save World preview."""
    base_loc_ids = {loc.id for loc in base_world.locations}
    vis_loc_ids_set = {loc.id for loc in vis_locs}
    base_cont_ids = {c.id for c in base_world.containers}
    vis_cont_ids_set = {c.id for c in vis_conts}
    base_edge_keys = {(e.from_location_id, e.to_location_id, e.direction_label) for e in base_world.edges}
    vis_edge_keys = {(e.from_location_id, e.to_location_id, e.direction_label) for e in vis_edges}
    base_lore_ids = (
        {ln.id for ln in base_world.lore_nodes}
        | {ll.id for loc in base_world.locations for ll in loc.lore_nodes}
        | {cl.id for c in base_world.containers if c.depth == 1 for cl in c.lore_nodes}
    )
    vis_lore_ids = {ln.id for ln in vis_world_lore} | vis_loc_lore_ids | vis_cont_lore_ids

    def _prop_signature(p: LocationProp) -> tuple[Any, ...]:
        links = tuple(
            (ov.from_location_id, ov.to_location_id, bool(ov.bidirectional))
            for ov in (getattr(p, "unlocks_links", None) or [])
        )
        return (p.name, p.note, getattr(p, "directives", "") or "", list(p.flags), p.lore_id, bool(p.is_hidden), links)

    base_props_map = {
        p.id: _prop_signature(p)
        for loc in base_world.locations
        for p in loc.props
    }
    props_changed = sum(
        1
        for plist in vis_props_by_loc.values()
        for p in plist
        if p.id not in base_props_map or base_props_map[p.id] != _prop_signature(p)
    )

    if not unlock_lore:
        hidden_base_locs = {
            loc.id for loc in base_world.locations if loc.id not in vis_loc_ids_set
        }
        locations_removed = len(
            [
                loc
                for loc in base_world.locations
                if loc.id not in vis_loc_ids_set
                and loc.id in set(leaf_snap.visited_location_ids or [])
            ]
        )
        base_visible_edge_keys = {
            (e.from_location_id, e.to_location_id, e.direction_label)
            for e in base_world.edges
            if not e.is_secret
            and e.from_location_id not in hidden_base_locs
            and e.to_location_id not in hidden_base_locs
        }
        edges_removed = len(base_visible_edge_keys - vis_edge_keys)
        base_visible_lore_ids = (
            {ln.id for ln in base_world.lore_nodes}
            | {
                ll.id
                for loc in base_world.locations
                if loc.id in vis_loc_ids_set
                for ll in loc.lore_nodes
                if ll.category != "secret"
            }
            | {
                cl.id
                for c in base_world.containers
                if c.depth == 1 and c.id in vis_cont_ids_set
                for cl in c.lore_nodes
                if cl.category != "secret"
            }
        )
        lore_removed = len(base_visible_lore_ids - vis_lore_ids)
    else:
        locations_removed = len(base_loc_ids - vis_loc_ids_set)
        edges_removed = len(base_edge_keys - vis_edge_keys)
        lore_removed = len(base_lore_ids - vis_lore_ids)

    return CampaignSaveWorldDelta(
        locations_added=len(vis_loc_ids_set - base_loc_ids),
        locations_removed=locations_removed,
        containers_added=len(vis_cont_ids_set - base_cont_ids),
        edges_added=len(vis_edge_keys - base_edge_keys),
        edges_removed=edges_removed,
        lore_added=len(vis_lore_ids - base_lore_ids),
        lore_removed=lore_removed,
        props_added_or_edited=props_changed,
    )
