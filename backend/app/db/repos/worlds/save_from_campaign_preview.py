"""Preview, eligibility, and spoiler-safe projection helpers for saving a campaign world."""

from __future__ import annotations

from dataclasses import dataclass
import json
import sqlite3
from typing import Any

from app.db.repos.worlds.history_clock_filter import (
    compute_future_history_excluded_counts,
    filter_lore_nodes_for_save,
    is_campaign_created_lore,
    is_history_lore_within_starting_clock,
)
from app.engine.movement import compute_non_secret_reachable_location_ids
from app.schemas.character import coerce_item_list
from app.schemas.turn import CampaignRecord, TurnNodeRecord, WorldStateSnapshot
from app.schemas.world import (
    CampaignSaveWorldBrokenArtifactLink,
    CampaignSaveWorldCounts,
    CampaignSaveWorldDelta,
    CampaignSaveWorldDisabledReason,
    CampaignSaveWorldLinkedCharSummary,
    CampaignSaveWorldPreviewResponse,
    CampaignSaveWorldUpdateImpact,
    LocationContainer,
    LocationEdge,
    LocationNode,
    LocationProp,
    LoreNode,
    WorldGlobalRules,
    WorldRecord,
    is_edge_revealed,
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


class SaveWorldValidationError(ValueError):
    """Domain validation error carrying a safe user-facing HTTP detail message."""

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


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
            flags=list(sp.flags),
            lore_id=sp.lore_id,
            is_hidden=bool(sp.is_hidden),
            auto_spawned=False,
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


class WorldsSaveFromCampaignPreviewMixin:
    """Campaign-branch context loading, materialization, and spoiler-safe preview metrics."""

    def _resolve_campaign_branch_context(
        self,
        campaign_id: str,
        *,
        owner_id: str | None = None,
    ) -> _CampaignBranchContext:
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise SaveWorldValidationError("This campaign has no active turn to snapshot.")

        branch_turns = self.get_branch_turn_chain(campaign.active_leaf_turn_id)
        if not branch_turns:
            raise SaveWorldValidationError("This campaign has no active turn to snapshot.")
        valid_turn_ids = {t.id for t in branch_turns}
        leaf_turn = branch_turns[-1]

        base_world = self.get_world(campaign.world_id, base_only=True)
        branch_world = self.get_world(
            campaign.world_id,
            valid_turn_ids=valid_turn_ids,
            campaign_id=campaign.id,
        )

        conn = self._connect()
        try:
            w_row = conn.execute(
                "SELECT owner_id, pending_deletion, seed_key FROM worlds WHERE id = ?",
                (campaign.world_id,),
            ).fetchone()
            if not w_row:
                raise KeyError(f"World '{campaign.world_id}' not found")
            w_keys = w_row.keys()
            w_owner_id = w_row["owner_id"] if "owner_id" in w_keys else None
            w_pending = bool(w_row["pending_deletion"]) if "pending_deletion" in w_keys else False
            w_seed_key = w_row["seed_key"] if "seed_key" in w_keys else None
        finally:
            conn.close()

        return _CampaignBranchContext(
            campaign=campaign,
            leaf_turn=leaf_turn,
            valid_turn_ids=valid_turn_ids,
            base_world=base_world,
            branch_world=branch_world,
            world_owner_id=w_owner_id,
            world_pending_deletion=w_pending,
            world_seed_key=w_seed_key,
        )

    @staticmethod
    def _check_update_existing_eligibility(
        ctx: _CampaignBranchContext,
        owner_id: str | None,
    ) -> tuple[bool, CampaignSaveWorldDisabledReason | None]:
        if ctx.world_seed_key:
            return False, "seeded_world"
        if ctx.world_pending_deletion:
            return False, "frozen_cow"
        if owner_id is not None and ctx.world_owner_id != owner_id:
            return False, "not_owner"
        return True, None

    def _build_materialized_world_data(
        self,
        ctx: _CampaignBranchContext,
        *,
        include_major_events: bool,
        use_current_clock: bool,
        allow_future_history: bool = False,
    ) -> _MaterializedWorldData:
        """Flatten active branch topology, lore, and props into clean base-world models."""
        branch_world = ctx.branch_world
        leaf_snap = ctx.leaf_turn.world_snapshot
        unlock_lore = bool(ctx.campaign.world_settings.unlock_lore)
        next_timestamp = ctx.base_world.global_rules.starting_timestamp
        if use_current_clock and (leaf_snap.world_timestamp or "").strip():
            next_timestamp = leaf_snap.world_timestamp.strip()

        surviving_world_lore: list[LoreNode] = []
        used_lore_ids: set[str] = set()
        lore_alias_map: dict[str, str] = {}
        filtered_world_lore, w_avail, w_inc = filter_lore_nodes_for_save(
            branch_world.lore_nodes,
            include_major_events=include_major_events,
            target_starting_timestamp=next_timestamp,
            use_current_clock=use_current_clock,
            allow_future_history=allow_future_history,
        )
        major_events_available = w_avail
        major_events_included = w_inc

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

        surviving_artifact_ids = {
            ln.id for ln in surviving_world_lore if ln.category == "artifact"
        }
        surviving_artifact_titles = {
            ln.id: ln.title for ln in surviving_world_lore if ln.category == "artifact"
        }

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
        for loc in branch_world.locations:
            sanitized_props = _sanitize_props_for_save(loc, leaf_snap, lore_alias_map, surviving_artifact_ids)
            filtered_loc_lore, l_avail, l_inc = filter_lore_nodes_for_save(
                loc.lore_nodes or [],
                include_major_events=include_major_events,
                target_starting_timestamp=next_timestamp,
                use_current_clock=use_current_clock,
                allow_future_history=allow_future_history,
            )
            major_events_available += l_avail
            major_events_included += l_inc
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

        clean_loc_ids = {loc.id for loc in clean_locations}
        clean_edges = [
            edge.model_copy(
                update={"created_at_turn_id": None, "superseded_at_turn_id": None}
            )
            for edge in branch_world.edges
            if edge.from_location_id in clean_loc_ids and edge.to_location_id in clean_loc_ids
        ]
        sanitize_location_anchors(clean_containers, clean_locations)

        next_timestamp = ctx.base_world.global_rules.starting_timestamp
        if use_current_clock and (leaf_snap.world_timestamp or "").strip():
            next_timestamp = leaf_snap.world_timestamp.strip()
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
            major_events_available=major_events_available,
            major_events_included=major_events_included,
            surviving_artifact_ids=surviving_artifact_ids,
            surviving_artifact_titles=surviving_artifact_titles,
            validation_errors=validation_errors,
        )

    def _project_player_visible_preview(
        self,
        ctx: _CampaignBranchContext,
        materialized: _MaterializedWorldData,
    ) -> dict[str, Any]:
        """Project materialized graph to player-visible entities when GM Mode is off."""
        leaf_snap = ctx.leaf_turn.world_snapshot
        revealed_ids, revealed_pairs = self._resolve_revealed_edge_state(
            ctx.campaign.world_id,
            leaf_snap.revealed_edge_ids,
        )
        visited_locs = set(leaf_snap.visited_location_ids or [])
        visited_conts = set(leaf_snap.visited_container_ids or [])
        revealed_lore = set(leaf_snap.revealed_lore_ids or [])
        revealed_props = set(leaf_snap.revealed_prop_ids or [])

        starter_loc = next(
            (loc.id for loc in materialized.locations if loc.is_starting_location),
            leaf_snap.active_location_id,
        )
        reachable_loc_ids = compute_non_secret_reachable_location_ids(
            materialized.locations,
            materialized.edges,
            start_location_id=starter_loc,
            revealed_edge_ids=revealed_ids,
            revealed_edge_pairs=revealed_pairs,
            visited_location_ids=visited_locs,
            current_location_id=leaf_snap.active_location_id,
        )
        vis_locs = [loc for loc in materialized.locations if loc.id in reachable_loc_ids]

        cont_by_id = {c.id: c for c in materialized.containers}
        visible_cont_ids: set[str] = set(visited_conts) & set(cont_by_id.keys())
        for loc in vis_locs:
            curr = loc.container_id
            seen: set[str] = set()
            while curr and curr in cont_by_id and curr not in seen:
                seen.add(curr)
                visible_cont_ids.add(curr)
                curr = cont_by_id[curr].parent_container_id
        vis_conts = [c for c in materialized.containers if c.id in visible_cont_ids]
        vis_loc_ids = {loc.id for loc in vis_locs}
        vis_edges = [
            e
            for e in materialized.edges
            if e.from_location_id in vis_loc_ids
            and e.to_location_id in vis_loc_ids
            and (
                not e.is_secret
                or is_edge_revealed(
                    e.id, e.from_location_id, e.to_location_id, revealed_ids, revealed_pairs
                )
            )
        ]
        origin_by_lore_id: dict[str, str] = {}
        for bl in ctx.branch_world.locations:
            for ll in bl.lore_nodes:
                if ll.origin_lore_id:
                    origin_by_lore_id[ll.id] = ll.origin_lore_id
        for bc in ctx.branch_world.containers:
            if bc.depth == 1:
                for cl in bc.lore_nodes:
                    if cl.origin_lore_id:
                        origin_by_lore_id[cl.id] = cl.origin_lore_id

        vis_loc_lore_ids = {
            ll.id
            for loc in vis_locs
            for ll in loc.lore_nodes
            if ll.category != "secret"
            or ll.id in revealed_lore
            or origin_by_lore_id.get(ll.id) in revealed_lore
        }
        vis_cont_lore_ids = {
            cl.id
            for c in vis_conts
            if c.depth == 1
            for cl in c.lore_nodes
            if cl.category != "secret"
            or cl.id in revealed_lore
            or origin_by_lore_id.get(cl.id) in revealed_lore
        }
        vis_props_by_loc = {
            loc.id: [p for p in loc.props if not p.is_hidden or p.id in revealed_props]
            for loc in vis_locs
        }
        return {
            "vis_locs": vis_locs,
            "vis_conts": vis_conts,
            "vis_edges": vis_edges,
            "vis_world_lore": materialized.world_lore,
            "vis_loc_lore_ids": vis_loc_lore_ids,
            "vis_cont_lore_ids": vis_cont_lore_ids,
            "vis_props_by_loc": vis_props_by_loc,
        }

    def _compute_save_world_preview_metrics(
        self,
        ctx: _CampaignBranchContext,
        materialized: _MaterializedWorldData,
    ) -> tuple[CampaignSaveWorldCounts, CampaignSaveWorldDelta]:
        """Compute spoiler-safe counts and base-world diffs for the preview modal."""
        unlock_lore = bool(ctx.campaign.world_settings.unlock_lore)
        leaf_snap = ctx.leaf_turn.world_snapshot
        base_world = ctx.base_world

        if unlock_lore:
            vis_locs = materialized.locations
            vis_conts = materialized.containers
            vis_edges = materialized.edges
            vis_world_lore = materialized.world_lore
            vis_loc_lore_ids = {ll.id for loc in vis_locs for ll in loc.lore_nodes}
            vis_cont_lore_ids = {
                cl.id for c in vis_conts if c.depth == 1 for cl in c.lore_nodes
            }
            vis_props_by_loc = {loc.id: list(loc.props) for loc in vis_locs}
        else:
            proj = self._project_player_visible_preview(ctx, materialized)
            vis_locs = proj["vis_locs"]
            vis_conts = proj["vis_conts"]
            vis_edges = proj["vis_edges"]
            vis_world_lore = proj["vis_world_lore"]
            vis_loc_lore_ids = proj["vis_loc_lore_ids"]
            vis_cont_lore_ids = proj["vis_cont_lore_ids"]
            vis_props_by_loc = proj["vis_props_by_loc"]

        visible_loc_ids = {loc.id for loc in vis_locs}
        visible_cont_ids = {c.id for c in vis_conts}
        visible_history_scope_lore = [
            *ctx.branch_world.lore_nodes,
            *(
                ll
                for loc in ctx.branch_world.locations
                if loc.id in visible_loc_ids
                for ll in loc.lore_nodes
            ),
            *(
                cl
                for cont in ctx.branch_world.containers
                if cont.depth == 1 and cont.id in visible_cont_ids
                for cl in cont.lore_nodes
            ),
        ]
        visible_major_events_count = sum(
            1
            for ln in visible_history_scope_lore
            if ln.is_major_event and is_campaign_created_lore(ln)
        )
        future_history_counts = compute_future_history_excluded_counts(
            visible_history_scope_lore,
            base_starting_timestamp=base_world.global_rules.starting_timestamp,
            current_world_timestamp=(leaf_snap.world_timestamp or "").strip()
            or base_world.global_rules.starting_timestamp,
        )

        counts = CampaignSaveWorldCounts(
            locations=len(vis_locs),
            containers=len(vis_conts),
            edges=len(vis_edges),
            lore_nodes=len(vis_world_lore) + len(vis_loc_lore_ids) + len(vis_cont_lore_ids),
            props=sum(len(plist) for plist in vis_props_by_loc.values()),
            major_events=visible_major_events_count,
        )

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

        base_props_map = {
            p.id: (p.name, p.note, list(p.flags), p.lore_id, bool(p.is_hidden))
            for loc in base_world.locations
            for p in loc.props
        }
        props_changed = sum(
            1
            for plist in vis_props_by_loc.values()
            for p in plist
            if p.id not in base_props_map
            or base_props_map[p.id] != (p.name, p.note, list(p.flags), p.lore_id, bool(p.is_hidden))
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

        delta = CampaignSaveWorldDelta(
            locations_added=len(vis_loc_ids_set - base_loc_ids),
            locations_removed=locations_removed,
            containers_added=len(vis_cont_ids_set - base_cont_ids),
            edges_added=len(vis_edge_keys - base_edge_keys),
            edges_removed=edges_removed,
            lore_added=len(vis_lore_ids - base_lore_ids),
            lore_removed=lore_removed,
            props_added_or_edited=props_changed,
        )
        return counts, delta, future_history_counts

    def _compute_update_impact(
        self,
        conn: sqlite3.Connection,
        ctx: _CampaignBranchContext,
        materialized: _MaterializedWorldData,
    ) -> CampaignSaveWorldUpdateImpact:
        """Compute linked characters, other campaigns, and artifact unlinks for Update Existing."""
        source_world_id = ctx.campaign.world_id
        char_rows = conn.execute(
            """
            SELECT id, name, equipped_json, inventory_json
            FROM characters
            WHERE world_id = ? AND pending_deletion = 0
            ORDER BY name COLLATE NOCASE ASC
            """,
            (source_world_id,),
        ).fetchall()

        other_camp_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM campaigns WHERE world_id = ? AND id != ?",
            (source_world_id, ctx.campaign.id),
        ).fetchone()
        other_campaigns_count = int(other_camp_row["cnt"]) if other_camp_row else 0

        base_artifact_titles = {
            ln.id: ln.title for ln in ctx.base_world.lore_nodes if ln.category == "artifact"
        }
        linked_characters: list[CampaignSaveWorldLinkedCharSummary] = []
        broken_links: list[CampaignSaveWorldBrokenArtifactLink] = []

        for cr in char_rows:
            cid = str(cr["id"])
            cname = str(cr["name"])
            linked_characters.append(CampaignSaveWorldLinkedCharSummary(id=cid, name=cname))
            for raw_col in (cr["equipped_json"], cr["inventory_json"]):
                try:
                    items = coerce_item_list(json.loads(raw_col or "[]"))
                except Exception:
                    items = []
                for it in items:
                    if it.lore_id and it.lore_id not in materialized.surviving_artifact_ids:
                        broken_links.append(
                            CampaignSaveWorldBrokenArtifactLink(
                                character_id=cid,
                                character_name=cname,
                                item_name=it.name,
                                artifact_title=base_artifact_titles.get(
                                    it.lore_id, "Removed Artifact"
                                ),
                            )
                        )

        return CampaignSaveWorldUpdateImpact(
            linked_characters=linked_characters,
            other_campaigns_count=other_campaigns_count,
            broken_artifact_links=broken_links,
        )

    def get_campaign_save_world_preview(
        self,
        campaign_id: str,
        *,
        owner_id: str | None = None,
    ) -> CampaignSaveWorldPreviewResponse:
        """Build a spoiler-safe preview and eligibility report for saving a campaign world."""
        ctx = self._resolve_campaign_branch_context(campaign_id, owner_id=owner_id)
        materialized = self._build_materialized_world_data(
            ctx,
            include_major_events=False,
            use_current_clock=False,
            allow_future_history=False,
        )
        counts, delta, future_history_counts = self._compute_save_world_preview_metrics(ctx, materialized)
        can_update, disabled_reason = self._check_update_existing_eligibility(ctx, owner_id)

        conn = self._connect()
        try:
            suggested_name = _resolve_unique_world_copy_name(
                conn,
                owner_id if owner_id is not None else ctx.world_owner_id,
                ctx.base_world.name,
            )
            update_impact = (
                self._compute_update_impact(conn, ctx, materialized) if can_update else None
            )
        finally:
            conn.close()

        return CampaignSaveWorldPreviewResponse(
            campaign_id=ctx.campaign.id,
            source_world_id=ctx.base_world.id,
            source_world_name=ctx.base_world.name,
            suggested_copy_name=suggested_name,
            can_update_existing=can_update,
            update_disabled_reason=disabled_reason,
            current_world_timestamp=(ctx.leaf_turn.world_snapshot.world_timestamp or "").strip()
            or ctx.base_world.global_rules.starting_timestamp,
            base_starting_timestamp=ctx.base_world.global_rules.starting_timestamp,
            unlock_lore=bool(ctx.campaign.world_settings.unlock_lore),
            counts=counts,
            delta=delta,
            future_history_excluded_counts=future_history_counts,
            validation_errors=materialized.validation_errors,
            update_impact=update_impact,
        )
