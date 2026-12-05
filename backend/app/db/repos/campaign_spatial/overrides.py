"""Campaign location, character relocation, physical state, and objective overrides."""

from __future__ import annotations

import json
import sqlite3
from typing import Any
import uuid

from app.db.repos.arrival_descriptions import build_first_visit_arrival_bundle
from app.db.repos.base import (
    ForbiddenMovementPlanError,
    _dump_join_meta_json,
    _dump_movement_plan_json,
)
from app.engine.movement import reroute_movement_plan_after_relocation
from app.engine.parties import (
    find_member_party,
    resolve_character_location_override,
    resolve_location_override_movement,
)
from app.schemas.character import CharacterObjective, CognitionBlock
from app.schemas.party import (
    LocationOverrideMoveMode,
    MovementPlan,
    USER_PARTY_MEMBER_ID,
    is_plan_paused_in_party,
    pause_plan_in_party,
)
from app.schemas.physical import (
    PhysicalStance,
    normalize_physical_stance,
    resolve_post_turn_physical_state,
    sanitize_physical_context,
)
from app.schemas.turn import CampaignStateBundle, PostTurnStateDelta, PreTurnAnalysis, WorldStateSnapshot


class CampaignOverridesMixin:
    """Manual location, NPC relocation, physical stance, and objective overrides."""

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

    def _persist_location_override_arrival_turn(
        self,
        *,
        campaign: Any,
        leaf_turn: Any,
        arrival_turn_id: str,
        old_loc_id: str,
        world_target_id: str,
        new_flags: list[str],
        merged_visited: list[str],
        merged_visited_containers: list[str],
        reconciled_parties: list[Any],
        all_prev_states: dict[str, Any],
        updated_char_locs: dict[str, str],
        updated_char_plans: dict[str, MovementPlan | None],
        arrival_cards: list[Any],
        arrival_media: list[Any],
    ) -> None:
        """Persist a synthetic __arrival__ turn node when first-visit location overrides trigger cards/media."""
        def _moved_state(st: Any) -> Any:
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

        primary_prev = all_prev_states.get(campaign.character_id) or leaf_turn.character_state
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
                active_location_id=world_target_id,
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
                target_location_id=world_target_id,
                first_visit_cards=arrival_cards,
                first_visit_media=arrival_media,
            ),
        )
        if world_target_id != old_loc_id:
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

    @staticmethod
    def _apply_location_override_in_place_conn(
        conn: sqlite3.Connection,
        *,
        turn_id: str,
        old_loc_id: str,
        world_target_id: str,
        new_flags: list[str],
        merged_visited: list[str],
        merged_visited_containers: list[str],
        reconciled_parties: list[Any],
        moving_npcs: list[str],
        all_prev_states: dict[str, Any],
        updated_char_plans: dict[str, MovementPlan | None],
    ) -> None:
        """Apply in-place leaf-turn location, party, NPC, and persona state updates."""
        conn.execute(
            """
            UPDATE world_state_snapshots
            SET active_location_id = ?, scene_flags_json = ?,
                visited_location_ids_json = ?, visited_container_ids_json = ?,
                parties_json = ?
            WHERE turn_id = ?
            """,
            (
                world_target_id,
                json.dumps(new_flags),
                json.dumps(merged_visited),
                json.dumps(merged_visited_containers),
                json.dumps([p.model_dump() for p in reconciled_parties]),
                turn_id,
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
                    location_changed=(world_target_id != prev_st.current_location_id),
                    time_elapsed_minutes=0,
                )
                conn.execute(
                    """
                    UPDATE character_states
                    SET current_location_id = ?, physical_stance = ?, physical_context = ?
                    WHERE turn_id = ? AND character_id = ?
                    """,
                    (world_target_id, next_stance, next_ctx, turn_id, cid),
                )
            else:
                conn.execute(
                    "UPDATE character_states SET current_location_id = ? WHERE turn_id = ? AND character_id = ?",
                    (world_target_id, turn_id, cid),
                )
        for cid, next_plan in updated_char_plans.items():
            conn.execute(
                "UPDATE character_states SET movement_plan_json = ? WHERE turn_id = ? AND character_id = ?",
                (_dump_movement_plan_json(next_plan), turn_id, cid),
            )
        if world_target_id != old_loc_id:
            pts_row = conn.execute(
                "SELECT physical_stance, physical_context FROM persona_turn_states WHERE turn_id = ?",
                (turn_id,),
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
                    (next_ps, next_pc, turn_id),
                )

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
        all_char_locations = {cid: st.current_location_id for cid, st in all_prev_states.items()}
        name_map = self._load_character_names(list(all_char_locations.keys()))

        branch_turns = self.get_branch_turn_chain(leaf_turn.id)
        valid_turn_ids = {t.id for t in branch_turns}
        world = self.get_world(campaign.world_id, valid_turn_ids=valid_turn_ids, campaign_id=campaign.id)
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
            prior_char_movement_plans={cid: st.movement_plan for cid, st in all_prev_states.items()},
            updated_char_plans_out=updated_char_plans,
            world_timestamp=leaf_turn.world_snapshot.world_timestamp,
        )

        if arrival_cards or arrival_media:
            self._persist_location_override_arrival_turn(
                campaign=campaign,
                leaf_turn=leaf_turn,
                arrival_turn_id=arrival_turn_id,
                old_loc_id=old_loc_id,
                world_target_id=world_target.id,
                new_flags=new_flags,
                merged_visited=merged_visited,
                merged_visited_containers=merged_visited_containers,
                reconciled_parties=reconciled_parties,
                all_prev_states=all_prev_states,
                updated_char_locs=updated_char_locs,
                updated_char_plans=updated_char_plans,
                arrival_cards=arrival_cards,
                arrival_media=arrival_media,
            )
            return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

        conn = self._connect()
        try:
            self._apply_location_override_in_place_conn(
                conn,
                turn_id=leaf_turn.id,
                old_loc_id=old_loc_id,
                world_target_id=world_target.id,
                new_flags=new_flags,
                merged_visited=merged_visited,
                merged_visited_containers=merged_visited_containers,
                reconciled_parties=reconciled_parties,
                moving_npcs=moving_npcs,
                all_prev_states=all_prev_states,
                updated_char_plans=updated_char_plans,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    @staticmethod
    def _apply_character_relocation_conn(
        conn: sqlite3.Connection,
        *,
        leaf_turn_id: str,
        character_id: str,
        target_location_id: str,
        prev_st: Any,
        updated_char_plan: MovementPlan | None,
        has_updated_char_plan: bool,
        split_transfers: dict[str, MovementPlan],
        reconciled_parties: list[Any],
    ) -> None:
        """Update character location/plan/join_meta, split transfers, and parties_json."""
        if prev_st is not None:
            next_stance, next_ctx, _ = resolve_post_turn_physical_state(
                prev_st.physical_stance,
                prev_st.physical_context,
                prev_st.physical_stance,
                prev_st.physical_context,
                location_changed=(target_location_id != prev_st.current_location_id),
                time_elapsed_minutes=0,
            )
            clear_join_arrival = bool(
                prev_st.join_meta is not None
                and prev_st.join_meta.arrival_cue_pending
                and target_location_id != prev_st.join_meta.join_location_id
            )
            set_clauses = ["current_location_id = ?", "physical_stance = ?", "physical_context = ?"]
            params: list[Any] = [target_location_id, next_stance, next_ctx]
            if has_updated_char_plan:
                set_clauses.append("movement_plan_json = ?")
                params.append(_dump_movement_plan_json(updated_char_plan))
            if clear_join_arrival and prev_st.join_meta is not None:
                set_clauses.append("join_meta_json = ?")
                params.append(_dump_join_meta_json(prev_st.join_meta.without_pending_arrival_cue()))
            params.extend([leaf_turn_id, character_id])
            conn.execute(
                f"UPDATE character_states SET {', '.join(set_clauses)} WHERE turn_id = ? AND character_id = ?",
                tuple(params),
            )
        else:
            conn.execute(
                "UPDATE character_states SET current_location_id = ? WHERE turn_id = ? AND character_id = ?",
                (target_location_id, leaf_turn_id, character_id),
            )
        for rem_cid, rem_plan in split_transfers.items():
            conn.execute(
                "UPDATE character_states SET movement_plan_json = ? WHERE turn_id = ? AND character_id = ?",
                (_dump_movement_plan_json(rem_plan), leaf_turn_id, rem_cid),
            )
        conn.execute(
            "UPDATE world_state_snapshots SET parties_json = ? WHERE turn_id = ?",
            (json.dumps([p.model_dump() for p in reconciled_parties]), leaf_turn_id),
        )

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

        all_char_locations = {cid: st.current_location_id for cid, st in leaf_turn.character_states.items()}
        name_map = self._load_character_names(list(participant_set))
        branch_turns = self.get_branch_turn_chain(leaf_turn.id)
        world = self.get_world(
            campaign.world_id, valid_turn_ids={t.id for t in branch_turns}, campaign_id=campaign.id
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

        reconciled_member_ids = {
            mid
            for party in reconciled_parties
            for mid in party.member_ids
            if mid != USER_PARTY_MEMBER_ID
        }
        newly_solo_partner_ids = {
            mid
            for party in leaf_turn.world_snapshot.parties
            for mid in party.member_ids
            if mid != USER_PARTY_MEMBER_ID and mid != character_id and mid not in reconciled_member_ids
        }
        for rem_cid in set(split_transfers.keys()) | newly_solo_partner_ids:
            rem_st = leaf_turn.character_states.get(rem_cid)
            if rem_st is not None and rem_st.movement_plan is not None and (
                rem_cid in split_transfers or is_plan_paused_in_party(rem_st.movement_plan)
            ):
                resumed_rem = reroute_movement_plan_after_relocation(
                    rem_st.movement_plan,
                    rem_st.current_location_id,
                    world.edges,
                    valid_location_ids=valid_location_ids,
                    player_location_id=leaf_turn.world_snapshot.active_location_id,
                    force_resume=True,
                    world_timestamp=leaf_turn.world_snapshot.world_timestamp,
                )
                if resumed_rem is not None:
                    split_transfers[rem_cid] = resumed_rem

        prev_st = leaf_turn.character_states.get(character_id)
        updated_char_plan: MovementPlan | None = None
        has_updated_char_plan = False
        reconciled_party_for_char = find_member_party(reconciled_parties, character_id)
        if prev_st is not None and prev_st.movement_plan is not None:
            if reconciled_party_for_char is not None:
                party_pause_status = (
                    "paused_in_player_party"
                    if USER_PARTY_MEMBER_ID in reconciled_party_for_char.member_ids
                    else "paused_in_npc_party"
                )
                updated_char_plan = pause_plan_in_party(prev_st.movement_plan, party_pause_status)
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
                        and is_plan_paused_in_party(prev_st.movement_plan)
                    ),
                    world_timestamp=leaf_turn.world_snapshot.world_timestamp,
                )
                has_updated_char_plan = True

        conn = self._connect()
        try:
            self._apply_character_relocation_conn(
                conn,
                leaf_turn_id=leaf_turn.id,
                character_id=character_id,
                target_location_id=target_loc.id,
                prev_st=prev_st,
                updated_char_plan=updated_char_plan,
                has_updated_char_plan=has_updated_char_plan,
                split_transfers=split_transfers,
                reconciled_parties=reconciled_parties,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def override_party_location(
        self,
        campaign_id: str,
        party_id: str,
        location_id: str,
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Atomically relocate an NPC-only party and all members on the active leaf turn."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        target_loc = self.get_location(location_id)
        if target_loc.world_id != campaign.world_id:
            raise ValueError(
                f"Location '{location_id}' does not belong to world '{campaign.world_id}'"
            )

        leaf_turn = self.get_turn_node(campaign.active_leaf_turn_id)
        parties = list(leaf_turn.world_snapshot.parties)
        party = next((p for p in parties if p.id == party_id), None)
        if party is None:
            raise KeyError(f"Party '{party_id}' not found on active turn")
        if USER_PARTY_MEMBER_ID in party.member_ids:
            raise ValueError("Use /location-override to move the player party.")

        branch_turns = self.get_branch_turn_chain(leaf_turn.id)
        world = self.get_world(
            campaign.world_id, valid_turn_ids={t.id for t in branch_turns}, campaign_id=campaign.id
        )
        valid_location_ids = {loc.id for loc in world.locations}
        if target_loc.id not in valid_location_ids:
            raise ValueError(
                f"Location '{location_id}' is not active on this campaign branch."
            )
        if not campaign.world_settings.unlock_lore:
            reachable = self._resolve_player_reachable_ids(world=world, leaf_turn=leaf_turn)
            if target_loc.id not in reachable:
                raise ForbiddenMovementPlanError("Target location is hidden in Player Mode.")

        if party.location_id == target_loc.id:
            return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

        updated_party_plan = (
            reroute_movement_plan_after_relocation(
                party.movement_plan,
                target_loc.id,
                world.edges,
                valid_location_ids=valid_location_ids,
                player_location_id=leaf_turn.world_snapshot.active_location_id,
                world_timestamp=leaf_turn.world_snapshot.world_timestamp,
            )
            if party.movement_plan is not None
            else None
        )
        updated_parties = [
            p.model_copy(update={"location_id": target_loc.id, "movement_plan": updated_party_plan})
            if p.id == party_id
            else p
            for p in parties
        ]
        self._persist_party_relocation(
            leaf_turn=leaf_turn,
            member_ids=party.member_ids,
            target_location_id=target_loc.id,
            updated_parties=updated_parties,
        )
        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def _persist_party_relocation(
        self,
        *,
        leaf_turn: Any,
        member_ids: list[str],
        target_location_id: str,
        updated_parties: list[Any],
    ) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE world_state_snapshots SET parties_json = ? WHERE turn_id = ?",
                (json.dumps([p.model_dump() for p in updated_parties]), leaf_turn.id),
            )
            for mid in member_ids:
                if mid == USER_PARTY_MEMBER_ID:
                    continue
                prev_st = leaf_turn.character_states.get(mid)
                if prev_st is None:
                    conn.execute(
                        "UPDATE character_states SET current_location_id = ? WHERE turn_id = ? AND character_id = ?",
                        (target_location_id, leaf_turn.id, mid),
                    )
                    continue
                next_stance, next_ctx, _ = resolve_post_turn_physical_state(
                    prev_st.physical_stance,
                    prev_st.physical_context,
                    prev_st.physical_stance,
                    prev_st.physical_context,
                    location_changed=(target_location_id != prev_st.current_location_id),
                    time_elapsed_minutes=0,
                )
                clear_join = (
                    prev_st.join_meta is not None
                    and prev_st.join_meta.arrival_cue_pending
                    and target_location_id != prev_st.join_meta.join_location_id
                )
                if clear_join and prev_st.join_meta is not None:
                    conn.execute(
                        "UPDATE character_states SET current_location_id = ?, physical_stance = ?, physical_context = ?, join_meta_json = ? WHERE turn_id = ? AND character_id = ?",
                        (target_location_id, next_stance, next_ctx, _dump_join_meta_json(prev_st.join_meta.without_pending_arrival_cue()), leaf_turn.id, mid),
                    )
                else:
                    conn.execute(
                        "UPDATE character_states SET current_location_id = ?, physical_stance = ?, physical_context = ? WHERE turn_id = ? AND character_id = ?",
                        (target_location_id, next_stance, next_ctx, leaf_turn.id, mid),
                    )
            conn.commit()
        finally:
            conn.close()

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
