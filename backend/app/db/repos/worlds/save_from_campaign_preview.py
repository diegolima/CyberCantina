"""Preview, eligibility, and spoiler-safe projection helpers for saving a campaign world."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.db.repos.worlds.cast_lifecycle import (
    count_active_bundled_cast_conn,
    count_active_campaign_created_cast_conn,
)
from app.db.repos.worlds.history_clock_filter import (
    compute_future_history_excluded_counts,
    is_campaign_created_lore,
)
from app.db.repos.worlds.save_from_campaign_materialize import (
    _CampaignBranchContext,
    _MaterializedWorldData,
    _materialize_campaign_props_for_location,
    _resolve_unique_world_copy_name,
    _sanitize_props_for_save,
    _strip_lore_provenance,
    build_materialized_world_data,
    compute_base_world_delta,
)
from app.engine.movement import compute_non_secret_reachable_location_ids
from app.engine.spatial_access import resolve_effective_edge_blocked
from app.errors import DomainBadRequestError
from app.schemas.character import coerce_item_list
from app.schemas.world import (
    CampaignSaveWorldBranchLockChange,
    CampaignSaveWorldBrokenArtifactLink,
    CampaignSaveWorldCounts,
    CampaignSaveWorldDelta,
    CampaignSaveWorldDisabledReason,
    CampaignSaveWorldLinkedCharSummary,
    CampaignSaveWorldPreviewResponse,
    CampaignSaveWorldUpdateImpact,
    is_edge_revealed,
)


class SaveWorldValidationError(DomainBadRequestError):
    """Domain validation error carrying a safe user-facing HTTP detail message."""

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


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
        bake_branch_lock_overrides: bool = False,
    ) -> _MaterializedWorldData:
        """Flatten active branch topology, lore, and props into clean base-world models."""
        return build_materialized_world_data(
            ctx,
            include_major_events=include_major_events,
            use_current_clock=use_current_clock,
            allow_future_history=allow_future_history,
            bake_branch_lock_overrides=bake_branch_lock_overrides,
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
    ) -> tuple[
        CampaignSaveWorldCounts,
        CampaignSaveWorldDelta,
        Any,
        list[CampaignSaveWorldBranchLockChange],
    ]:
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
        delta = compute_base_world_delta(
            base_world=base_world,
            leaf_snap=leaf_snap,
            unlock_lore=unlock_lore,
            vis_locs=vis_locs,
            vis_conts=vis_conts,
            vis_edges=vis_edges,
            vis_world_lore=vis_world_lore,
            vis_loc_lore_ids=vis_loc_lore_ids,
            vis_cont_lore_ids=vis_cont_lore_ids,
            vis_props_by_loc=vis_props_by_loc,
        )
        loc_names = {loc.id: loc.name for loc in vis_locs}
        overrides = leaf_snap.edge_block_overrides or {}
        branch_lock_changes: list[CampaignSaveWorldBranchLockChange] = []
        if overrides:
            for e in vis_edges:
                eff = resolve_effective_edge_blocked(
                    e.from_location_id,
                    e.to_location_id,
                    bool(e.is_blocked),
                    overrides,
                )
                if eff != bool(e.is_blocked):
                    branch_lock_changes.append(
                        CampaignSaveWorldBranchLockChange(
                            edge_id=e.id,
                            from_location_id=e.from_location_id,
                            to_location_id=e.to_location_id,
                            from_name=loc_names.get(e.from_location_id, e.from_location_id),
                            to_name=loc_names.get(e.to_location_id, e.to_location_id),
                            direction_label=e.direction_label,
                            base_is_blocked=bool(e.is_blocked),
                            effective_is_blocked=eff,
                        )
                    )
        return counts, delta, future_history_counts, branch_lock_changes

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
            SELECT id, name, character_scope, equipped_json, inventory_json
            FROM characters
            WHERE world_id = ? AND origin_campaign_id IS NULL AND pending_deletion = 0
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
            cr_keys = cr.keys()
            c_scope = str(cr["character_scope"]) if "character_scope" in cr_keys else "library"
            if c_scope != "world_bundled":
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
        counts, delta, future_history_counts, branch_lock_changes = self._compute_save_world_preview_metrics(
            ctx, materialized
        )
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
            bundled_cast_count = count_active_bundled_cast_conn(conn, ctx.base_world.id)
            campaign_created_cast_count = count_active_campaign_created_cast_conn(
                conn, ctx.campaign.id, ctx.leaf_turn.character_states.keys()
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
            bundled_cast_count=bundled_cast_count,
            campaign_created_cast_count=campaign_created_cast_count,
            branch_lock_override_count=len(branch_lock_changes),
            branch_lock_changes=branch_lock_changes,
        )


__all__ = [
    "SaveWorldValidationError",
    "WorldsSaveFromCampaignPreviewMixin",
    "_CampaignBranchContext",
    "_MaterializedWorldData",
    "_materialize_campaign_props_for_location",
    "_resolve_unique_world_copy_name",
    "_sanitize_props_for_save",
    "_strip_lore_provenance",
]
