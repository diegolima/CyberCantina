"""Manual location override resolvers for player and individual NPC relocation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import random

from app.engine.movement import (
    get_in_transit_character_ids,
    reroute_movement_plan_after_relocation,
)
from app.engine.parties.lifecycle import (
    get_co_located_player_party_npcs,
    reconcile_parties_strict_colocation,
)
from app.schemas.actor_identity import party_contains_controlled_actor
from app.schemas.party import (
    LocationOverrideMoveMode,
    MovementPlan,
    PartyRecord,
    USER_PARTY_MEMBER_ID,
    is_plan_paused_in_party,
    pause_plan_in_party,
)
from app.schemas.world import LocationEdge


def _sync_relocated_non_transit_plan(
    plan: MovementPlan,
    *,
    unit_location_id: str,
    old_player_location_id: str,
    target_player_location_id: str,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    world_timestamp: str | None,
) -> tuple[bool, MovementPlan | None]:
    """Recompute paused/resumed/rerouted status for a stationary unit after manual relocation.

    Returns (matched, updated_plan) so callers distinguish an explicit None clear from no-op.
    """
    if unit_location_id == target_player_location_id and plan.status in (
        "moving",
        "dwelling",
        "paused_on_scene",
    ):
        if plan.mode == "routine" and world_timestamp:
            return (
                True,
                reroute_movement_plan_after_relocation(
                    plan,
                    unit_location_id,
                    edges,
                    valid_location_ids=valid_location_ids,
                    player_location_id=target_player_location_id,
                    world_timestamp=world_timestamp,
                ),
            )
        if plan.status in ("moving", "dwelling"):
            return True, plan.model_copy(update={"status": "paused_on_scene", "depart_next_turn": False})
        return False, None

    if (
        old_player_location_id != target_player_location_id
        and unit_location_id != target_player_location_id
        and plan.status == "paused_on_scene"
    ):
        if plan.mode == "routine":
            if world_timestamp:
                return (
                    True,
                    reroute_movement_plan_after_relocation(
                        plan,
                        unit_location_id,
                        edges,
                        valid_location_ids=valid_location_ids,
                        player_location_id=target_player_location_id,
                        world_timestamp=world_timestamp,
                    ),
                )
            return (
                True,
                plan.model_copy(
                    update={
                        "status": "dwelling",
                        "depart_next_turn": False,
                        "delayed_target_location_id": None,
                        "delayed_target_time": None,
                        "delayed_label": None,
                        "intended_departure_time": None,
                        "late_by_minutes": 0,
                    }
                ),
            )
        cur_goal = (
            plan.target_location_ids[plan.target_index]
            if 0 <= plan.target_index < len(plan.target_location_ids)
            else None
        )
        if edges and plan.dwell_remaining_minutes <= 1e-9 and (
            len(plan.waypoints) < 2 or unit_location_id == cur_goal
        ):
            return (
                True,
                reroute_movement_plan_after_relocation(
                    plan,
                    unit_location_id,
                    edges,
                    valid_location_ids=valid_location_ids,
                    player_location_id=target_player_location_id,
                    world_timestamp=world_timestamp,
                ),
            )
        return (
            True,
            plan.model_copy(
                update={
                    "status": "dwelling" if plan.dwell_remaining_minutes > 1e-9 else "moving",
                    "depart_next_turn": False,
                }
            ),
        )

    return False, None


def resolve_location_override_movement(
    *,
    prior_parties: Sequence[PartyRecord],
    old_loc_id: str,
    target_loc_id: str,
    all_char_locations: Mapping[str, str],
    move_mode: LocationOverrideMoveMode = "party",
    accompanying_character_ids: Sequence[str] | None = None,
    turn_id: str | None = None,
    name_map: Mapping[str, str] | None = None,
    rng: random.Random | None = None,
    edges: Sequence[LocationEdge] | None = None,
    valid_location_ids: set[str] | None = None,
    prior_char_movement_plans: Mapping[str, MovementPlan | None] | None = None,
    updated_char_plans_out: dict[str, MovementPlan | None] | None = None,
    world_timestamp: str | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[list[PartyRecord], dict[str, str], set[str]]:
    """Compute new NPC locations and reconciled parties for a player location override."""
    eff_player_id = (player_actor_id or "").strip() or (persona_character_id or "").strip() or USER_PARTY_MEMBER_ID
    co_party_npcs = get_co_located_player_party_npcs(
        prior_parties,
        old_loc_id,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )
    in_transit_ids = get_in_transit_character_ids(prior_parties)
    for cid, c_plan in (prior_char_movement_plans or {}).items():
        if c_plan is not None and c_plan.in_transit:
            in_transit_ids.add(cid)

    co_party_set = {
        cid
        for cid in co_party_npcs
        if all_char_locations.get(cid, old_loc_id) == old_loc_id and cid not in in_transit_ids
    }

    moving_npcs: set[str] = set()
    if move_mode == "party":
        moving_npcs = set(co_party_set)
    elif move_mode == "alone":
        moving_npcs = set()
    elif move_mode == "subset":
        for cid in accompanying_character_ids or []:
            if cid not in co_party_set:
                raise ValueError(
                    f"Character '{cid}' is not a co-located member of your current party."
                )
            moving_npcs.add(cid)
    else:
        raise ValueError(f"Unsupported move_mode '{move_mode}'.")

    end_locs = dict(all_char_locations)
    for cid in moving_npcs:
        end_locs[cid] = target_loc_id

    split_transfers: dict[str, MovementPlan] = {}
    member_locs = {**end_locs, eff_player_id: target_loc_id}
    reconciled_raw = reconcile_parties_strict_colocation(
        prior_parties,
        member_locs,
        turn_id=turn_id,
        name_map=name_map,
        rng=rng,
        split_plan_transfers_out=split_transfers,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )

    eff_valid = (
        valid_location_ids
        if valid_location_ids is not None
        else set(end_locs.values()) | {target_loc_id}
    )
    eff_edges = edges or ()

    reconciled: list[PartyRecord] = []
    reconciled_member_ids: set[str] = set()
    npc_party_member_ids: set[str] = set()
    for rp in reconciled_raw:
        if party_contains_controlled_actor(
            rp.member_ids, persona_character_id=persona_character_id, active_pov_actor_id=player_actor_id
        ):
            reconciled.append(rp)
            reconciled_member_ids.update(rp.member_ids)
            continue
        npc_party_member_ids.update(rp.member_ids)
        p_plan = rp.movement_plan
        if p_plan is not None and not p_plan.in_transit:
            matched_p, synced_p_plan = _sync_relocated_non_transit_plan(
                p_plan, unit_location_id=rp.location_id, old_player_location_id=old_loc_id,
                target_player_location_id=target_loc_id, edges=eff_edges,
                valid_location_ids=eff_valid, world_timestamp=world_timestamp,
            )
            if matched_p:
                p_plan = synced_p_plan
        reconciled.append(rp.model_copy(update={"movement_plan": p_plan}))
        reconciled_member_ids.update(rp.member_ids)

    if updated_char_plans_out is not None:
        for npc_cid in npc_party_member_ids:
            prior_npc_plan = (prior_char_movement_plans or {}).get(npc_cid)
            if prior_npc_plan is not None:
                updated_char_plans_out[npc_cid] = pause_plan_in_party(prior_npc_plan, "paused_in_npc_party")
        all_solo_cids = set(prior_char_movement_plans or {}) | set(split_transfers) | set(end_locs)
        for cid in all_solo_cids:
            if cid in reconciled_member_ids:
                continue
            prior_plan = (prior_char_movement_plans or {}).get(cid)
            c_loc = end_locs.get(cid, old_loc_id)
            reroute_src = (
                prior_plan if (prior_plan is not None and is_plan_paused_in_party(prior_plan))
                else (split_transfers[cid] if (cid in split_transfers and prior_plan is None) else None)
            )
            if reroute_src is not None:
                updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                    reroute_src, c_loc, eff_edges, valid_location_ids=eff_valid,
                    player_location_id=target_loc_id, force_resume=True, world_timestamp=world_timestamp,
                )
                continue
            if prior_plan is not None and not prior_plan.in_transit:
                matched_s, synced_solo_plan = _sync_relocated_non_transit_plan(
                    prior_plan, unit_location_id=c_loc, old_player_location_id=old_loc_id,
                    target_player_location_id=target_loc_id, edges=eff_edges,
                    valid_location_ids=eff_valid, world_timestamp=world_timestamp,
                )
                if matched_s:
                    updated_char_plans_out[cid] = synced_solo_plan

    return reconciled, end_locs, moving_npcs


def resolve_character_location_override(
    *,
    prior_parties: Sequence[PartyRecord],
    character_id: str,
    target_location_id: str,
    active_location_id: str,
    all_char_locations: Mapping[str, str],
    turn_id: str | None = None,
    name_map: Mapping[str, str] | None = None,
    rng: random.Random | None = None,
    edges: Sequence[LocationEdge] | None = None,
    valid_location_ids: set[str] | None = None,
    split_plan_transfers_out: dict[str, MovementPlan] | None = None,
    world_timestamp: str | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> list[PartyRecord]:
    """Update a single NPC's location and strictly reconcile parties without touching player location."""
    eff_player_id = (player_actor_id or "").strip() or (persona_character_id or "").strip() or USER_PARTY_MEMBER_ID
    end_locs = dict(all_char_locations)
    end_locs[character_id] = target_location_id
    member_locs = {**end_locs, eff_player_id: active_location_id}
    raw_transfers: dict[str, MovementPlan] = {}
    reconciled_raw = reconcile_parties_strict_colocation(
        prior_parties,
        member_locs,
        turn_id=turn_id,
        name_map=name_map,
        rng=rng,
        split_plan_transfers_out=raw_transfers,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )
    eff_valid = valid_location_ids if valid_location_ids is not None else set(end_locs.values())
    eff_edges = edges or ()
    reconciled: list[PartyRecord] = []
    for rp in reconciled_raw:
        if (
            not party_contains_controlled_actor(
                rp.member_ids,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
            and rp.movement_plan is not None
            and not rp.movement_plan.in_transit
            and rp.location_id == active_location_id
            and rp.movement_plan.status in ("moving", "dwelling", "paused_on_scene")
        ):
            if rp.movement_plan.mode == "routine" and world_timestamp:
                next_rp_plan = reroute_movement_plan_after_relocation(
                    rp.movement_plan,
                    rp.location_id,
                    eff_edges,
                    valid_location_ids=eff_valid,
                    player_location_id=active_location_id,
                    world_timestamp=world_timestamp,
                )
                rp = rp.model_copy(update={"movement_plan": next_rp_plan})
            elif rp.movement_plan.status in ("moving", "dwelling"):
                rp = rp.model_copy(
                    update={
                        "movement_plan": rp.movement_plan.model_copy(
                            update={"status": "paused_on_scene", "depart_next_turn": False}
                        )
                    }
                )
        reconciled.append(rp)
    if split_plan_transfers_out is not None and raw_transfers:
        for cid, t_plan in raw_transfers.items():
            rerouted = reroute_movement_plan_after_relocation(
                t_plan,
                end_locs.get(cid, target_location_id),
                eff_edges,
                valid_location_ids=eff_valid,
                player_location_id=active_location_id,
                force_resume=True,
                world_timestamp=world_timestamp,
            )
            if rerouted is not None:
                split_plan_transfers_out[cid] = rerouted
    return reconciled
