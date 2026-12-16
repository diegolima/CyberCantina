"""Low-level SQLite connection persistence helpers for manual spatial/party overrides."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import json
import sqlite3
from typing import Any

from app.db.repos.base import _dump_join_meta_json, _dump_movement_plan_json
from app.db.repos.fog_of_war import merge_discovered_states
from app.engine.movement import get_in_transit_character_ids
from app.schemas.actor_identity import is_controlled_actor
from app.schemas.character import CharacterDiscoveredState
from app.schemas.party import MovementPlan
from app.schemas.physical import resolve_post_turn_physical_state


def compute_merged_met_character_ids(
    *,
    prior_met_ids: Sequence[str] | None,
    active_location_id: str,
    parties: Sequence[Any],
    states_by_char: Mapping[str, Any],
) -> list[str]:
    """Union prior met_character_ids with non-in-transit characters co-located at active_location_id."""
    in_transit = get_in_transit_character_ids(parties, states_by_char)
    colocated = [
        cid
        for cid, st in states_by_char.items()
        if cid not in in_transit and st.current_location_id == active_location_id
    ]
    return list(dict.fromkeys([*(prior_met_ids or ()), *colocated]))


def apply_location_override_in_place_conn(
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
    prior_met_ids: Sequence[str],
    updated_char_locs: Mapping[str, str],
) -> None:
    """Apply in-place leaf-turn location, party, NPC, and persona state updates."""
    post_states = {
        cid: st.model_copy(
            update={
                "current_location_id": updated_char_locs.get(cid, st.current_location_id),
                "movement_plan": updated_char_plans.get(cid, st.movement_plan),
            }
        )
        for cid, st in all_prev_states.items()
    }
    merged_met = compute_merged_met_character_ids(
        prior_met_ids=prior_met_ids,
        active_location_id=world_target_id,
        parties=reconciled_parties,
        states_by_char=post_states,
    )
    conn.execute(
        """
        UPDATE world_state_snapshots
        SET active_location_id = ?, scene_flags_json = ?,
            visited_location_ids_json = ?, visited_container_ids_json = ?,
            parties_json = ?, met_character_ids_json = ?
        WHERE turn_id = ?
        """,
        (
            world_target_id,
            json.dumps(new_flags),
            json.dumps(merged_visited),
            json.dumps(merged_visited_containers),
            json.dumps([p.model_dump() for p in reconciled_parties]),
            json.dumps(merged_met),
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
    camp_pov_row = conn.execute(
        """
        SELECT COALESCE(c.active_pov_actor_id, c.persona_character_id) AS pov_id,
               c.persona_character_id
        FROM turn_nodes tn
        JOIN campaigns c ON c.id = tn.campaign_id
        WHERE tn.id = ?
        """,
        (turn_id,),
    ).fetchone()
    pov_id = str(camp_pov_row["pov_id"]).strip() if camp_pov_row and camp_pov_row["pov_id"] else None
    persona_char_id = (
        str(camp_pov_row["persona_character_id"]).strip()
        if camp_pov_row and camp_pov_row["persona_character_id"]
        else None
    )
    if world_target_id != old_loc_id and (not pov_id or pov_id == persona_char_id):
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
    if pov_id and pov_id not in moving_npcs:
        pov_prev = all_prev_states.get(pov_id)
        if pov_prev is not None:
            next_ps, next_pc, _ = resolve_post_turn_physical_state(
                pov_prev.physical_stance,
                pov_prev.physical_context,
                pov_prev.physical_stance,
                pov_prev.physical_context,
                location_changed=(world_target_id != pov_prev.current_location_id),
                time_elapsed_minutes=0,
            )
            merged_disc = merge_discovered_states(
                pov_prev.discovered_state,
                CharacterDiscoveredState(
                    visited_location_ids=merged_visited,
                    visited_container_ids=merged_visited_containers,
                    met_character_ids=merged_met,
                ),
            )
            conn.execute(
                """
                UPDATE character_states
                SET current_location_id = ?, physical_stance = ?, physical_context = ?, discovered_state_json = ?
                WHERE turn_id = ? AND character_id = ?
                """,
                (world_target_id, next_ps, next_pc, merged_disc.model_dump_json(), turn_id, pov_id),
            )
        else:
            conn.execute(
                "UPDATE character_states SET current_location_id = ? WHERE turn_id = ? AND character_id = ?",
                (world_target_id, turn_id, pov_id),
            )


def apply_character_relocation_conn(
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
    """Update character location/plan/join_meta, split transfers, parties_json, and met_character_ids."""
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
    snap_row = conn.execute(
        "SELECT active_location_id, met_character_ids_json FROM world_state_snapshots WHERE turn_id = ?",
        (leaf_turn_id,),
    ).fetchone()
    if snap_row and target_location_id == str(snap_row["active_location_id"]):
        eff_plan = (
            updated_char_plan
            if has_updated_char_plan
            else (prev_st.movement_plan if prev_st is not None else None)
        )
        if not (eff_plan is not None and eff_plan.in_transit):
            prior_met = json.loads(snap_row["met_character_ids_json"] or "[]")
            merged_met = list(dict.fromkeys([*prior_met, character_id]))
            conn.execute(
                "UPDATE world_state_snapshots SET met_character_ids_json = ? WHERE turn_id = ?",
                (json.dumps(merged_met), leaf_turn_id),
            )


def persist_party_relocation_conn(
    conn: sqlite3.Connection,
    *,
    leaf_turn: Any,
    member_ids: list[str],
    target_location_id: str,
    updated_parties: list[Any],
    persona_character_id: str | None = None,
    active_pov_actor_id: str | None = None,
) -> None:
    """Persist party relocation member states, parties_json, and met_character_ids."""
    npc_member_ids = [
        m
        for m in member_ids
        if not is_controlled_actor(m, persona_character_id, active_pov_actor_id)
    ]
    if target_location_id == leaf_turn.world_snapshot.active_location_id and not any(
        target_location_id == p.location_id
        and any(m in p.member_ids for m in npc_member_ids)
        and p.movement_plan is not None
        and p.movement_plan.in_transit
        for p in updated_parties
    ):
        merged_met = list(
            dict.fromkeys(
                [
                    *(leaf_turn.world_snapshot.met_character_ids or ()),
                    *npc_member_ids,
                ]
            )
        )
        conn.execute(
            "UPDATE world_state_snapshots SET parties_json = ?, met_character_ids_json = ? WHERE turn_id = ?",
            (
                json.dumps([p.model_dump() for p in updated_parties]),
                json.dumps(merged_met),
                leaf_turn.id,
            ),
        )
    else:
        conn.execute(
            "UPDATE world_state_snapshots SET parties_json = ? WHERE turn_id = ?",
            (json.dumps([p.model_dump() for p in updated_parties]), leaf_turn.id),
        )
    for mid in member_ids:
        if is_controlled_actor(mid, persona_character_id, active_pov_actor_id):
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
                (
                    target_location_id,
                    next_stance,
                    next_ctx,
                    _dump_join_meta_json(prev_st.join_meta.without_pending_arrival_cue()),
                    leaf_turn.id,
                    mid,
                ),
            )
        else:
            conn.execute(
                "UPDATE character_states SET current_location_id = ?, physical_stance = ?, physical_context = ? WHERE turn_id = ? AND character_id = ?",
                (target_location_id, next_stance, next_ctx, leaf_turn.id, mid),
            )
