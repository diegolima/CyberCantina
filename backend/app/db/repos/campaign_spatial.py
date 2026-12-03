"""Campaign location overrides, edges, spatial projections, and row mappers."""

from __future__ import annotations

from collections.abc import Iterable
import json
import sqlite3
import uuid
from typing import Any
from app.engine.movement import (
    build_movement_plan,
    compute_non_secret_reachable_location_ids,
    get_in_transit_character_ids,
    is_world_clock_parseable,
    reroute_movement_plan_after_relocation,
)
from app.engine.parties import (
    apply_party_disband,
    create_npc_only_party,
    find_member_party,
    resolve_character_location_override,
    resolve_location_override_movement,
)
from app.db.repos.base import (
    ForbiddenMovementPlanError,
    _dump_join_meta_json,
    _dump_movement_plan_json,
)
from app.schemas.character import CharacterObjective, CognitionBlock
from app.schemas.party import (
    USER_PARTY_MEMBER_ID,
    LocationOverrideMoveMode,
    MovementLinkOverride,
    MovementPlan,
    MovementPlanMode,
    RoutineEntry,
)
from app.schemas.physical import (
    PhysicalStance,
    normalize_physical_stance,
    resolve_post_turn_physical_state,
    sanitize_physical_context,
)
from app.schemas.turn import (
    CampaignStateBundle,
    ImprovisedLocationSpec,
    PostTurnStateDelta,
    PreTurnAnalysis,
    WorldStateSnapshot,
)
from app.db.repos.arrival_descriptions import build_first_visit_arrival_bundle
from app.schemas.world import (
    DEFAULT_EDGE_SPEED_MODIFIER,
    DEFAULT_EXTERIOR_DISTANCE_METERS,
    DEFAULT_FALLBACK_DISTANCE_METERS,
    DEFAULT_INTERIOR_DISTANCE_METERS,
    MAX_EDGE_DISTANCE_METERS,
    OPPOSITE_COMPASS,
    WALKING_METERS_PER_MINUTE,
    LocationContainer,
    LocationEdge,
    LocationNode,
    LoreNode,
    WorldRecord,
    canonical_edge_pair_key,
    is_edge_revealed,
    normalize_compass_direction,
    normalize_edge_distance_mode,
    normalize_edge_is_vertical,
    normalize_edge_obstacles,
    normalize_edge_speed_modifier,
    parse_ghost_coords_json,
    normalize_edge_travel_mode,
)
from app.db.repos.campaign_map_update import CampaignMapUpdateMixin
from app.db.repos.campaign_lore_items import CampaignLoreItemsMixin


