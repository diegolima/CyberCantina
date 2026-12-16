"""Phase 5 spatial destination resolution, party action commit, and movement rerouting."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import random
from typing import Literal

from app.engine.movement import (
    execute_excused_departure_step,
    get_in_transit_character_ids,
    reroute_movement_plan_after_relocation,
)
from app.engine.parties.lifecycle import (
    _pause_plan_in_party,
    _pause_plan_in_player_party,
    apply_phase5_party_action,
    default_party_name,
    find_member_party,
    get_player_party,
    is_unit_eligible_for_excused_departure,
    reconcile_parties_strict_colocation,
)
from app.engine.parties.route_departure import (
    apply_armed_party_route_result,
    apply_armed_solo_route_step,
    build_departing_npc_party_result,
    disarm_route_departure,
    resolve_narrator_armed_route_departures,
    try_armed_npc_party_start_departure,
)
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.character import CognitionBlock
from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    PartyActionSpec,
    PartyEventDelta,
    PartyRecord,
    USER_PARTY_MEMBER_ID,
    is_plan_paused_in_party,
)
from app.schemas.world import LocationEdge


def _delta_location_transition(delta: object | None) -> tuple[str, str | None]:
    if delta is None:
        return "stay_here", None
    return (
        getattr(delta, "location_transition", "stay_here"),
        getattr(delta, "target_location_id", None),
    )


@dataclass
class _Phase5ResolutionState:
    start_location_id: str
    new_player_location_id: str
    player_moved: bool
    all_character_locations: Mapping[str, str]
    cognitions: Mapping[str, CognitionBlock]
    char_deltas: Mapping[str, object]
    valid_neighbor_ids: set[str]
    party_action: PartyActionSpec | None
    turn_id: str
    names: Mapping[str, str]
    loc_names: Mapping[str, str]
    rng: random.Random | None
    eff_edges: Sequence[LocationEdge]
    eff_valid: set[str]
    world_timestamp: str | None
    excuse_anchor_ts: str | None
    turn_elapsed_minutes: float
    prev_physical_stances: Mapping[str, str] | None
    choice_targets: set[str]
    in_transit_ids: set[str]
    end_locs: dict[str, str]
    world_accompanying_char_ids: set[str] = field(default_factory=set)
    prose_engaged_char_ids: set[str] | None = None
    stayed_behind_ids: list[str] = field(default_factory=list)
    followed_player_ids: list[str] = field(default_factory=list)
    excused_departure_events: list[MovementEvent] = field(default_factory=list)
    excused_departed_party_ids: set[str] = field(default_factory=set)
    excused_departed_char_ids: set[str] = field(default_factory=set)
    excused_in_transit_char_ids: set[str] = field(default_factory=set)
    excused_solo_updates: dict[str, MovementPlan | None] = field(default_factory=dict)
    excused_handled_cids: set[str] = field(default_factory=set)
    player_actor_id: str | None = None
    persona_character_id: str | None = None
    prev_autonomy_stances: Mapping[str, str] | None = None

    def eff_player_id(self) -> str:
        return (self.player_actor_id or "").strip() or (self.persona_character_id or "").strip() or USER_PARTY_MEMBER_ID

    def has_player(self, member_ids: Sequence[str]) -> bool:
        return party_contains_controlled_actor(
            member_ids, active_pov_actor_id=self.player_actor_id, persona_character_id=self.persona_character_id
        )

    def is_player(self, actor_id: str) -> bool:
        return is_controlled_actor(
            actor_id, active_pov_actor_id=self.player_actor_id, persona_character_id=self.persona_character_id
        )

    def actor_kwargs(self) -> dict[str, str | None]:
        return {"player_actor_id": self.player_actor_id, "persona_character_id": self.persona_character_id}


def _intent_for(cognitions: Mapping[str, CognitionBlock], cid: str) -> str:
    cog = cognitions.get(cid)
    if cog is None or cog.skipped:
        return "default"
    return getattr(cog, "travel_intent", "default") or "default"


def _effective_stance(
    char_deltas: Mapping[str, object],
    prev_physical_stances: Mapping[str, str] | None,
    cid: str,
) -> str:
    delta_obj = char_deltas.get(cid)
    ds = getattr(delta_obj, "physical_stance", "unspecified") if delta_obj is not None else "unspecified"
    if ds and ds != "unspecified":
        return str(ds)
    return str((prev_physical_stances or {}).get(cid, "unspecified") or "unspecified")


def _is_excuse_suppressed(state: _Phase5ResolutionState, cid: str) -> bool:
    if state.prev_autonomy_stances and state.prev_autonomy_stances.get(cid, "autonomous") == "cautious":
        return True
    if _effective_stance(state.char_deltas, state.prev_physical_stances, cid) in ("restrained", "incapacitated"):
        return True
    if cid in state.choice_targets:
        return True
    pa = state.party_action
    if pa is not None and pa.kind == "invite" and (
        not pa.target_character_ids or cid in pa.target_character_ids
    ):
        return True
    return False


def _should_prose_follow_player(state: _Phase5ResolutionState, cid: str) -> bool:
    if not state.player_moved:
        return False
    c_trans, _ = _delta_location_transition(state.char_deltas.get(cid))
    if cid not in state.world_accompanying_char_ids and c_trans != "follow_player":
        return False
    if _intent_for(state.cognitions, cid) == "stay_behind":
        return False
    if _effective_stance(state.char_deltas, state.prev_physical_stances, cid) in ("restrained", "incapacitated"):
        return False
    return state.prose_engaged_char_ids is None or cid in state.prose_engaged_char_ids


def _resolve_narrator_phase5(
    prior_parties: Sequence[PartyRecord],
    state: _Phase5ResolutionState,
    *,
    valid_location_ids: set[str] | None,
    prior_char_movement_plans: Mapping[str, MovementPlan | None] | None,
    updated_char_plans_out: dict[str, MovementPlan | None] | None,
) -> tuple[list[PartyRecord], dict[str, str], PartyEventDelta | None]:
    split_transfers: dict[str, MovementPlan] = {}
    co_located_party_npcs: set[str] = set()
    if state.player_moved:
        player_party = get_player_party(prior_parties, player_actor_id=state.player_actor_id, persona_character_id=state.persona_character_id)
        if player_party is not None and player_party.location_id == state.start_location_id:
            co_located_party_npcs = {m for m in player_party.member_ids if not state.is_player(m)}
        for cid in co_located_party_npcs:
            if state.all_character_locations.get(cid, state.start_location_id) == state.start_location_id:
                state.end_locs[cid] = state.new_player_location_id
        if state.world_accompanying_char_ids:
            handled_narr_cids: set[str] = set(co_located_party_npcs)
            for p in prior_parties:
                if state.has_player(p.member_ids) or p.location_id != state.start_location_id or (p.movement_plan and p.movement_plan.in_transit):
                    continue
                lid = p.leader_id
                if (
                    state.all_character_locations.get(lid, state.start_location_id) == state.start_location_id
                    and lid not in state.in_transit_ids
                    and _should_prose_follow_player(state, lid)
                ):
                    state.end_locs[lid] = state.new_player_location_id
                    state.followed_player_ids.append(lid)
                    handled_narr_cids.add(lid)
                    for mid in p.member_ids:
                        if mid == lid or mid in state.in_transit_ids:
                            continue
                        handled_narr_cids.add(mid)
                        if state.all_character_locations.get(mid, state.start_location_id) == state.start_location_id and _effective_stance(state.char_deltas, state.prev_physical_stances, mid) not in ("restrained", "incapacitated"):
                            state.end_locs[mid] = state.new_player_location_id
                            state.followed_player_ids.append(mid)
            for cid, orig_loc in state.all_character_locations.items():
                if orig_loc == state.start_location_id and cid not in state.in_transit_ids and cid not in handled_narr_cids and _should_prose_follow_player(state, cid):
                    state.end_locs[cid] = state.new_player_location_id
                    state.followed_player_ids.append(cid)

    followed_set = set(state.followed_player_ids) | co_located_party_npcs
    working_parties = resolve_narrator_armed_route_departures(
        prior_parties,
        state,
        followed_set=followed_set,
        prior_char_movement_plans=prior_char_movement_plans,
        is_suppressed=lambda cid: (
            (state.prev_autonomy_stances and state.prev_autonomy_stances.get(cid, "autonomous") == "cautious")
            or _effective_stance(state.char_deltas, state.prev_physical_stances, cid) in ("restrained", "incapacitated")
        ),
        is_following_player=lambda cid: cid in followed_set or _should_prose_follow_player(state, cid),
        player_actor_id=state.player_actor_id,
        persona_character_id=state.persona_character_id,
    )

    member_locs = {**state.end_locs, state.eff_player_id(): state.new_player_location_id}
    reconciled = reconcile_parties_strict_colocation(
        working_parties, member_locs, turn_id=state.turn_id, name_map=state.names, rng=state.rng, split_plan_transfers_out=split_transfers, **state.actor_kwargs(),
    )
    state.eff_valid = valid_location_ids if valid_location_ids is not None else set(state.end_locs.values())
    prior_by_id = {p.id: p for p in prior_parties}
    reconciled = _reroute_phase5_movement_plans(
        reconciled, state, prior_by_id=prior_by_id, split_transfers=split_transfers, prior_char_movement_plans=prior_char_movement_plans, updated_char_plans_out=updated_char_plans_out,
    )
    reconciled_by_id = {rp.id: rp for rp in reconciled}
    has_narrator_event = bool(state.followed_player_ids) or bool(state.excused_departure_events) or (
        len(reconciled) != len(prior_parties)
        or any(pid not in reconciled_by_id for pid in prior_by_id)
        or any(rp.member_ids != prior_by_id[rp.id].member_ids for rp in reconciled if rp.id in prior_by_id)
    )
    event_delta = _finalize_phase5_event_delta(reconciled, state, None, prior_parties=prior_parties, prior_by_id=prior_by_id, pre_partition_working_ids=set(prior_by_id)) if has_narrator_event else None
    return reconciled, state.end_locs, event_delta


def _run_excused_departure(
    state: _Phase5ResolutionState,
    *,
    unit_kind: Literal["party", "solo"],
    unit_id: str,
    unit_name: str,
    party_id: str | None,
    character_id: str | None,
    plan: MovementPlan,
) -> tuple[str, MovementPlan, list[MovementEvent]]:
    return execute_excused_departure_step(
        unit_kind=unit_kind, unit_id=unit_id, unit_name=unit_name,
        party_id=party_id, character_id=character_id, current_location_id=state.start_location_id,
        plan=plan, edges=state.eff_edges, valid_location_ids=state.eff_valid,
        location_names=state.loc_names, turn_elapsed_minutes=state.turn_elapsed_minutes,
        player_location_id=state.new_player_location_id,
        prev_world_timestamp=state.excuse_anchor_ts, new_world_timestamp=state.world_timestamp or state.excuse_anchor_ts,
    )


def _try_excused_npc_party_departure(
    npc_party: PartyRecord,
    state: _Phase5ResolutionState,
    partitioned_working_parties: list[PartyRecord],
) -> bool:
    lid = npc_party.leader_id
    if (
        state.player_moved
        or _intent_for(state.cognitions, lid) != "excuse_self"
        or _is_excuse_suppressed(state, lid)
        or npc_party.movement_plan is None
    ):
        return False
    eligible, _ = is_unit_eligible_for_excused_departure(
        npc_party.movement_plan,
        current_location_id=state.start_location_id,
        world_timestamp=state.excuse_anchor_ts,
        world_edges=state.eff_edges,
        valid_location_ids=state.eff_valid,
    )
    if not eligible:
        return False

    departing_members = [lid]
    staying_members: list[str] = []
    for mid in npc_party.member_ids:
        if mid == lid:
            continue
        if (
            mid in state.in_transit_ids
            or _intent_for(state.cognitions, mid) == "stay_behind"
            or _is_excuse_suppressed(state, mid)
        ):
            staying_members.append(mid)
        else:
            departing_members.append(mid)

    is_multi = len(departing_members) >= 2
    depart_unit_kind: Literal["party", "solo"] = "party" if is_multi else "solo"
    depart_unit_id = npc_party.id if is_multi else lid
    depart_unit_name = (
        (npc_party.name or default_party_name(departing_members, state.names))
        if is_multi
        else state.names.get(lid, lid)
    )
    stepped_loc, stepped_plan, step_events = _run_excused_departure(
        state,
        unit_kind=depart_unit_kind,
        unit_id=depart_unit_id,
        unit_name=depart_unit_name,
        party_id=npc_party.id if is_multi else None,
        character_id=None if is_multi else lid,
        plan=npc_party.movement_plan,
    )
    if stepped_loc == state.start_location_id and not stepped_plan.in_transit:
        return False

    res = build_departing_npc_party_result(
        npc_party,
        start_location_id=state.start_location_id,
        new_player_location_id=state.new_player_location_id,
        player_moved=state.player_moved,
        stepped_loc=stepped_loc,
        stepped_plan=stepped_plan,
        step_events=step_events,
        departing_members=departing_members,
        staying_members=staying_members,
        following_members=[],
        names=state.names,
        rng=state.rng,
        turn_id=state.turn_id,
    )
    handled_ids: set[str] = set()
    apply_armed_party_route_result(npc_party, res, state, partitioned_working_parties, handled_ids)
    return True


def _resolve_co_located_character_destinations(
    working_parties: list[PartyRecord],
    state: _Phase5ResolutionState,
    npc_leader_dest: dict[str, str],
    prior_char_movement_plans: Mapping[str, MovementPlan | None] | None,
) -> None:
    for cid, orig_loc in state.all_character_locations.items():
        if (
            orig_loc != state.start_location_id
            or cid in state.in_transit_ids
            or cid in state.excused_handled_cids
            or is_controlled_actor(cid, state.persona_character_id, state.player_actor_id)
        ):
            continue
        party = find_member_party(working_parties, cid)
        intent = _intent_for(state.cognitions, cid)
        c_trans, c_target = _delta_location_transition(state.char_deltas.get(cid))

        if party is not None and state.has_player(party.member_ids):
            if state.player_moved:
                if intent == "stay_behind":
                    state.end_locs[cid] = state.start_location_id
                    state.stayed_behind_ids.append(cid)
                else:
                    state.end_locs[cid] = state.new_player_location_id
                    state.followed_player_ids.append(cid)
            elif c_trans == "move_to_neighbor" and c_target in state.valid_neighbor_ids:
                state.end_locs[cid] = str(c_target)
            else:
                state.end_locs[cid] = state.start_location_id
        elif party is not None:
            if cid == party.leader_id:
                continue
            l_dest = npc_leader_dest.get(party.id, state.start_location_id)
            if state.player_moved and (
                intent == "follow_player" or _should_prose_follow_player(state, cid)
            ):
                state.end_locs[cid] = state.new_player_location_id
                state.followed_player_ids.append(cid)
            elif l_dest != state.start_location_id:
                if intent == "stay_behind" or _effective_stance(
                    state.char_deltas, state.prev_physical_stances, cid
                ) in ("restrained", "incapacitated"):
                    state.end_locs[cid] = state.start_location_id
                    if state.player_moved:
                        state.stayed_behind_ids.append(cid)
                elif (
                    not state.player_moved
                    and c_trans == "move_to_neighbor"
                    and c_target in state.valid_neighbor_ids
                    and c_target != l_dest
                ):
                    state.end_locs[cid] = str(c_target)
                else:
                    state.end_locs[cid] = l_dest
            elif not state.player_moved and c_trans == "move_to_neighbor" and c_target in state.valid_neighbor_ids:
                state.end_locs[cid] = str(c_target)
            else:
                state.end_locs[cid] = state.start_location_id
                if state.player_moved:
                    state.stayed_behind_ids.append(cid)
        else:
            if state.player_moved:
                if intent == "follow_player" or _should_prose_follow_player(state, cid):
                    state.end_locs[cid] = state.new_player_location_id
                    state.followed_player_ids.append(cid)
                else:
                    prior_c_plan = (prior_char_movement_plans or {}).get(cid)
                    if prior_c_plan is not None and prior_c_plan.depart_next_turn:
                        if apply_armed_solo_route_step(
                            cid, prior_c_plan, state, suppressed=_is_excuse_suppressed(state, cid)
                        ):
                            continue
                    state.end_locs[cid] = state.start_location_id
                    state.stayed_behind_ids.append(cid)
            elif intent == "excuse_self" and not _is_excuse_suppressed(state, cid):
                prior_c_plan = (prior_char_movement_plans or {}).get(cid)
                eligible, _ = is_unit_eligible_for_excused_departure(
                    prior_c_plan,
                    current_location_id=state.start_location_id,
                    world_timestamp=state.excuse_anchor_ts,
                    world_edges=state.eff_edges,
                    valid_location_ids=state.eff_valid,
                )
                if eligible and prior_c_plan is not None:
                    stepped_loc, stepped_plan, step_events = _run_excused_departure(
                        state,
                        unit_kind="solo",
                        unit_id=cid,
                        unit_name=state.names.get(cid, cid),
                        party_id=None,
                        character_id=cid,
                        plan=prior_c_plan,
                    )
                    if stepped_loc != state.start_location_id or (stepped_plan is not None and stepped_plan.in_transit):
                        state.end_locs[cid] = stepped_loc
                        state.excused_departed_char_ids.add(cid)
                        state.excused_solo_updates[cid] = stepped_plan
                        if stepped_plan is not None and stepped_plan.in_transit:
                            state.excused_in_transit_char_ids.add(cid)
                        state.excused_departure_events.extend(step_events)
                        continue
                state.end_locs[cid] = state.start_location_id
            elif (
                (prior_c_plan := (prior_char_movement_plans or {}).get(cid)) is not None
                and prior_c_plan.depart_next_turn
            ):
                if apply_armed_solo_route_step(
                    cid, prior_c_plan, state, suppressed=_is_excuse_suppressed(state, cid)
                ):
                    continue
                state.end_locs[cid] = state.start_location_id
            elif c_trans == "move_to_neighbor" and c_target in state.valid_neighbor_ids:
                state.end_locs[cid] = str(c_target)
            else:
                state.end_locs[cid] = state.start_location_id


def _reroute_plan(
    plan: MovementPlan,
    location_id: str,
    state: _Phase5ResolutionState,
    *,
    force_resume: bool = False,
) -> MovementPlan | None:
    return reroute_movement_plan_after_relocation(
        plan,
        location_id,
        state.eff_edges,
        valid_location_ids=state.eff_valid,
        player_location_id=state.new_player_location_id,
        force_resume=force_resume,
        world_timestamp=state.world_timestamp,
    )


def _reroute_phase5_movement_plans(
    reconciled: list[PartyRecord],
    state: _Phase5ResolutionState,
    *,
    prior_by_id: dict[str, PartyRecord],
    split_transfers: dict[str, MovementPlan],
    prior_char_movement_plans: Mapping[str, MovementPlan | None] | None,
    updated_char_plans_out: dict[str, MovementPlan | None] | None,
) -> list[PartyRecord]:
    rerouted_parties: list[PartyRecord] = []
    for rp in reconciled:
        prev_rp = prior_by_id.get(rp.id)
        if (
            not state.has_player(rp.member_ids)
            and rp.id not in state.excused_departed_party_ids
            and rp.movement_plan is not None
            and prev_rp is not None
            and rp.location_id != prev_rp.location_id
        ):
            next_plan = (
                _reroute_plan(rp.movement_plan, rp.location_id, state)
                if state.eff_edges
                else disarm_route_departure(rp.movement_plan)
            )
            rerouted_parties.append(rp.model_copy(update={"movement_plan": next_plan}))
        else:
            rerouted_parties.append(rp)
    reconciled = rerouted_parties

    if updated_char_plans_out is not None and (
        prior_char_movement_plans is not None or split_transfers or state.excused_solo_updates
    ):
        reconciled_by_member = {
            mid: rp for rp in reconciled for mid in rp.member_ids if not state.is_player(mid)
        }
        all_cids = (
            set(prior_char_movement_plans or {})
            | set(split_transfers)
            | set(state.excused_solo_updates)
        )
        for cid in all_cids:
            if cid in state.excused_solo_updates:
                updated_char_plans_out[cid] = state.excused_solo_updates[cid]
                continue
            cur_party = reconciled_by_member.get(cid)
            prior_plan = (prior_char_movement_plans or {}).get(cid)
            if cur_party is not None:
                if state.has_player(cur_party.member_ids):
                    if prior_plan is not None:
                        updated_char_plans_out[cid] = _pause_plan_in_player_party(prior_plan)
                elif prior_plan is not None:
                    updated_char_plans_out[cid] = _pause_plan_in_party(
                        prior_plan, "paused_in_npc_party"
                    )
            elif prior_plan is not None and is_plan_paused_in_party(prior_plan):
                updated_char_plans_out[cid] = _reroute_plan(
                    prior_plan,
                    state.end_locs.get(cid, state.start_location_id),
                    state,
                    force_resume=True,
                )
            elif cid in split_transfers and prior_plan is None:
                updated_char_plans_out[cid] = _reroute_plan(
                    split_transfers[cid],
                    state.end_locs.get(cid, state.new_player_location_id),
                    state,
                    force_resume=True,
                )
            elif (
                prior_plan is not None
                and cid in state.end_locs
                and state.end_locs[cid] != state.all_character_locations.get(cid, state.start_location_id)
            ):
                updated_char_plans_out[cid] = (
                    _reroute_plan(prior_plan, state.end_locs[cid], state)
                    if state.eff_edges
                    else disarm_route_departure(prior_plan)
                )
    return reconciled


def _finalize_phase5_event_delta(
    reconciled: list[PartyRecord],
    state: _Phase5ResolutionState,
    event_delta: PartyEventDelta | None,
    *,
    prior_parties: Sequence[PartyRecord],
    prior_by_id: dict[str, PartyRecord],
    pre_partition_working_ids: set[str],
) -> PartyEventDelta | None:
    reconciled_by_id = {p.id: p for p in reconciled}
    has_split_or_travel_event = (
        event_delta is not None
        or state.player_moved
        or bool(state.excused_departure_events)
        or len(reconciled) != len(prior_parties)
        or any(pid not in reconciled_by_id for pid in prior_by_id)
        or any(
            pid not in prior_by_id
            or reconciled_by_id[pid].member_ids != prior_by_id[pid].member_ids
            or reconciled_by_id[pid].location_id != prior_by_id[pid].location_id
            for pid in reconciled_by_id
        )
    )
    if not has_split_or_travel_event:
        return None
    if event_delta is None:
        event_delta = PartyEventDelta()
    event_delta.stayed_behind_ids = list(dict.fromkeys(state.stayed_behind_ids))
    event_delta.followed_player_ids = list(dict.fromkeys(state.followed_player_ids))
    if state.excused_departure_events:
        event_delta.movement_events.extend(state.excused_departure_events)
    for pid, p in reconciled_by_id.items():
        if pid not in pre_partition_working_ids and pid not in prior_by_id:
            if pid not in event_delta.formed_party_ids:
                event_delta.formed_party_ids.append(pid)
        elif pid in prior_by_id and p.member_ids != prior_by_id[pid].member_ids:
            if pid not in event_delta.updated_party_ids:
                event_delta.updated_party_ids.append(pid)
    for pid in prior_by_id:
        if pid not in reconciled_by_id and pid not in event_delta.disbanded_party_ids:
            event_delta.disbanded_party_ids.append(pid)
    return event_delta


def _resolve_npc_parties_at_start(
    working_parties: list[PartyRecord],
    state: _Phase5ResolutionState,
) -> tuple[list[PartyRecord], dict[str, str], set[str]]:
    npc_parties_at_start = [
        p
        for p in working_parties
        if not state.has_player(p.member_ids)
        and p.location_id == state.start_location_id
        and not (p.movement_plan is not None and p.movement_plan.in_transit)
    ]
    npc_leader_dest: dict[str, str] = {}
    partitioned_working_parties: list[PartyRecord] = []
    npc_parties_handled_as_excused: set[str] = set()
    disarmed_party_updates: dict[str, PartyRecord] = {}

    for npc_party in npc_parties_at_start:
        if _try_excused_npc_party_departure(npc_party, state, partitioned_working_parties):
            npc_parties_handled_as_excused.add(npc_party.id)
            continue
        lid = npc_party.leader_id
        l_intent = _intent_for(state.cognitions, lid)
        l_trans, l_target = _delta_location_transition(state.char_deltas.get(lid))
        leader_follows = state.player_moved and (
            l_intent == "follow_player" or _should_prose_follow_player(state, lid)
        )
        leader_neighbor = (
            not state.player_moved
            and l_trans == "move_to_neighbor"
            and l_target in state.valid_neighbor_ids
        )
        if (
            not leader_follows
            and not leader_neighbor
            and npc_party.movement_plan is not None
            and npc_party.movement_plan.depart_next_turn
            and try_armed_npc_party_start_departure(
                npc_party,
                state,
                partitioned_working_parties,
                npc_parties_handled_as_excused,
                disarmed_party_updates,
                is_suppressed=lambda cid: _is_excuse_suppressed(state, cid),
                is_following_player=lambda cid: _intent_for(state.cognitions, cid) == "follow_player" or _should_prose_follow_player(state, cid),
            )
        ):
            continue

        if (leader_follows or leader_neighbor) and npc_party.movement_plan is not None and npc_party.movement_plan.depart_next_turn:
            disarmed_party_updates[npc_party.id] = npc_party.model_copy(
                update={"movement_plan": disarm_route_departure(npc_party.movement_plan)}
            )

        if leader_follows:
            l_dest = state.new_player_location_id
            state.followed_player_ids.append(lid)
        elif leader_neighbor:
            l_dest = str(l_target)
        else:
            l_dest = state.start_location_id
            if state.player_moved:
                state.stayed_behind_ids.append(lid)
        npc_leader_dest[npc_party.id] = l_dest
        state.end_locs[lid] = l_dest

    pre_partition_working_ids = {p.id for p in working_parties}
    if npc_parties_handled_as_excused or disarmed_party_updates:
        working_parties = [
            disarmed_party_updates.get(p.id, p)
            for p in working_parties
            if p.id not in npc_parties_handled_as_excused
        ] + partitioned_working_parties
    return working_parties, npc_leader_dest, pre_partition_working_ids


def resolve_phase5_spatial_and_parties(
    *,
    prior_parties: Sequence[PartyRecord],
    start_location_id: str,
    new_player_location_id: str,
    all_character_locations: Mapping[str, str],
    cognitions: Mapping[str, CognitionBlock],
    char_deltas: Mapping[str, object],
    valid_neighbor_ids: set[str],
    is_narrator_turn: bool,
    party_action: PartyActionSpec | None,
    turn_id: str,
    name_map: Mapping[str, str] | None = None,
    rng: random.Random | None = None,
    prior_char_movement_plans: Mapping[str, MovementPlan | None] | None = None,
    updated_char_plans_out: dict[str, MovementPlan | None] | None = None,
    edges: Sequence[LocationEdge] | None = None,
    valid_location_ids: set[str] | None = None,
    world_timestamp: str | None = None,
    prev_world_timestamp: str | None = None,
    turn_elapsed_minutes: float = 0.0,
    prev_physical_stances: Mapping[str, str] | None = None,
    location_names: Mapping[str, str] | None = None,
    excused_departed_party_ids_out: set[str] | None = None,
    excused_departed_char_ids_out: set[str] | None = None,
    excused_in_transit_char_ids_out: set[str] | None = None,
    choice_target_ids: set[str] | None = None,
    world_accompanying_char_ids: set[str] | None = None,
    prose_engaged_char_ids: set[str] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
    prev_autonomy_stances: Mapping[str, str] | None = None,
) -> tuple[list[PartyRecord], dict[str, str], PartyEventDelta | None]:
    """Resolve authoritative Phase 5 member locations and Model 1 party state."""
    names = name_map or {}
    end_locs: dict[str, str] = dict(all_character_locations)
    in_transit_ids = get_in_transit_character_ids(prior_parties)
    for cid, c_plan in (prior_char_movement_plans or {}).items():
        if c_plan is not None and c_plan.in_transit:
            in_transit_ids.add(cid)

    eff_valid_pre = (
        valid_location_ids
        if valid_location_ids is not None
        else (set(end_locs.values()) | set(valid_neighbor_ids))
    )
    state = _Phase5ResolutionState(
        start_location_id=start_location_id, new_player_location_id=new_player_location_id,
        player_moved=new_player_location_id != start_location_id,
        all_character_locations=all_character_locations, cognitions=cognitions,
        char_deltas=char_deltas, valid_neighbor_ids=valid_neighbor_ids,
        party_action=party_action, turn_id=turn_id, names=names,
        loc_names=location_names or {}, rng=rng, eff_edges=edges or (),
        eff_valid=eff_valid_pre, world_timestamp=world_timestamp,
        excuse_anchor_ts=prev_world_timestamp or world_timestamp,
        turn_elapsed_minutes=turn_elapsed_minutes, prev_physical_stances=prev_physical_stances,
        choice_targets=choice_target_ids or set(), in_transit_ids=in_transit_ids,
        end_locs=end_locs, world_accompanying_char_ids=set(world_accompanying_char_ids or ()),
        prose_engaged_char_ids=prose_engaged_char_ids, player_actor_id=player_actor_id,
        persona_character_id=persona_character_id, prev_autonomy_stances=prev_autonomy_stances,
    )

    if is_narrator_turn:
        reconciled, end_locs_out, event_delta = _resolve_narrator_phase5(
            prior_parties,
            state,
            valid_location_ids=valid_location_ids,
            prior_char_movement_plans=prior_char_movement_plans,
            updated_char_plans_out=updated_char_plans_out,
        )
        if excused_departed_party_ids_out is not None:
            excused_departed_party_ids_out.update(state.excused_departed_party_ids)
        if excused_departed_char_ids_out is not None:
            excused_departed_char_ids_out.update(state.excused_departed_char_ids)
        if excused_in_transit_char_ids_out is not None:
            excused_in_transit_char_ids_out.update(state.excused_in_transit_char_ids)
        return reconciled, end_locs_out, event_delta

    split_transfers: dict[str, MovementPlan] = {}
    working_parties, event_delta = apply_phase5_party_action(
        list(prior_parties),
        party_action=state.party_action, all_character_locations=state.all_character_locations,
        start_location_id=state.start_location_id, in_transit_ids=state.in_transit_ids,
        cognitions=state.cognitions, names=state.names, turn_id=state.turn_id,
        rng=state.rng, split_transfers=split_transfers,
        player_actor_id=player_actor_id, persona_character_id=persona_character_id,
    )
    working_parties, npc_leader_dest, pre_partition_working_ids = _resolve_npc_parties_at_start(
        working_parties, state
    )
    _resolve_co_located_character_destinations(
        working_parties, state, npc_leader_dest, prior_char_movement_plans
    )
    member_locs_final = {**state.end_locs, state.eff_player_id(): new_player_location_id}
    reconciled = reconcile_parties_strict_colocation(
        working_parties, member_locs_final, turn_id=turn_id, name_map=names, rng=rng,
        split_plan_transfers_out=split_transfers, player_actor_id=player_actor_id, persona_character_id=persona_character_id,
    )

    state.eff_valid = valid_location_ids if valid_location_ids is not None else set(state.end_locs.values())
    prior_by_id = {p.id: p for p in prior_parties}
    reconciled = _reroute_phase5_movement_plans(
        reconciled,
        state,
        prior_by_id=prior_by_id,
        split_transfers=split_transfers,
        prior_char_movement_plans=prior_char_movement_plans,
        updated_char_plans_out=updated_char_plans_out,
    )

    if excused_departed_party_ids_out is not None:
        excused_departed_party_ids_out.update(state.excused_departed_party_ids)
    if excused_departed_char_ids_out is not None:
        excused_departed_char_ids_out.update(state.excused_departed_char_ids)
    if excused_in_transit_char_ids_out is not None:
        excused_in_transit_char_ids_out.update(state.excused_in_transit_char_ids)

    event_delta = _finalize_phase5_event_delta(
        reconciled,
        state,
        event_delta,
        prior_parties=prior_parties,
        prior_by_id=prior_by_id,
        pre_partition_working_ids=pre_partition_working_ids,
    )
    return reconciled, state.end_locs, event_delta