class CampaignMapOpsMixin(CampaignMapUpdateMixin, CampaignLoreItemsMixin):
    """Campaign location overrides, edges, spatial projections, and row mappers."""

    def _resolve_revealed_edge_state(
        self,
        world_id: str,
        revealed_edge_ids: Iterable[str],
        *,
        conn: sqlite3.Connection | None = None,
    ) -> tuple[set[str], set[tuple[str, str]]]:
        """Resolve exact revealed edge IDs and canonical endpoint pairs across active & superseded rows."""
        id_set = {str(eid) for eid in (revealed_edge_ids or ()) if eid}
        if not id_set:
            return set(), set()

        own_conn = conn is None
        active_conn = self._connect() if own_conn else conn
        try:
            placeholders = ",".join("?" for _ in id_set)
            rows = active_conn.execute(
                f"""
                SELECT from_location_id, to_location_id
                FROM location_edges
                WHERE world_id = ? AND id IN ({placeholders})
                """,
                (world_id, *sorted(id_set)),
            ).fetchall()
            pairs = {
                canonical_edge_pair_key(r["from_location_id"], r["to_location_id"])
                for r in rows
            }
            return id_set, pairs
        finally:
            if own_conn:
                active_conn.close()

    @staticmethod
    def _remap_revealed_edge_ids_in_snapshot(
        conn: sqlite3.Connection,
        *,
        turn_id: str,
        world_id: str,
        remapped_edges: list[tuple[str, str]],
    ) -> None:
        """Preserve reveal state when CoW edge supersession replaces an already-revealed edge ID."""
        if not remapped_edges:
            return
        ws_row = conn.execute(
            "SELECT revealed_edge_ids_json FROM world_state_snapshots WHERE turn_id = ?",
            (turn_id,),
        ).fetchone()
        if not ws_row or not ws_row["revealed_edge_ids_json"]:
            return
        try:
            existing_ids = [
                str(eid)
                for eid in json.loads(ws_row["revealed_edge_ids_json"] or "[]")
                if eid
            ]
        except Exception:
            existing_ids = []
        if not existing_ids:
            return
        id_set = set(existing_ids)
        placeholders = ",".join("?" for _ in id_set)
        revealed_rows = conn.execute(
            f"""
            SELECT from_location_id, to_location_id
            FROM location_edges
            WHERE world_id = ? AND id IN ({placeholders})
            """,
            (world_id, *sorted(id_set)),
        ).fetchall()
        revealed_pairs = {
            canonical_edge_pair_key(r["from_location_id"], r["to_location_id"])
            for r in revealed_rows
        }

        new_ids_to_add: list[str] = []
        for old_eid, new_eid in remapped_edges:
            if old_eid in id_set:
                new_ids_to_add.append(new_eid)
                continue
            edge_row = conn.execute(
                "SELECT from_location_id, to_location_id FROM location_edges WHERE id = ?",
                (new_eid,),
            ).fetchone()
            if edge_row and (
                canonical_edge_pair_key(
                    edge_row["from_location_id"], edge_row["to_location_id"]
                )
                in revealed_pairs
            ):
                new_ids_to_add.append(new_eid)

        if not new_ids_to_add:
            return
        merged = list(dict.fromkeys([*existing_ids, *new_ids_to_add]))
        conn.execute(
            "UPDATE world_state_snapshots SET revealed_edge_ids_json = ? WHERE turn_id = ?",
            (json.dumps(merged), turn_id),
        )
    """Campaign location overrides, edges, spatial projections, and row mappers."""

    def _load_character_names(self, char_ids: list[str]) -> dict[str, str]:
        if not char_ids:
            return {}
        placeholders = ",".join("?" for _ in char_ids)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"SELECT id, name FROM characters WHERE id IN ({placeholders})",
                char_ids,
            ).fetchall()
            return {r["id"]: r["name"] for r in rows}
        finally:
            conn.close()

    def override_campaign_location(
        self,
        campaign_id: str,
        location_id: str,
        *,
        move_mode: LocationOverrideMoveMode = "party",
        accompanying_character_ids: list[str] | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Override the active player location on the current leaf turn with party-aware movement."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        target_loc = self.get_location(location_id)
        if target_loc.world_id != campaign.world_id:
            raise ValueError(
                f"Location '{location_id}' does not belong to world '{campaign.world_id}'"
            )

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        old_loc_id = leaf_turn.world_snapshot.active_location_id

        all_prev_states = dict(leaf_turn.character_states or {})
        if leaf_turn.character_state.character_id not in all_prev_states:
            all_prev_states[leaf_turn.character_state.character_id] = leaf_turn.character_state
        all_char_locations = {
            cid: st.current_location_id for cid, st in all_prev_states.items()
        }
        name_map = self._load_character_names(list(all_char_locations.keys()))

        branch_turns = self.get_branch_turn_chain(leaf_turn.id)
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(
            campaign.world_id, valid_turn_ids=valid_turn_ids, campaign_id=campaign.id
        )
        world_target = next((loc for loc in world.locations if loc.id == location_id), target_loc)

        new_flags: list[str] = [f"At {world_target.name}"]
        arrival_cards, arrival_media, merged_visited, merged_visited_containers = (
            build_first_visit_arrival_bundle(
                target_location=world_target,
                containers=world.containers,
                locations=world.locations,
                prev_visited_locations=leaf_turn.world_snapshot.visited_location_ids or [],
                prev_visited_containers=leaf_turn.world_snapshot.visited_container_ids or [],
                describe_on_first_visit=campaign.world_settings.describe_on_first_visit,
                emit_media=campaign.world_settings.describe_on_first_visit,
            )
        )

        arrival_turn_id = (
            f"turn_{uuid.uuid4().hex[:10]}" if (arrival_cards or arrival_media) else leaf_turn.id
        )
        updated_char_plans: dict[str, MovementPlan | None] = {}
        reconciled_parties, updated_char_locs, moving_npcs = resolve_location_override_movement(
            prior_parties=leaf_turn.world_snapshot.parties,
            old_loc_id=old_loc_id,
            target_loc_id=world_target.id,
            all_char_locations=all_char_locations,
            move_mode=move_mode,
            accompanying_character_ids=accompanying_character_ids,
            turn_id=arrival_turn_id,
            name_map=name_map,
            edges=world.edges,
            valid_location_ids={loc.id for loc in world.locations},
            prior_char_movement_plans={
                cid: st.movement_plan for cid, st in all_prev_states.items()
            },
            updated_char_plans_out=updated_char_plans,
            world_timestamp=leaf_turn.world_snapshot.world_timestamp,
        )

        if arrival_cards or arrival_media:
            def _moved_state(st):
                new_loc = updated_char_locs.get(st.character_id, st.current_location_id)
                next_plan = updated_char_plans.get(st.character_id, st.movement_plan)
                next_stance, next_ctx, _ = resolve_post_turn_physical_state(
                    st.physical_stance,
                    st.physical_context,
                    st.physical_stance,
                    st.physical_context,
                    location_changed=(new_loc != st.current_location_id),
                    time_elapsed_minutes=0,
                )
                return st.model_copy(
                    update={
                        "turn_id": arrival_turn_id,
                        "current_location_id": new_loc,
                        "movement_plan": next_plan,
                        "physical_stance": next_stance,
                        "physical_context": next_ctx,
                    }
                )

            primary_prev = (
                all_prev_states.get(campaign.character_id)
                or leaf_turn.character_state
            )
            moved_primary = _moved_state(primary_prev)
            moved_extras = [
                _moved_state(st)
                for cid, st in all_prev_states.items()
                if cid != moved_primary.character_id
            ]
            self.save_turn_node(
                turn_id=arrival_turn_id,
                campaign_id=campaign.id,
                parent_turn_id=leaf_turn.id,
                depth_index=leaf_turn.depth_index + 1,
                user_message="",
                actor_id="__arrival__",
                raw_prose="",
                cognition=CognitionBlock(skipped=True),
                pre_turn=PreTurnAnalysis(active_speaker_id="__arrival__", speaker_order=[]),
                world_snapshot=WorldStateSnapshot(
                    turn_id=arrival_turn_id,
                    world_timestamp=leaf_turn.world_snapshot.world_timestamp,
                    active_location_id=world_target.id,
                    scene_flags=new_flags,
                    campaign_elapsed_minutes=leaf_turn.world_snapshot.campaign_elapsed_minutes,
                    visited_location_ids=merged_visited,
                    visited_container_ids=merged_visited_containers,
                    parties=reconciled_parties,
                ),
                character_state=moved_primary,
                extra_character_states=moved_extras,
                recalled_items=[],
                post_turn=PostTurnStateDelta(
                    elapsed_minutes=0,
                    transition_type="move_existing",
                    target_location_id=world_target.id,
                    first_visit_cards=arrival_cards,
                    first_visit_media=arrival_media,
                ),
            )
            if world_target.id != old_loc_id:
                conn = self._connect()
                try:
                    pts_row = conn.execute(
                        "SELECT physical_stance, physical_context FROM persona_turn_states WHERE turn_id = ?",
                        (arrival_turn_id,),
                    ).fetchone()
                    if pts_row:
                        next_ps, next_pc, _ = resolve_post_turn_physical_state(
                            pts_row["physical_stance"],
                            pts_row["physical_context"],
                            pts_row["physical_stance"],
                            pts_row["physical_context"],
                            location_changed=True,
                            time_elapsed_minutes=0,
                        )
                        conn.execute(
                            "UPDATE persona_turn_states SET physical_stance = ?, physical_context = ? WHERE turn_id = ?",
                            (next_ps, next_pc, arrival_turn_id),
                        )
                        conn.commit()
                finally:
                    conn.close()
            return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE world_state_snapshots
                SET active_location_id = ?, scene_flags_json = ?,
                    visited_location_ids_json = ?, visited_container_ids_json = ?,
                    parties_json = ?
                WHERE turn_id = ?
                """,
                (
                    world_target.id,
                    json.dumps(new_flags),
                    json.dumps(merged_visited),
                    json.dumps(merged_visited_containers),
                    json.dumps([p.model_dump() for p in reconciled_parties]),
                    leaf_turn.id,
                ),
            )
            for cid in moving_npcs:
                prev_st = all_prev_states.get(cid)
                if prev_st is not None:
                    next_stance, next_ctx, _ = resolve_post_turn_physical_state(
                        prev_st.physical_stance,
                        prev_st.physical_context,
                        prev_st.physical_stance,
                        prev_st.physical_context,
                        location_changed=(world_target.id != prev_st.current_location_id),
                        time_elapsed_minutes=0,
                    )
                    conn.execute(
                        """
                        UPDATE character_states
                        SET current_location_id = ?, physical_stance = ?, physical_context = ?
                        WHERE turn_id = ? AND character_id = ?
                        """,
                        (world_target.id, next_stance, next_ctx, leaf_turn.id, cid),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE character_states
                        SET current_location_id = ?
                        WHERE turn_id = ? AND character_id = ?
                        """,
                        (world_target.id, leaf_turn.id, cid),
                    )
            for cid, next_plan in updated_char_plans.items():
                conn.execute(
                    """
                    UPDATE character_states
                    SET movement_plan_json = ?
                    WHERE turn_id = ? AND character_id = ?
                    """,
                    (_dump_movement_plan_json(next_plan), leaf_turn.id, cid),
                )
            if world_target.id != old_loc_id:
                pts_row = conn.execute(
                    "SELECT physical_stance, physical_context FROM persona_turn_states WHERE turn_id = ?",
                    (leaf_turn.id,),
                ).fetchone()
                if pts_row:
                    next_ps, next_pc, _ = resolve_post_turn_physical_state(
                        pts_row["physical_stance"],
                        pts_row["physical_context"],
                        pts_row["physical_stance"],
                        pts_row["physical_context"],
                        location_changed=True,
                        time_elapsed_minutes=0,
                    )
                    conn.execute(
                        "UPDATE persona_turn_states SET physical_stance = ?, physical_context = ? WHERE turn_id = ?",
                        (next_ps, next_pc, leaf_turn.id),
                    )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def override_character_location(
        self,
        campaign_id: str,
        character_id: str,
        location_id: str,
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Relocate a single campaign NPC in-place on the leaf turn without triggering arrival/visited side effects."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        target_loc = self.get_location(location_id)
        if target_loc.world_id != campaign.world_id:
            raise ValueError(
                f"Location '{location_id}' does not belong to world '{campaign.world_id}'"
            )

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        participant_set = set(leaf_turn.character_states.keys())
        if character_id not in participant_set:
            raise ValueError(
                f"Character '{character_id}' is not a participant on the active turn of campaign '{campaign_id}'."
            )

        all_char_locations = {
            cid: st.current_location_id for cid, st in leaf_turn.character_states.items()
        }
        name_map = self._load_character_names(list(participant_set))
        branch_turns = self.get_branch_turn_chain(leaf_turn.id)
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(
            campaign.world_id, valid_turn_ids=valid_turn_ids, campaign_id=campaign.id
        )
        valid_location_ids = {loc.id for loc in world.locations}
        split_transfers: dict[str, MovementPlan] = {}
        reconciled_parties = resolve_character_location_override(
            prior_parties=leaf_turn.world_snapshot.parties,
            character_id=character_id,
            target_location_id=target_loc.id,
            active_location_id=leaf_turn.world_snapshot.active_location_id,
            all_char_locations=all_char_locations,
            turn_id=leaf_turn.id,
            name_map=name_map,
            edges=world.edges,
            valid_location_ids=valid_location_ids,
            split_plan_transfers_out=split_transfers,
            world_timestamp=leaf_turn.world_snapshot.world_timestamp,
        )

        prev_st = leaf_turn.character_states.get(character_id)
        updated_char_plan: MovementPlan | None = None
        has_updated_char_plan = False
        reconciled_party_for_char = find_member_party(reconciled_parties, character_id)
        if prev_st is not None and prev_st.movement_plan is not None:
            if reconciled_party_for_char is not None and USER_PARTY_MEMBER_ID not in reconciled_party_for_char.member_ids:
                updated_char_plan = None
                has_updated_char_plan = True
            else:
                updated_char_plan = reroute_movement_plan_after_relocation(
                    prev_st.movement_plan,
                    target_loc.id,
                    world.edges,
                    valid_location_ids=valid_location_ids,
                    player_location_id=leaf_turn.world_snapshot.active_location_id,
                    force_resume=(
                        reconciled_party_for_char is None
                        and prev_st.movement_plan.status == "paused_in_player_party"
                    ),
                    world_timestamp=leaf_turn.world_snapshot.world_timestamp,
                )
                has_updated_char_plan = True
        conn = self._connect()
        try:
            if prev_st is not None:
                next_stance, next_ctx, _ = resolve_post_turn_physical_state(
                    prev_st.physical_stance,
                    prev_st.physical_context,
                    prev_st.physical_stance,
                    prev_st.physical_context,
                    location_changed=(target_loc.id != prev_st.current_location_id),
                    time_elapsed_minutes=0,
                )
                clear_join_arrival = bool(
                    prev_st.join_meta is not None
                    and prev_st.join_meta.arrival_cue_pending
                    and target_loc.id != prev_st.join_meta.join_location_id
                )
                next_join_meta_json = (
                    _dump_join_meta_json(prev_st.join_meta.without_pending_arrival_cue())
                    if clear_join_arrival and prev_st.join_meta is not None
                    else None
                )
                if has_updated_char_plan and clear_join_arrival:
                    conn.execute(
                        """
                        UPDATE character_states
                        SET current_location_id = ?, physical_stance = ?, physical_context = ?,
                            movement_plan_json = ?, join_meta_json = ?
                        WHERE turn_id = ? AND character_id = ?
                        """,
                        (
                            target_loc.id,
                            next_stance,
                            next_ctx,
                            _dump_movement_plan_json(updated_char_plan),
                            next_join_meta_json,
                            leaf_turn.id,
                            character_id,
                        ),
                    )
                elif has_updated_char_plan:
                    conn.execute(
                        """
                        UPDATE character_states
                        SET current_location_id = ?, physical_stance = ?, physical_context = ?,
                            movement_plan_json = ?
                        WHERE turn_id = ? AND character_id = ?
                        """,
                        (
                            target_loc.id,
                            next_stance,
                            next_ctx,
                            _dump_movement_plan_json(updated_char_plan),
                            leaf_turn.id,
                            character_id,
                        ),
                    )
                elif clear_join_arrival:
                    conn.execute(
                        """
                        UPDATE character_states
                        SET current_location_id = ?, physical_stance = ?, physical_context = ?,
                            join_meta_json = ?
                        WHERE turn_id = ? AND character_id = ?
                        """,
                        (
                            target_loc.id,
                            next_stance,
                            next_ctx,
                            next_join_meta_json,
                            leaf_turn.id,
                            character_id,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE character_states
                        SET current_location_id = ?, physical_stance = ?, physical_context = ?
                        WHERE turn_id = ? AND character_id = ?
                        """,
                        (target_loc.id, next_stance, next_ctx, leaf_turn.id, character_id),
                    )
            else:
                conn.execute(
                    """
                    UPDATE character_states
                    SET current_location_id = ?
                    WHERE turn_id = ? AND character_id = ?
                    """,
                    (target_loc.id, leaf_turn.id, character_id),
                )
            for rem_cid, rem_plan in split_transfers.items():
                conn.execute(
                    """
                    UPDATE character_states
                    SET movement_plan_json = ?
                    WHERE turn_id = ? AND character_id = ?
                    """,
                    (_dump_movement_plan_json(rem_plan), leaf_turn.id, rem_cid),
                )
            conn.execute(
                """
                UPDATE world_state_snapshots
                SET parties_json = ?
                WHERE turn_id = ?
                """,
                (
                    json.dumps([p.model_dump() for p in reconciled_parties]),
                    leaf_turn.id,
                ),
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def override_character_physical_state(
        self,
        campaign_id: str,
        character_id: str,
        *,
        physical_stance: PhysicalStance,
        physical_context: str = "",
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Override an NPC's physical stance & context in-place on the active leaf turn."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        participant_set = set(leaf_turn.character_states.keys())
        if character_id not in participant_set:
            raise ValueError(
                f"Character '{character_id}' is not a participant on the active turn of campaign '{campaign_id}'."
            )

        norm_stance = normalize_physical_stance(physical_stance)
        clean_ctx = sanitize_physical_context(physical_context)
        conn = self._connect()
        try:
            cur = conn.execute(
                """
                UPDATE character_states
                SET physical_stance = ?, physical_context = ?
                WHERE turn_id = ? AND character_id = ?
                """,
                (norm_stance, clean_ctx, leaf_turn.id, character_id),
            )
            if cur.rowcount == 0:
                raise ValueError(
                    f"No state snapshot found for character '{character_id}' on active turn."
                )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def override_character_objective(
        self,
        campaign_id: str,
        character_id: str,
        *,
        summary: str | None = None,
        deadline_cue: str | None = None,
        clear: bool = False,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Override or clear an NPC's active Arc Objective in-place on the active leaf turn."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        participant_set = set(leaf_turn.character_states.keys())
        if character_id not in participant_set:
            raise ValueError(
                f"Character '{character_id}' is not a participant on the active turn of campaign '{campaign_id}'."
            )

        existing_state = leaf_turn.character_states.get(character_id)
        if clear or not (summary and summary.strip()):
            serialized_obj: str | None = None
        else:
            existing_depth = (
                existing_state.arc_objective.set_at_turn_depth
                if existing_state and existing_state.arc_objective and existing_state.arc_objective.set_at_turn_depth is not None
                else leaf_turn.depth_index
            )
            new_obj = CharacterObjective(
                summary=summary.strip(),
                deadline_cue=deadline_cue.strip() if deadline_cue and deadline_cue.strip() else None,
                set_at_turn_depth=existing_depth,
            )
            serialized_obj = new_obj.model_dump_json()

        conn = self._connect()
        try:
            cur = conn.execute(
                """
                UPDATE character_states
                SET arc_objective_json = ?
                WHERE turn_id = ? AND character_id = ?
                """,
                (serialized_obj, leaf_turn.id, character_id),
            )
            if cur.rowcount == 0:
                raise ValueError(
                    f"No state snapshot found for character '{character_id}' on active turn."
                )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def override_player_physical_state(
        self,
        campaign_id: str,
        *,
        physical_stance: PhysicalStance,
        physical_context: str = "",
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Override the player's physical stance & context on the active leaf turn (works with or without Persona)."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        turn_id = campaign.active_leaf_turn_id
        norm_stance = normalize_physical_stance(physical_stance)
        clean_ctx = sanitize_physical_context(physical_context)
        default_eq = (
            json.dumps([it.model_dump() for it in campaign.persona_snapshot.equipped])
            if campaign.persona_snapshot is not None
            else "[]"
        )
        default_inv = (
            json.dumps([it.model_dump() for it in campaign.persona_snapshot.inventory])
            if campaign.persona_snapshot is not None
            else "[]"
        )

        conn = self._connect()
        try:
            existing = conn.execute(
                "SELECT equipped_json, inventory_json FROM persona_turn_states WHERE turn_id = ?",
                (turn_id,),
            ).fetchone()
            eq_json = existing["equipped_json"] if existing else default_eq
            inv_json = existing["inventory_json"] if existing else default_inv
            conn.execute(
                """
                INSERT INTO persona_turn_states (
                    turn_id, equipped_json, inventory_json, physical_stance, physical_context
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(turn_id) DO UPDATE SET
                    physical_stance = excluded.physical_stance,
                    physical_context = excluded.physical_context
                """,
                (turn_id, eq_json, inv_json, norm_stance, clean_ctx),
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def _resolve_player_reachable_ids(
        self,
        *,
        world: WorldRecord,
        leaf_turn: Any,
    ) -> set[str]:
        start_loc_id = next(
            (loc.id for loc in world.locations if loc.is_starting_location),
            world.locations[0].id if world.locations else leaf_turn.world_snapshot.active_location_id,
        )
        revealed_ids, revealed_pairs = self._resolve_revealed_edge_state(
            world.id,
            leaf_turn.world_snapshot.revealed_edge_ids,
        )
        return compute_non_secret_reachable_location_ids(
            world.locations,
            world.edges,
            start_location_id=start_loc_id,
            revealed_edge_ids=revealed_ids,
            revealed_edge_pairs=revealed_pairs,
            visited_location_ids=leaf_turn.world_snapshot.visited_location_ids or (),
            current_location_id=leaf_turn.world_snapshot.active_location_id,
        )

    def _validate_and_build_movement_plan(
        self,
        *,
        world: WorldRecord,
        leaf_turn: Any,
        unlock_lore: bool,
        unit_location_id: str,
        mode: MovementPlanMode = "manual",
        target_location_ids: list[str] = (),
        routine_entries: list[RoutineEntry] = (),
        loop: bool = False,
        dwell_minutes: int = 0,
        unit_speed_modifier: float = 1.0,
        known_secret_links: list[MovementLinkOverride] | None = None,
        bypass_blocked_links: list[MovementLinkOverride] | None = None,
    ) -> MovementPlan:
        valid_ids = {loc.id for loc in world.locations}
        k_links = list(known_secret_links or [])
        b_links = list(bypass_blocked_links or [])
        if not unlock_lore and k_links:
            raise ForbiddenMovementPlanError(
                "known_secret_links overrides require GM Mode (Unlock Lore)."
            )

        for ov in [*k_links, *b_links]:
            if ov.from_location_id not in valid_ids or ov.to_location_id not in valid_ids:
                raise ValueError("Movement link override references unknown location ID.")

        if mode == "routine":
            world_ts = leaf_turn.world_snapshot.world_timestamp
            if not is_world_clock_parseable(world_ts):
                raise ValueError(
                    "Clock-driven routines require a canonical YYYY-MM-DD HH:MM world clock."
                )
            parsed_entries = [
                e if isinstance(e, RoutineEntry) else RoutineEntry.model_validate(e)
                for e in (routine_entries or [])
            ]
            if not parsed_entries:
                raise ValueError("Daily routines require at least one scheduled stop.")
            for entry in parsed_entries:
                if entry.location_id not in valid_ids:
                    raise ValueError(
                        f"Unknown location '{entry.location_id}' for world '{world.id}'."
                    )
            if not unlock_lore:
                reachable = self._resolve_player_reachable_ids(
                    world=world,
                    leaf_turn=leaf_turn,
                )
                for entry in parsed_entries:
                    if entry.location_id not in reachable:
                        raise ForbiddenMovementPlanError(
                            f"Target location '{entry.location_id}' is gated behind an undiscovered secret passage."
                        )
                for ov in b_links:
                    if ov.from_location_id not in reachable or ov.to_location_id not in reachable:
                        raise ForbiddenMovementPlanError(
                            "bypass_blocked_links overrides cannot reference secret-gated locations in Player Mode."
                        )
            return build_movement_plan(
                current_location_id=unit_location_id,
                edges=world.edges,
                valid_location_ids=valid_ids,
                unit_speed_modifier=unit_speed_modifier,
                known_secret_links=k_links,
                bypass_blocked_links=b_links,
                player_location_id=leaf_turn.world_snapshot.active_location_id,
                mode="routine",
                routine_entries=parsed_entries,
                world_timestamp=world_ts,
            )

        collapsed: list[str] = []
        for raw in target_location_ids:
            cid = str(raw or "").strip()
            if cid and (not collapsed or collapsed[-1] != cid):
                collapsed.append(cid)
        if not collapsed:
            raise ValueError("Movement plan must include at least one target location ID.")

        for tid in collapsed:
            if tid not in valid_ids:
                raise ValueError(f"Unknown location '{tid}' for world '{world.id}'.")

        unique_targets = list(dict.fromkeys(collapsed))
        if loop and len(unique_targets) < 2:
            raise ValueError("Cyclic patrol loops require at least 2 distinct target locations.")

        if not unlock_lore:
            reachable = self._resolve_player_reachable_ids(
                world=world,
                leaf_turn=leaf_turn,
            )
            for tid in collapsed:
                if tid not in reachable:
                    raise ForbiddenMovementPlanError(
                        f"Target location '{tid}' is gated behind an undiscovered secret passage."
                    )
            for ov in b_links:
                if ov.from_location_id not in reachable or ov.to_location_id not in reachable:
                    raise ForbiddenMovementPlanError(
                        "bypass_blocked_links overrides cannot reference secret-gated locations in Player Mode."
                    )

        return build_movement_plan(
            current_location_id=unit_location_id,
            target_location_ids=collapsed,
            edges=world.edges,
            valid_location_ids=valid_ids,
            loop=loop,
            dwell_minutes=dwell_minutes,
            unit_speed_modifier=unit_speed_modifier,
            known_secret_links=k_links,
            bypass_blocked_links=b_links,
            player_location_id=leaf_turn.world_snapshot.active_location_id,
            mode="manual",
        )

    def create_npc_party(
        self,
        campaign_id: str,
        member_ids: list[str],
        *,
        name: str | None = None,
        shared_goal: str | None = None,
        movement_plan_spec: dict[str, Any] | None = None,
        inherit_leader_movement_plan: bool = False,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Create an NPC-only party in-place on the active leaf turn with optional movement plan."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        all_char_locations = {
            cid: st.current_location_id for cid, st in leaf_turn.character_states.items()
        }
        participant_ids = list(
            dict.fromkeys([campaign.character_id, *(campaign.participant_character_ids or []), *all_char_locations.keys()])
        )
        name_map = self._load_character_names(participant_ids)
        clean_member_ids = list(dict.fromkeys(str(m).strip() for m in member_ids if str(m).strip()))
        in_transit_ids = get_in_transit_character_ids(
            leaf_turn.world_snapshot.parties,
            leaf_turn.character_states,
        )
        for mid in clean_member_ids:
            if mid in in_transit_ids:
                label = name_map.get(mid, mid)
                raise ValueError(
                    f"{label} is currently in transit and cannot form a party until arriving."
                )

        preferred_leaders = (
            [
                cid
                for cid in clean_member_ids
                if (st := leaf_turn.character_states.get(cid)) is not None and st.movement_plan is not None
            ]
            if inherit_leader_movement_plan
            else []
        )
        updated_parties, created = create_npc_only_party(
            leaf_turn.world_snapshot.parties,
            member_ids=clean_member_ids,
            member_locations=all_char_locations,
            name=name,
            shared_goal=shared_goal,
            turn_id=leaf_turn.id,
            name_map=name_map,
            preferred_leader_ids=preferred_leaders,
        )

        branch_turns = self.get_branch_turn_chain(leaf_turn.id)
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(
            campaign.world_id, valid_turn_ids=valid_turn_ids, campaign_id=campaign.id
        )
        unlock_lore = bool(campaign.world_settings.unlock_lore)
        party_plan: MovementPlan | None = None
        if movement_plan_spec is not None and not movement_plan_spec.get("clear", False):
            raw_mode = movement_plan_spec.get("mode", "manual")
            eff_mode: MovementPlanMode = "routine" if raw_mode == "routine" else "manual"
            party_plan = self._validate_and_build_movement_plan(
                world=world,
                leaf_turn=leaf_turn,
                unlock_lore=unlock_lore,
                unit_location_id=created.location_id,
                mode=eff_mode,
                target_location_ids=list(movement_plan_spec.get("target_location_ids") or []),
                routine_entries=[
                    RoutineEntry.model_validate(x)
                    for x in (movement_plan_spec.get("routine_entries") or [])
                ],
                loop=bool(movement_plan_spec.get("loop", False)),
                dwell_minutes=int(movement_plan_spec.get("dwell_minutes", 0)),
                unit_speed_modifier=float(movement_plan_spec.get("unit_speed_modifier", 1.0)),
                known_secret_links=[
                    MovementLinkOverride.model_validate(x)
                    for x in (movement_plan_spec.get("known_secret_links") or [])
                ],
                bypass_blocked_links=[
                    MovementLinkOverride.model_validate(x)
                    for x in (movement_plan_spec.get("bypass_blocked_links") or [])
                ],
            )
        elif inherit_leader_movement_plan:
            leader_st = leaf_turn.character_states.get(created.leader_id)
            if leader_st is not None and leader_st.movement_plan is not None:
                raw_leader_plan = leader_st.movement_plan
                if not unlock_lore:
                    if raw_leader_plan.known_secret_links:
                        raise ForbiddenMovementPlanError(
                            "Cannot inherit a route with secret links in Player Mode."
                        )
                    reachable = self._resolve_player_reachable_ids(
                        world=world,
                        leaf_turn=leaf_turn,
                    )
                    routine_locs = (
                        [e.location_id for e in raw_leader_plan.routine_entries]
                        if raw_leader_plan.mode == "routine"
                        else []
                    )
                    if raw_leader_plan.mode == "routine" and raw_leader_plan.delayed_target_location_id:
                        routine_locs.append(raw_leader_plan.delayed_target_location_id)
                    if (
                        any(tid not in reachable for tid in raw_leader_plan.target_location_ids)
                        or any(tid not in reachable for tid in routine_locs)
                        or any(
                            ov.from_location_id not in reachable or ov.to_location_id not in reachable
                            for ov in raw_leader_plan.bypass_blocked_links
                        )
                    ):
                        raise ForbiddenMovementPlanError(
                            "Cannot inherit a route targeting secret-gated locations in Player Mode."
                        )
                party_plan = reroute_movement_plan_after_relocation(
                    raw_leader_plan,
                    created.location_id,
                    world.edges,
                    valid_location_ids={loc.id for loc in world.locations},
                    player_location_id=leaf_turn.world_snapshot.active_location_id,
                    force_resume=True,
                    world_timestamp=leaf_turn.world_snapshot.world_timestamp,
                )

        if party_plan is not None:
            updated_parties = [
                p.model_copy(update={"movement_plan": party_plan}) if p.id == created.id else p
                for p in updated_parties
            ]

        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE world_state_snapshots
                SET parties_json = ?
                WHERE turn_id = ?
                """,
                (json.dumps([p.model_dump() for p in updated_parties]), leaf_turn.id),
            )
            for mid in created.member_ids:
                conn.execute(
                    """
                    UPDATE character_states
                    SET movement_plan_json = NULL
                    WHERE turn_id = ? AND character_id = ?
                    """,
                    (leaf_turn.id, mid),
                )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def update_party_movement_plan(
        self,
        campaign_id: str,
        party_id: str,
        *,
        clear: bool = False,
        mode: MovementPlanMode = "manual",
        target_location_ids: list[str] | None = None,
        routine_entries: list[RoutineEntry] | None = None,
        loop: bool = False,
        dwell_minutes: int = 0,
        unit_speed_modifier: float = 1.0,
        known_secret_links: list[MovementLinkOverride] | None = None,
        bypass_blocked_links: list[MovementLinkOverride] | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Set, replace, or clear an off-screen NPC party's MovementPlan on the active leaf turn."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        target = next(
            (p for p in leaf_turn.world_snapshot.parties if p.id == party_id),
            None,
        )
        if target is None:
            raise KeyError(f"Party '{party_id}' not found on current turn")
        if USER_PARTY_MEMBER_ID in target.member_ids:
            raise ValueError("Cannot assign an autonomous off-screen movement plan to the player's party.")

        if clear:
            next_plan: MovementPlan | None = None
        else:
            branch_turns = self.get_branch_turn_chain(leaf_turn.id)
            valid_turn_ids = {t.id for t in branch_turns}
            world = self.get_world(
                campaign.world_id, valid_turn_ids=valid_turn_ids, campaign_id=campaign.id
            )
            next_plan = self._validate_and_build_movement_plan(
                world=world,
                leaf_turn=leaf_turn,
                unlock_lore=bool(campaign.world_settings.unlock_lore),
                unit_location_id=target.location_id,
                mode=mode,
                target_location_ids=list(target_location_ids or []),
                routine_entries=list(routine_entries or []),
                loop=loop,
                dwell_minutes=dwell_minutes,
                unit_speed_modifier=unit_speed_modifier,
                known_secret_links=known_secret_links,
                bypass_blocked_links=bypass_blocked_links,
            )

        updated_parties = [
            p.model_copy(update={"movement_plan": next_plan}) if p.id == party_id else p
            for p in leaf_turn.world_snapshot.parties
        ]
        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE world_state_snapshots
                SET parties_json = ?
                WHERE turn_id = ?
                """,
                (json.dumps([p.model_dump() for p in updated_parties]), leaf_turn.id),
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def update_character_movement_plan(
        self,
        campaign_id: str,
        character_id: str,
        *,
        clear: bool = False,
        mode: MovementPlanMode = "manual",
        target_location_ids: list[str] | None = None,
        routine_entries: list[RoutineEntry] | None = None,
        loop: bool = False,
        dwell_minutes: int = 0,
        unit_speed_modifier: float = 1.0,
        known_secret_links: list[MovementLinkOverride] | None = None,
        bypass_blocked_links: list[MovementLinkOverride] | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Set, replace, or clear a solo NPC's MovementPlan on the active leaf turn."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        st = leaf_turn.character_states.get(character_id)
        if st is None:
            raise KeyError(f"Character '{character_id}' not found on current turn")

        member_party = find_member_party(leaf_turn.world_snapshot.parties, character_id)
        if member_party is not None:
            raise ValueError(
                f"Character '{character_id}' currently belongs to a party; set the route on that party or relocate them solo first."
            )

        if clear:
            next_plan: MovementPlan | None = None
        else:
            branch_turns = self.get_branch_turn_chain(leaf_turn.id)
            valid_turn_ids = {t.id for t in branch_turns}
            world = self.get_world(
                campaign.world_id, valid_turn_ids=valid_turn_ids, campaign_id=campaign.id
            )
            next_plan = self._validate_and_build_movement_plan(
                world=world,
                leaf_turn=leaf_turn,
                unlock_lore=bool(campaign.world_settings.unlock_lore),
                unit_location_id=st.current_location_id,
                mode=mode,
                target_location_ids=list(target_location_ids or []),
                routine_entries=list(routine_entries or []),
                loop=loop,
                dwell_minutes=dwell_minutes,
                unit_speed_modifier=unit_speed_modifier,
                known_secret_links=known_secret_links,
                bypass_blocked_links=bypass_blocked_links,
            )

        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE character_states
                SET movement_plan_json = ?
                WHERE turn_id = ? AND character_id = ?
                """,
                (_dump_movement_plan_json(next_plan), leaf_turn.id, character_id),
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def disband_party(
        self,
        campaign_id: str,
        party_id: str,
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Disband an NPC-only party in-place on the active leaf turn (player parties must disband via turn)."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        target = next(
            (p for p in leaf_turn.world_snapshot.parties if p.id == party_id),
            None,
        )
        if target is None:
            raise KeyError(f"Party '{party_id}' not found on current turn")
        if USER_PARTY_MEMBER_ID in target.member_ids:
            raise ValueError(
                "Player parties must be disbanded in-character via /party disband or the turn stream."
            )

        updated_parties, _delta = apply_party_disband(
            leaf_turn.world_snapshot.parties, party_id
        )
        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE world_state_snapshots
                SET parties_json = ?
                WHERE turn_id = ?
                """,
                (json.dumps([p.model_dump() for p in updated_parties]), leaf_turn.id),
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def create_linked_location(
        self,
        campaign_id: str,
        *,
        from_location_id: str,
        name: str,
        description: str,
        environmental_tags: list[str],
        compass_direction: str,
        distance_meters: int | None = None,
        summary: str | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Manually create a new room linked to from_location_id, bound to the active leaf turn (branch-safe).

        Respects the 8-neighbor cap: if from_location_id is full, a directional Passage Hub is used.
        """
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")
        clean_name = name.strip()
        clean_desc = description.strip()
        if not clean_name:
            raise ValueError("Location name is required")
        if not clean_desc:
            raise ValueError("Sensory description is required")

        branch_turns = self.get_branch_turn_chain(campaign.active_leaf_turn_id)
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(campaign.world_id, valid_turn_ids=valid_turn_ids)
        if from_location_id not in {loc.id for loc in world.locations}:
            raise ValueError(
                f"Location '{from_location_id}' is not visible on the active timeline of this campaign"
            )

        cdir = normalize_compass_direction(compass_direction)
        from_loc = self.get_location(from_location_id)
        tags = [t.strip() for t in environmental_tags if t.strip()]
        default_meters = (
            DEFAULT_INTERIOR_DISTANCE_METERS
            if from_loc.container_id
            else DEFAULT_FALLBACK_DISTANCE_METERS
        )
        resolved_meters = (
            default_meters
            if distance_meters is None
            else max(1, min(MAX_EDGE_DISTANCE_METERS, int(distance_meters)))
        )
        spec = ImprovisedLocationSpec(
            name=clean_name,
            summary=(summary or clean_desc.split(".")[0].strip() or clean_name)[:200],
            description=clean_desc,
            environmental_tags=tags,
            entry_direction_label=f"Passage to {clean_name}",
            return_direction_label=f"Back to {from_loc.name}",
            compass_direction=cdir,
            distance_meters=resolved_meters,
        )
        self.add_improvised_location(
            world_id=campaign.world_id,
            from_location_id=from_location_id,
            created_at_turn_id=campaign.active_leaf_turn_id,
            spec=spec,
            valid_turn_ids=valid_turn_ids,
        )
        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def connect_campaign_locations(
        self,
        campaign_id: str,
        *,
        from_location_id: str,
        to_location_id: str,
        compass_direction: str = "N",
        distance_meters: int | None = None,
        direction_label: str | None = None,
        bidirectional: bool = True,
        speed_modifier: float = DEFAULT_EDGE_SPEED_MODIFIER,
        travel_mode: str | None = None,
        obstacles: list[str] | None = None,
        is_blocked: bool = False,
        is_secret: bool = False,
        distance_mode: str = "flexible",
        is_vertical: bool = False,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Connect two existing map locations on the campaign's active timeline."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")
        if is_secret:
            self._require_gm_lore_unlocked(campaign)

        if from_location_id == to_location_id:
            raise ValueError("Cannot connect a location to itself")

        cdir = normalize_compass_direction(compass_direction)

        branch_turns = self.get_branch_turn_chain(campaign.active_leaf_turn_id)
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(campaign.world_id, valid_turn_ids=valid_turn_ids)
        loc_ids = {loc.id for loc in world.locations}

        if from_location_id not in loc_ids:
            raise ValueError(
                f"Location '{from_location_id}' is not visible on the active timeline"
            )
        if to_location_id not in loc_ids:
            raise ValueError(
                f"Location '{to_location_id}' is not visible on the active timeline"
            )

        from_loc = next(loc for loc in world.locations if loc.id == from_location_id)
        to_loc = next(loc for loc in world.locations if loc.id == to_location_id)

        if distance_meters is None:
            if from_loc.container_id and from_loc.container_id == to_loc.container_id:
                resolved_meters = DEFAULT_INTERIOR_DISTANCE_METERS
            elif (
                from_loc.container_id != to_loc.container_id
                or from_loc.is_hub
                or to_loc.is_hub
            ):
                resolved_meters = DEFAULT_EXTERIOR_DISTANCE_METERS
            else:
                resolved_meters = DEFAULT_FALLBACK_DISTANCE_METERS
        else:
            resolved_meters = max(1, min(MAX_EDGE_DISTANCE_METERS, int(distance_meters)))

        # Check if an edge already exists from from_location_id to to_location_id
        for e in world.edges:
            if e.from_location_id == from_location_id and e.to_location_id == to_location_id:
                raise ValueError(
                    f"A passage already exists from '{from_loc.name}' to '{to_loc.name}'"
                )

        fwd_edge_id = f"edge_{uuid.uuid4().hex[:10]}"
        fwd_label = (
            direction_label.strip()
            if direction_label and direction_label.strip()
            else f"Passage to {to_loc.name}"
        )

        norm_speed = normalize_edge_speed_modifier(speed_modifier)
        norm_mode = normalize_edge_travel_mode(travel_mode)
        norm_obstacles_json = json.dumps(normalize_edge_obstacles(obstacles or []))
        blocked_int = 1 if is_blocked else 0
        secret_int = 1 if is_secret else 0
        norm_dist_mode = normalize_edge_distance_mode(distance_mode)
        vertical_int = 1 if normalize_edge_is_vertical(is_vertical) else 0

        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO location_edges (
                    id, world_id, from_location_id, to_location_id,
                    direction_label, compass_direction, distance_meters,
                    speed_modifier, travel_mode, obstacles_json,
                    is_blocked, is_secret, distance_mode, is_vertical, created_at_turn_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fwd_edge_id,
                    campaign.world_id,
                    from_location_id,
                    to_location_id,
                    fwd_label,
                    cdir,
                    resolved_meters,
                    norm_speed,
                    norm_mode,
                    norm_obstacles_json,
                    blocked_int,
                    secret_int,
                    norm_dist_mode,
                    vertical_int,
                    campaign.active_leaf_turn_id,
                ),
            )

            if bidirectional:
                has_rev = any(
                    e.from_location_id == to_location_id and e.to_location_id == from_location_id
                    for e in world.edges
                )
                if not has_rev:
                    rev_edge_id = f"edge_{uuid.uuid4().hex[:10]}"
                    rev_dir = OPPOSITE_COMPASS.get(cdir, "S")
                    conn.execute(
                        """
                        INSERT INTO location_edges (
                            id, world_id, from_location_id, to_location_id,
                            direction_label, compass_direction, distance_meters,
                            speed_modifier, travel_mode, obstacles_json,
                            is_blocked, is_secret, distance_mode, is_vertical, created_at_turn_id
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            rev_edge_id,
                            campaign.world_id,
                            to_location_id,
                            from_location_id,
                            f"Return passage to {from_loc.name}",
                            rev_dir,
                            resolved_meters,
                            norm_speed,
                            norm_mode,
                            norm_obstacles_json,
                            blocked_int,
                            secret_int,
                            norm_dist_mode,
                            vertical_int,
                            campaign.active_leaf_turn_id,
                        ),
                    )

            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def update_campaign_edge(
        self,
        campaign_id: str,
        *,
        edge_id: str,
        distance_meters: int | None = None,
        speed_modifier: float | None = None,
        travel_mode: str | None = None,
        travel_mode_provided: bool = False,
        obstacles: list[str] | None = None,
        is_blocked: bool | None = None,
        is_secret: bool | None = None,
        distance_mode: str | None = None,
        is_vertical: bool | None = None,
        direction_label: str | None = None,
        reciprocal_direction_label: str | None = None,
        update_reciprocal: bool = True,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Update properties of an existing link (and its reciprocal) branch-safely on the active timeline."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")
        leaf_turn_id = campaign.active_leaf_turn_id

        branch_turns = self.get_branch_turn_chain(leaf_turn_id)
        valid_turn_ids = {t.id for t in branch_turns}
        leaf_turn = branch_turns[-1]
        world = self.get_world(campaign.world_id, valid_turn_ids=valid_turn_ids)

        target_edge = next((e for e in world.edges if e.id == edge_id), None)
        if not target_edge:
            raise KeyError(f"Edge '{edge_id}' is not visible on the active timeline")

        gm_unlocked = bool(campaign.world_settings.unlock_lore)
        revealed_ids, revealed_pairs = self._resolve_revealed_edge_state(
            campaign.world_id,
            leaf_turn.world_snapshot.revealed_edge_ids,
        )
        if (
            target_edge.is_secret
            and not gm_unlocked
            and not is_edge_revealed(
                target_edge.id,
                target_edge.from_location_id,
                target_edge.to_location_id,
                revealed_ids,
                revealed_pairs,
            )
        ):
            raise KeyError(f"Edge '{edge_id}' is not visible on the active timeline")

        if is_secret is not None and bool(is_secret) != bool(target_edge.is_secret):
            self._require_gm_lore_unlocked(campaign)

        edges_to_update: list[LocationEdge] = [target_edge]
        if update_reciprocal:
            for e in world.edges:
                if (
                    e.from_location_id == target_edge.to_location_id
                    and e.to_location_id == target_edge.from_location_id
                    and e.id != target_edge.id
                ):
                    edges_to_update.append(e)

        conn = self._connect()
        try:
            remapped_edges: list[tuple[str, str]] = []
            for edge in edges_to_update:
                is_primary = edge.id == target_edge.id
                next_dist = (
                    max(1, min(MAX_EDGE_DISTANCE_METERS, int(distance_meters)))
                    if distance_meters is not None
                    else edge.distance_meters
                )
                next_speed = (
                    normalize_edge_speed_modifier(speed_modifier)
                    if speed_modifier is not None
                    else edge.speed_modifier
                )
                next_mode = (
                    normalize_edge_travel_mode(travel_mode)
                    if travel_mode_provided
                    else edge.travel_mode
                )
                next_obs = (
                    normalize_edge_obstacles(obstacles)
                    if obstacles is not None
                    else list(edge.obstacles)
                )
                next_blocked = bool(is_blocked) if is_blocked is not None else bool(edge.is_blocked)
                next_secret = bool(is_secret) if is_secret is not None else bool(edge.is_secret)
                next_distance_mode = (
                    normalize_edge_distance_mode(distance_mode)
                    if distance_mode is not None
                    else normalize_edge_distance_mode(getattr(edge, "distance_mode", "flexible"))
                )
                next_is_vertical = (
                    normalize_edge_is_vertical(is_vertical)
                    if is_vertical is not None
                    else normalize_edge_is_vertical(getattr(edge, "is_vertical", False))
                )

                if is_primary and direction_label is not None:
                    next_label = direction_label.strip() or edge.direction_label
                elif not is_primary and reciprocal_direction_label is not None:
                    next_label = reciprocal_direction_label.strip() or edge.direction_label
                else:
                    next_label = edge.direction_label

                if edge.created_at_turn_id == leaf_turn_id:
                    conn.execute(
                        """
                        UPDATE location_edges
                        SET direction_label = ?, distance_meters = ?, speed_modifier = ?,
                            travel_mode = ?, obstacles_json = ?, is_blocked = ?, is_secret = ?,
                            distance_mode = ?, is_vertical = ?
                        WHERE id = ?
                        """,
                        (
                            next_label,
                            next_dist,
                            next_speed,
                            next_mode,
                            json.dumps(next_obs),
                            1 if next_blocked else 0,
                            1 if next_secret else 0,
                            next_distance_mode,
                            1 if next_is_vertical else 0,
                            edge.id,
                        ),
                    )
                else:
                    conn.execute(
                        "UPDATE location_edges SET superseded_at_turn_id = ? WHERE id = ?",
                        (leaf_turn_id, edge.id),
                    )
                    new_edge_id = f"edge_{uuid.uuid4().hex[:10]}"
                    conn.execute(
                        """
                        INSERT INTO location_edges (
                            id, world_id, from_location_id, to_location_id,
                            direction_label, compass_direction, distance_meters,
                            speed_modifier, travel_mode, obstacles_json,
                            is_blocked, is_secret, distance_mode, is_vertical, created_at_turn_id
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            new_edge_id,
                            edge.world_id,
                            edge.from_location_id,
                            edge.to_location_id,
                            next_label,
                            edge.compass_direction,
                            next_dist,
                            next_speed,
                            next_mode,
                            json.dumps(next_obs),
                            1 if next_blocked else 0,
                            1 if next_secret else 0,
                            next_distance_mode,
                            1 if next_is_vertical else 0,
                            leaf_turn_id,
                        ),
                    )
                    remapped_edges.append((edge.id, new_edge_id))

            self._remap_revealed_edge_ids_in_snapshot(
                conn,
                turn_id=leaf_turn_id,
                world_id=campaign.world_id,
                remapped_edges=remapped_edges,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def update_campaign_edge_distance(
        self,
        campaign_id: str,
        *,
        edge_id: str,
        distance_meters: int,
        update_reciprocal: bool = True,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Update distance (distance_meters) of an existing edge on the active timeline."""
        return self.update_campaign_edge(
            campaign_id,
            edge_id=edge_id,
            distance_meters=distance_meters,
            update_reciprocal=update_reciprocal,
            owner_id=owner_id,
        )

    def toggle_campaign_edge_reveal(
        self,
        campaign_id: str,
        edge_id: str,
        *,
        revealed: bool,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Manually reveal or hide a secret link pair at the active leaf turn (GM Mode)."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        self._require_gm_lore_unlocked(campaign)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")
        leaf_turn_id = campaign.active_leaf_turn_id

        branch_turns = self.get_branch_turn_chain(leaf_turn_id)
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(campaign.world_id, valid_turn_ids=valid_turn_ids)

        target_edge = next((e for e in world.edges if e.id == edge_id), None)
        if not target_edge:
            raise KeyError(f"Edge '{edge_id}' not found in campaign '{campaign_id}'")
        if not target_edge.is_secret:
            raise ValueError("Only secret links can be marked revealed or hidden.")

        pair_ids: list[str] = [target_edge.id]
        for e in world.edges:
            if (
                e.from_location_id == target_edge.to_location_id
                and e.to_location_id == target_edge.from_location_id
                and e.id not in pair_ids
            ):
                pair_ids.append(e.id)

        conn = self._connect()
        try:
            ws_row = conn.execute(
                "SELECT revealed_edge_ids_json FROM world_state_snapshots WHERE turn_id = ?",
                (leaf_turn_id,),
            ).fetchone()
            existing_revealed: list[str] = []
            if ws_row and ws_row["revealed_edge_ids_json"]:
                try:
                    existing_revealed = json.loads(ws_row["revealed_edge_ids_json"] or "[]")
                except Exception:
                    existing_revealed = []

            if revealed:
                next_revealed = list(dict.fromkeys([*existing_revealed, *pair_ids]))
            else:
                hist_rows = conn.execute(
                    """
                    SELECT id FROM location_edges
                    WHERE world_id = ?
                      AND (
                          (from_location_id = ? AND to_location_id = ?)
                          OR (from_location_id = ? AND to_location_id = ?)
                      )
                    """,
                    (
                        campaign.world_id,
                        target_edge.from_location_id,
                        target_edge.to_location_id,
                        target_edge.to_location_id,
                        target_edge.from_location_id,
                    ),
                ).fetchall()
                drop_ids = set(pair_ids) | {str(r["id"]) for r in hist_rows}
                next_revealed = [rid for rid in existing_revealed if rid not in drop_ids]

            conn.execute(
                "UPDATE world_state_snapshots SET revealed_edge_ids_json = ? WHERE turn_id = ?",
                (json.dumps(next_revealed), leaf_turn_id),
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def remove_campaign_edge(
        self,
        campaign_id: str,
        *,
        edge_id: str,
        remove_reciprocal: bool = True,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Remove a link on the active timeline, ensuring each location retains at least one connection."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        branch_turns = self.get_branch_turn_chain(campaign.active_leaf_turn_id)
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(campaign.world_id, valid_turn_ids=valid_turn_ids)

        target_edge = next((e for e in world.edges if e.id == edge_id), None)
        if not target_edge:
            raise KeyError(f"Edge '{edge_id}' is not visible on the active timeline")

        edges_to_remove = [target_edge]
        if remove_reciprocal:
            for e in world.edges:
                if (
                    e.from_location_id == target_edge.to_location_id
                    and e.to_location_id == target_edge.from_location_id
                    and e.id != target_edge.id
                ):
                    edges_to_remove.append(e)

        remove_ids = {e.id for e in edges_to_remove}
        remaining_edges = [e for e in world.edges if e.id not in remove_ids]

        # Determine starting hub
        starting_hub = next(
            (loc for loc in world.locations if loc.is_starting_location),
            world.locations[0] if world.locations else None,
        )
        if not starting_hub:
            raise ValueError("No locations exist in this world")

        # Build adjacency graph of remaining edges (undirected spatial traversal)
        adj: dict[str, set[str]] = {}
        for e in remaining_edges:
            adj.setdefault(e.from_location_id, set()).add(e.to_location_id)
            adj.setdefault(e.to_location_id, set()).add(e.from_location_id)

        # BFS from starting hub to ensure no disconnected islands are formed
        reachable: set[str] = {starting_hub.id}
        queue = [starting_hub.id]
        while queue:
            curr = queue.pop(0)
            for neighbor_id in adj.get(curr, set()):
                if neighbor_id not in reachable:
                    reachable.add(neighbor_id)
                    queue.append(neighbor_id)

        # Both linked locations must retain a valid path to the starting hub
        if target_edge.from_location_id not in reachable or target_edge.to_location_id not in reachable:
            raise ValueError(
                "Cannot remove link: both locations must retain a valid path to the starting hub."
            )

        conn = self._connect()
        try:
            for edge in edges_to_remove:
                if edge.created_at_turn_id == campaign.active_leaf_turn_id:
                    conn.execute("DELETE FROM location_edges WHERE id = ?", (edge.id,))
                else:
                    conn.execute(
                        """
                        UPDATE location_edges
                        SET superseded_at_turn_id = ?
                        WHERE id = ?
                        """,
                        (campaign.active_leaf_turn_id, edge.id),
                    )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    @staticmethod
    def _apply_campaign_spatial_overrides(
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        valid_turn_ids: set[str] | None,
        containers: list[LocationContainer],
        locations: list[LocationNode],
    ) -> tuple[list[LocationContainer], list[LocationNode]]:
        """Overlay branch-scoped spatial, cosmetic, and unvisited-metadata overrides chronologically."""
        if valid_turn_ids is not None and not valid_turn_ids:
            return containers, locations
        table_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='campaign_spatial_overrides'"
        ).fetchone()
        if not table_exists:
            return containers, locations

        rows = conn.execute(
            """
            SELECT o.*
            FROM campaign_spatial_overrides o
            JOIN turn_nodes t ON t.id = o.turn_id
            WHERE o.campaign_id = ?
            ORDER BY t.depth_index ASC, o.rowid ASC
            """,
            (campaign_id,),
        ).fetchall()
        if not rows:
            return containers, locations

        cont_by_id = {c.id: c for c in containers}
        loc_by_id = {loc.id: loc for loc in locations}
        superseded_loc_ids: set[str] = set()

        for r in rows:
            if valid_turn_ids is not None and r["turn_id"] not in valid_turn_ids:
                continue
            etype = r["entity_type"]
            eid = r["entity_id"]
            meta: dict[str, Any] = {}
            if r["metadata_override_json"]:
                try:
                    parsed = json.loads(r["metadata_override_json"])
                    if isinstance(parsed, dict):
                        meta = parsed
                except Exception:
                    meta = {}

            if etype == "container" and eid in cont_by_id:
                cont = cont_by_id[eid]
                cont.parent_container_id = r["parent_id"]
                cont.ui_x = r["ui_x"]
                cont.ui_y = r["ui_y"]
                cont.icon = r["icon"]
                if "name" in meta and isinstance(meta["name"], str) and meta["name"].strip():
                    cont.name = meta["name"].strip()
                if "description" in meta and isinstance(meta["description"], str):
                    cont.description = meta["description"]
                if "environmental_tags" in meta and isinstance(meta["environmental_tags"], list):
                    cont.environmental_tags = [
                        str(t) for t in meta["environmental_tags"] if str(t).strip()
                    ]
                if "ghost_coords" in meta and isinstance(meta["ghost_coords"], dict):
                    cont.ghost_coords = parse_ghost_coords_json(meta["ghost_coords"])
            elif etype == "location" and eid in loc_by_id:
                if meta.get("superseded"):
                    superseded_loc_ids.add(eid)
                    continue
                superseded_loc_ids.discard(eid)
                loc = loc_by_id[eid]
                loc.container_id = r["parent_id"]
                if r["is_entry_exit"] is not None:
                    loc.is_entry_exit = bool(r["is_entry_exit"])
                loc.ui_x = r["ui_x"]
                loc.ui_y = r["ui_y"]
                loc.icon = r["icon"]
                if "name" in meta and isinstance(meta["name"], str) and meta["name"].strip():
                    loc.name = meta["name"].strip()
                if "summary" in meta and isinstance(meta["summary"], str):
                    loc.summary = meta["summary"]
                if "description" in meta and isinstance(meta["description"], str):
                    loc.description = meta["description"]
                if "environmental_tags" in meta and isinstance(meta["environmental_tags"], list):
                    loc.environmental_tags = [
                        str(t) for t in meta["environmental_tags"] if str(t).strip()
                    ]
                if "is_hub" in meta:
                    loc.is_hub = bool(meta["is_hub"])
                if "starting_message" in meta and isinstance(meta["starting_message"], str):
                    loc.starting_message = meta["starting_message"]
                if "anchor_location_id" in meta:
                    raw_anchor = meta["anchor_location_id"]
                    loc.anchor_location_id = str(raw_anchor).strip() or None if isinstance(raw_anchor, str) else None

        if superseded_loc_ids:
            locations = [loc for loc in locations if loc.id not in superseded_loc_ids]
        return containers, locations

    def apply_clerk_location_mutation(
        self,
        *,
        campaign_id: str,
        turn_id: str,
        location: LocationNode,
        updated_description: str | None = None,
        tags_added: list[str] | None = None,
        tags_removed: list[str] | None = None,
    ) -> tuple[str, list[str], list[str], list[str]]:
        """Persist a branch-safe Clerk physical mutation via campaign_spatial_overrides without clobbering spatial layout.

        Returns (final_description, final_tags, applied_added, applied_removed).
        """
        final_desc = (
            updated_description.strip()
            if updated_description and updated_description.strip()
            else location.description
        )
        remove_lower = {t.strip().lower() for t in (tags_removed or []) if t and t.strip()}
        applied_removed: list[str] = []
        final_tags: list[str] = []
        seen_lower: set[str] = set()
        for existing in location.environmental_tags or []:
            clean = existing.strip()
            if not clean:
                continue
            low = clean.lower()
            if low in remove_lower:
                applied_removed.append(clean)
                continue
            if low not in seen_lower:
                seen_lower.add(low)
                final_tags.append(clean)
        applied_added: list[str] = []
        for add_t in tags_added or []:
            clean = add_t.strip()[:64]
            if not clean:
                continue
            low = clean.lower()
            if low not in seen_lower:
                seen_lower.add(low)
                final_tags.append(clean)
                applied_added.append(clean)

        conn = self._connect()
        try:
            existing_row = conn.execute(
                """
                SELECT parent_id, is_entry_exit, ui_x, ui_y, icon, metadata_override_json
                FROM campaign_spatial_overrides
                WHERE turn_id = ? AND campaign_id = ? AND entity_type = 'location' AND entity_id = ?
                """,
                (turn_id, campaign_id, location.id),
            ).fetchone()
            meta: dict[str, Any] = {}
            if existing_row and existing_row["metadata_override_json"]:
                try:
                    parsed = json.loads(existing_row["metadata_override_json"])
                    if isinstance(parsed, dict):
                        meta = dict(parsed)
                except Exception:
                    meta = {}

            parent_id = existing_row["parent_id"] if existing_row else location.container_id
            is_entry_exit = (
                existing_row["is_entry_exit"]
                if existing_row and existing_row["is_entry_exit"] is not None
                else (1 if location.is_entry_exit else 0)
            )
            ui_x = existing_row["ui_x"] if existing_row else location.ui_x
            ui_y = existing_row["ui_y"] if existing_row else location.ui_y
            icon = existing_row["icon"] if existing_row else location.icon

            meta["description"] = final_desc
            meta["environmental_tags"] = final_tags

            conn.execute(
                """
                INSERT OR REPLACE INTO campaign_spatial_overrides (
                    turn_id, campaign_id, entity_type, entity_id, parent_id,
                    is_entry_exit, ui_x, ui_y, icon, metadata_override_json
                )
                VALUES (?, ?, 'location', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    turn_id,
                    campaign_id,
                    location.id,
                    parent_id,
                    is_entry_exit,
                    ui_x,
                    ui_y,
                    icon,
                    json.dumps(meta),
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return final_desc, final_tags, applied_added, applied_removed

    @staticmethod
    def _row_to_lore_node(r: sqlite3.Row) -> LoreNode:
        keys = r.keys()
        return LoreNode(
            id=r["id"],
            world_id=r["world_id"],
            location_id=r["location_id"] if "location_id" in keys else None,
            container_id=r["container_id"] if "container_id" in keys else None,
            campaign_id=r["campaign_id"] if "campaign_id" in keys else None,
            created_at_turn_id=r["created_at_turn_id"] if "created_at_turn_id" in keys else None,
            origin_lore_id=r["origin_lore_id"] if "origin_lore_id" in keys else None,
            is_major_event=bool(r["is_major_event"]) if "is_major_event" in keys else False,
            title=r["title"],
            category=r["category"],
            content=r["content"],
            entity_tags=json.loads(r["entity_tags_json"] or "[]"),
        )

    @staticmethod
    def _row_to_container(r: sqlite3.Row) -> LocationContainer:
        keys = r.keys()
        return LocationContainer(
            id=r["id"],
            world_id=r["world_id"],
            created_at_turn_id=r["created_at_turn_id"] if "created_at_turn_id" in keys else None,
            parent_container_id=r["parent_container_id"] if "parent_container_id" in keys else None,
            depth=r["depth"],
            name=r["name"],
            description=r["description"] if "description" in keys and r["description"] else "",
            environmental_tags=json.loads(r["environmental_tags_json"] or "[]"),
            ui_x=r["ui_x"] if "ui_x" in keys else None,
            ui_y=r["ui_y"] if "ui_y" in keys else None,
            ghost_coords=(
                parse_ghost_coords_json(r["ghost_coords_json"])
                if "ghost_coords_json" in keys
                else {}
            ),
            icon=r["icon"] if "icon" in keys else None,
            image_media_id=r["image_media_id"] if "image_media_id" in keys else None,
            anchor_location_id=r["anchor_location_id"] if "anchor_location_id" in keys else None,
        )

    @staticmethod
    def _row_to_location(r: sqlite3.Row) -> LocationNode:
        keys = r.keys()
        return LocationNode(
            id=r["id"],
            world_id=r["world_id"],
            created_at_turn_id=r["created_at_turn_id"],
            superseded_at_turn_id=r["superseded_at_turn_id"] if "superseded_at_turn_id" in keys else None,
            container_id=r["container_id"] if "container_id" in keys else None,
            name=r["name"],
            summary=r["summary"],
            description=r["description"],
            environmental_tags=json.loads(r["environmental_tags_json"] or "[]"),
            is_starting_location=bool(r["is_starting_location"]),
            is_character_starting_location=(
                False
                if bool(r["is_starting_location"])
                else (
                    bool(r["is_character_starting_location"])
                    if "is_character_starting_location" in keys
                    else False
                )
            ),
            is_hub=bool(r["is_hub"]) if "is_hub" in keys else False,
            is_entry_exit=bool(r["is_entry_exit"]) if "is_entry_exit" in keys else False,
            starting_message=r["starting_message"] if "starting_message" in keys and r["starting_message"] else "",
            ui_x=r["ui_x"] if "ui_x" in keys else None,
            ui_y=r["ui_y"] if "ui_y" in keys else None,
            icon=r["icon"] if "icon" in keys else None,
            image_media_id=r["image_media_id"] if "image_media_id" in keys else None,
            anchor_location_id=r["anchor_location_id"] if "anchor_location_id" in keys else None,
        )

    @staticmethod
    def _row_to_edge(r: sqlite3.Row) -> LocationEdge:
        keys = r.keys()
        raw_cdir = r["compass_direction"] if "compass_direction" in keys else None
        cdir = normalize_compass_direction(raw_cdir, r["direction_label"])
        if "distance_meters" in keys and r["distance_meters"] is not None:
            distance_meters = max(1, min(MAX_EDGE_DISTANCE_METERS, int(r["distance_meters"])))
        elif "travel_minutes" in keys and r["travel_minutes"] is not None:
            distance_meters = max(
                1,
                min(
                    MAX_EDGE_DISTANCE_METERS,
                    int(r["travel_minutes"]) * WALKING_METERS_PER_MINUTE,
                ),
            )
        else:
            distance_meters = DEFAULT_FALLBACK_DISTANCE_METERS

        raw_obs: Any = []
        if "obstacles_json" in keys and r["obstacles_json"]:
            try:
                raw_obs = json.loads(r["obstacles_json"] or "[]")
            except Exception:
                raw_obs = []
        legacy_locked = (
            bool(r["is_locked_or_hidden"])
            if "is_locked_or_hidden" in keys and r["is_locked_or_hidden"] is not None
            else False
        )
        is_blocked = (
            bool(r["is_blocked"])
            if "is_blocked" in keys and r["is_blocked"] is not None
            else legacy_locked
        )
        is_secret = (
            bool(r["is_secret"])
            if "is_secret" in keys and r["is_secret"] is not None
            else False
        )
        return LocationEdge(
            id=r["id"],
            world_id=r["world_id"],
            from_location_id=r["from_location_id"],
            to_location_id=r["to_location_id"],
            direction_label=r["direction_label"],
            compass_direction=cdir,
            distance_meters=distance_meters,
            speed_modifier=normalize_edge_speed_modifier(
                r["speed_modifier"] if "speed_modifier" in keys else DEFAULT_EDGE_SPEED_MODIFIER
            ),
            travel_mode=normalize_edge_travel_mode(
                r["travel_mode"] if "travel_mode" in keys else None
            ),
            obstacles=normalize_edge_obstacles(raw_obs),
            is_blocked=is_blocked,
            is_secret=is_secret,
            distance_mode=normalize_edge_distance_mode(
                r["distance_mode"] if "distance_mode" in keys else "flexible"
            ),
            is_vertical=normalize_edge_is_vertical(
                r["is_vertical"] if "is_vertical" in keys else False
            ),
            created_at_turn_id=r["created_at_turn_id"],
            superseded_at_turn_id=r["superseded_at_turn_id"] if "superseded_at_turn_id" in keys else None,
        )
