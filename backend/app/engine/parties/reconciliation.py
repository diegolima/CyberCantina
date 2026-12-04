"""Phase 5 spatial destination resolution, party action commit, and movement rerouting."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import random
from typing import Literal
import uuid

from app.engine.movement import (
    execute_excused_departure_step,
    get_in_transit_character_ids,
    reroute_movement_plan_after_relocation,
)
from app.engine.parties.lifecycle import (
    _pause_plan_in_player_party,
    apply_party_disband,
    apply_party_invite_acceptances,
    apply_party_kick,
    apply_party_leave,
    default_party_name,
    elect_party_leader,
    find_member_party,
    get_player_party,
    is_unit_eligible_for_excused_departure,
    reconcile_parties_strict_colocation,
)
from app.schemas.character import CognitionBlock
from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    PartyActionSpec,
    PartyEventDelta,
    PartyInviteDecision,
    PartyInviteOutcome,
    PartyRecord,
    USER_PARTY_MEMBER_ID,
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
    stayed_behind_ids: list[str] = field(default_factory=list)
    followed_player_ids: list[str] = field(default_factory=list)
    excused_departure_events: list[MovementEvent] = field(default_factory=list)
    excused_departed_party_ids: set[str] = field(default_factory=set)
    excused_departed_char_ids: set[str] = field(default_factory=set)
    excused_in_transit_char_ids: set[str] = field(default_factory=set)
    excused_solo_updates: dict[str, MovementPlan] = field(default_factory=dict)
    excused_handled_cids: set[str] = field(default_factory=set)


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
    if _effective_stance(state.char_deltas, state.prev_physical_stances, cid) in (
        "restrained",
        "incapacitated",
    ):
        return True
    if cid in state.choice_targets:
        return True
    pa = state.party_action
    if pa is not None and pa.kind == "invite" and (
        not pa.target_character_ids or cid in pa.target_character_ids
    ):
        return True
    return False


def _resolve_narrator_phase5(
    *,
    prior_parties: Sequence[PartyRecord],
    start_location_id: str,
    new_player_location_id: str,
    all_character_locations: Mapping[str, str],
    turn_id: str,
    names: Mapping[str, str],
    rng: random.Random | None,
    edges: Sequence[LocationEdge] | None,
    valid_location_ids: set[str] | None,
    updated_char_plans_out: dict[str, MovementPlan | None] | None,
    world_timestamp: str | None,
    end_locs: dict[str, str],
) -> tuple[list[PartyRecord], dict[str, str], PartyEventDelta | None]:
    split_transfers: dict[str, MovementPlan] = {}
    if new_player_location_id != start_location_id:
        player_party = get_player_party(prior_parties)
        co_located_party_npcs = (
            set(player_party.member_ids) - {USER_PARTY_MEMBER_ID}
            if player_party is not None and player_party.location_id == start_location_id
            else set()
        )
        for cid in co_located_party_npcs:
            if all_character_locations.get(cid, start_location_id) == start_location_id:
                end_locs[cid] = new_player_location_id
    member_locs = {**end_locs, USER_PARTY_MEMBER_ID: new_player_location_id}
    reconciled = reconcile_parties_strict_colocation(
        prior_parties,
        member_locs,
        turn_id=turn_id,
        name_map=names,
        rng=rng,
        split_plan_transfers_out=split_transfers,
    )
    if updated_char_plans_out is not None and split_transfers:
        eff_valid = valid_location_ids if valid_location_ids is not None else set(end_locs.values())
        for cid, t_plan in split_transfers.items():
            updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                t_plan,
                end_locs.get(cid, start_location_id),
                edges or (),
                valid_location_ids=eff_valid,
                player_location_id=new_player_location_id,
                force_resume=True,
                world_timestamp=world_timestamp,
            )
    return reconciled, end_locs, None


def _apply_phase5_party_action(
    working_parties: list[PartyRecord],
    *,
    party_action: PartyActionSpec | None,
    start_location_id: str,
    all_character_locations: Mapping[str, str],
    in_transit_ids: set[str],
    cognitions: Mapping[str, CognitionBlock],
    turn_id: str,
    names: Mapping[str, str],
    rng: random.Random | None,
    split_transfers: dict[str, MovementPlan],
) -> tuple[list[PartyRecord], PartyEventDelta | None]:
    if party_action is None:
        return working_parties, None
    if party_action.kind == "invite":
        current_player_party = get_player_party(working_parties)
        already_in_party = set(current_player_party.member_ids) if current_player_party else set()
        target_ids = list(party_action.target_character_ids)
        if not target_ids:
            target_ids = [
                cid
                for cid, loc_id in all_character_locations.items()
                if loc_id == start_location_id
                and cid not in already_in_party
                and cid not in in_transit_ids
            ]
        outcomes: list[PartyInviteOutcome] = []
        accepted_ids: list[str] = []
        for tid in target_ids:
            if tid in already_in_party or tid in in_transit_ids:
                continue
            cog = cognitions.get(tid)
            decision: PartyInviteDecision = (
                "accept"
                if cog is not None and not cog.skipped and cog.party_invite_decision == "accept"
                else "refuse"
            )
            reason = (cog.want or cog.feeling or "").strip()[:160] if cog else ""
            outcomes.append(
                PartyInviteOutcome(
                    character_id=tid,
                    character_name=names.get(tid, tid),
                    decision=decision,
                    reason=reason,
                )
            )
            if decision == "accept":
                accepted_ids.append(tid)
        return apply_party_invite_acceptances(
            working_parties,
            accepted_ids=accepted_ids,
            outcomes=outcomes,
            active_location_id=start_location_id,
            turn_id=turn_id,
            name_map=names,
            rng=rng,
            split_plan_transfers_out=split_transfers,
        )
    if party_action.kind == "leave":
        return apply_party_leave(
            working_parties,
            active_location_id=start_location_id,
            turn_id=turn_id,
            name_map=names,
            rng=rng,
        )
    if party_action.kind == "kick":
        return apply_party_kick(
            working_parties,
            party_action.target_character_ids,
            name_map=names,
        )
    player_party = get_player_party(working_parties)
    if player_party is not None:
        return apply_party_disband(working_parties, player_party.id)
    return working_parties, PartyEventDelta(action_kind="disband")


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
    stepped_loc, stepped_plan, step_events = execute_excused_departure_step(
        unit_kind=depart_unit_kind,
        unit_id=depart_unit_id,
        unit_name=depart_unit_name,
        party_id=npc_party.id if is_multi else None,
        character_id=None if is_multi else lid,
        current_location_id=state.start_location_id,
        plan=npc_party.movement_plan,
        edges=state.eff_edges,
        valid_location_ids=state.eff_valid,
        location_names=state.loc_names,
        turn_elapsed_minutes=state.turn_elapsed_minutes,
        player_location_id=state.new_player_location_id,
        prev_world_timestamp=state.excuse_anchor_ts,
        new_world_timestamp=state.world_timestamp or state.excuse_anchor_ts,
    )
    if stepped_loc == state.start_location_id and not stepped_plan.in_transit:
        return False

    state.excused_handled_cids.update(npc_party.member_ids)
    state.stayed_behind_ids.extend(staying_members)
    for mid in departing_members:
        state.end_locs[mid] = stepped_loc
    for mid in staying_members:
        state.end_locs[mid] = state.start_location_id
    if stepped_plan.in_transit:
        state.excused_in_transit_char_ids.update(departing_members)
    state.excused_departure_events.extend(step_events)

    if is_multi:
        state.excused_departed_party_ids.add(npc_party.id)
        state.excused_departed_char_ids.update(departing_members)
        partitioned_working_parties.append(
            npc_party.model_copy(
                update={
                    "member_ids": departing_members,
                    "name": npc_party.name or default_party_name(departing_members, state.names),
                    "location_id": stepped_loc,
                    "movement_plan": stepped_plan,
                }
            )
        )
        if len(staying_members) >= 2:
            partitioned_working_parties.append(
                PartyRecord(
                    id=f"party_{uuid.uuid4().hex[:8]}",
                    name=default_party_name(staying_members, state.names),
                    member_ids=staying_members,
                    leader_id=elect_party_leader(staying_members, rng=state.rng),
                    location_id=state.start_location_id,
                    shared_goal=npc_party.shared_goal,
                    formed_at_turn_id=state.turn_id,
                    movement_plan=None,
                )
            )
    else:
        state.excused_departed_char_ids.add(lid)
        state.excused_solo_updates[lid] = stepped_plan
        if len(staying_members) >= 2:
            partitioned_working_parties.append(
                PartyRecord(
                    id=npc_party.id,
                    name=default_party_name(staying_members, state.names),
                    member_ids=staying_members,
                    leader_id=elect_party_leader(staying_members, rng=state.rng),
                    location_id=state.start_location_id,
                    shared_goal=npc_party.shared_goal,
                    formed_at_turn_id=npc_party.formed_at_turn_id or state.turn_id,
                    movement_plan=None,
                )
            )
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
        ):
            continue
        party = find_member_party(working_parties, cid)
        intent = _intent_for(state.cognitions, cid)
        c_trans, c_target = _delta_location_transition(state.char_deltas.get(cid))

        if party is not None and USER_PARTY_MEMBER_ID in party.member_ids:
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
            if state.player_moved and intent == "follow_player":
                state.end_locs[cid] = state.new_player_location_id
                state.followed_player_ids.append(cid)
            elif l_dest != state.start_location_id:
                if intent == "stay_behind":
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
                if intent == "follow_player":
                    state.end_locs[cid] = state.new_player_location_id
                    state.followed_player_ids.append(cid)
                else:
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
                    stepped_loc, stepped_plan, step_events = execute_excused_departure_step(
                        unit_kind="solo",
                        unit_id=cid,
                        unit_name=state.names.get(cid, cid),
                        party_id=None,
                        character_id=cid,
                        current_location_id=state.start_location_id,
                        plan=prior_c_plan,
                        edges=state.eff_edges,
                        valid_location_ids=state.eff_valid,
                        location_names=state.loc_names,
                        turn_elapsed_minutes=state.turn_elapsed_minutes,
                        player_location_id=state.new_player_location_id,
                        prev_world_timestamp=state.excuse_anchor_ts,
                        new_world_timestamp=state.world_timestamp or state.excuse_anchor_ts,
                    )
                    if stepped_loc != state.start_location_id or stepped_plan.in_transit:
                        state.end_locs[cid] = stepped_loc
                        state.excused_departed_char_ids.add(cid)
                        state.excused_solo_updates[cid] = stepped_plan
                        if stepped_plan.in_transit:
                            state.excused_in_transit_char_ids.add(cid)
                        state.excused_departure_events.extend(step_events)
                        continue
                state.end_locs[cid] = state.start_location_id
            elif c_trans == "move_to_neighbor" and c_target in state.valid_neighbor_ids:
                state.end_locs[cid] = str(c_target)
            else:
                state.end_locs[cid] = state.start_location_id


def _reroute_phase5_movement_plans(
    reconciled: list[PartyRecord],
    state: _Phase5ResolutionState,
    *,
    prior_by_id: dict[str, PartyRecord],
    split_transfers: dict[str, MovementPlan],
    prior_char_movement_plans: Mapping[str, MovementPlan | None] | None,
    updated_char_plans_out: dict[str, MovementPlan | None] | None,
) -> list[PartyRecord]:
    eff_valid = state.eff_valid
    if state.eff_edges:
        rerouted_parties: list[PartyRecord] = []
        for rp in reconciled:
            prev_rp = prior_by_id.get(rp.id)
            if (
                USER_PARTY_MEMBER_ID not in rp.member_ids
                and rp.id not in state.excused_departed_party_ids
                and rp.movement_plan is not None
                and prev_rp is not None
                and rp.location_id != prev_rp.location_id
            ):
                next_plan = reroute_movement_plan_after_relocation(
                    rp.movement_plan,
                    rp.location_id,
                    state.eff_edges,
                    valid_location_ids=eff_valid,
                    player_location_id=state.new_player_location_id,
                    world_timestamp=state.world_timestamp,
                )
                rerouted_parties.append(rp.model_copy(update={"movement_plan": next_plan}))
            else:
                rerouted_parties.append(rp)
        reconciled = rerouted_parties

    if updated_char_plans_out is not None and (
        prior_char_movement_plans is not None or split_transfers or state.excused_solo_updates
    ):
        reconciled_by_member: dict[str, PartyRecord] = {}
        for rp in reconciled:
            for mid in rp.member_ids:
                if mid != USER_PARTY_MEMBER_ID:
                    reconciled_by_member[mid] = rp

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
                if USER_PARTY_MEMBER_ID in cur_party.member_ids:
                    if prior_plan is not None:
                        updated_char_plans_out[cid] = _pause_plan_in_player_party(prior_plan)
                elif prior_plan is not None:
                    updated_char_plans_out[cid] = None
            elif cid in split_transfers:
                updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                    split_transfers[cid],
                    state.end_locs.get(cid, state.new_player_location_id),
                    state.eff_edges,
                    valid_location_ids=eff_valid,
                    player_location_id=state.new_player_location_id,
                    force_resume=True,
                    world_timestamp=state.world_timestamp,
                )
            elif prior_plan is not None and prior_plan.status == "paused_in_player_party":
                updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                    prior_plan,
                    state.end_locs.get(cid, state.start_location_id),
                    state.eff_edges,
                    valid_location_ids=eff_valid,
                    player_location_id=state.new_player_location_id,
                    force_resume=True,
                    world_timestamp=state.world_timestamp,
                )
            elif (
                prior_plan is not None
                and state.eff_edges
                and cid in state.end_locs
                and state.end_locs[cid] != state.all_character_locations.get(cid, state.start_location_id)
            ):
                updated_char_plans_out[cid] = reroute_movement_plan_after_relocation(
                    prior_plan,
                    state.end_locs[cid],
                    state.eff_edges,
                    valid_location_ids=eff_valid,
                    player_location_id=state.new_player_location_id,
                    world_timestamp=state.world_timestamp,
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
        if USER_PARTY_MEMBER_ID not in p.member_ids
        and p.location_id == state.start_location_id
        and not (p.movement_plan is not None and p.movement_plan.in_transit)
    ]
    npc_leader_dest: dict[str, str] = {}
    partitioned_working_parties: list[PartyRecord] = []
    npc_parties_handled_as_excused: set[str] = set()

    for npc_party in npc_parties_at_start:
        if _try_excused_npc_party_departure(npc_party, state, partitioned_working_parties):
            npc_parties_handled_as_excused.add(npc_party.id)
            continue
        lid = npc_party.leader_id
        l_intent = _intent_for(state.cognitions, lid)
        l_trans, l_target = _delta_location_transition(state.char_deltas.get(lid))
        if state.player_moved and l_intent == "follow_player":
            l_dest = state.new_player_location_id
            state.followed_player_ids.append(lid)
        elif (
            not state.player_moved
            and l_trans == "move_to_neighbor"
            and l_target in state.valid_neighbor_ids
        ):
            l_dest = str(l_target)
        else:
            l_dest = state.start_location_id
            if state.player_moved:
                state.stayed_behind_ids.append(lid)
        npc_leader_dest[npc_party.id] = l_dest
        state.end_locs[lid] = l_dest

    pre_partition_working_ids = {p.id for p in working_parties}
    if npc_parties_handled_as_excused:
        working_parties = [
            p for p in working_parties if p.id not in npc_parties_handled_as_excused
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
) -> tuple[list[PartyRecord], dict[str, str], PartyEventDelta | None]:
    """Resolve authoritative Phase 5 member locations and Model 1 party state."""
    names = name_map or {}
    end_locs: dict[str, str] = dict(all_character_locations)
    in_transit_ids = get_in_transit_character_ids(prior_parties)
    for cid, c_plan in (prior_char_movement_plans or {}).items():
        if c_plan is not None and c_plan.in_transit:
            in_transit_ids.add(cid)

    if is_narrator_turn:
        return _resolve_narrator_phase5(
            prior_parties=prior_parties,
            start_location_id=start_location_id,
            new_player_location_id=new_player_location_id,
            all_character_locations=all_character_locations,
            turn_id=turn_id,
            names=names,
            rng=rng,
            edges=edges,
            valid_location_ids=valid_location_ids,
            updated_char_plans_out=updated_char_plans_out,
            world_timestamp=world_timestamp,
            end_locs=end_locs,
        )

    split_transfers: dict[str, MovementPlan] = {}
    working_parties, event_delta = _apply_phase5_party_action(
        list(prior_parties),
        party_action=party_action,
        start_location_id=start_location_id,
        all_character_locations=all_character_locations,
        in_transit_ids=in_transit_ids,
        cognitions=cognitions,
        turn_id=turn_id,
        names=names,
        rng=rng,
        split_transfers=split_transfers,
    )

    eff_valid_pre = (
        valid_location_ids
        if valid_location_ids is not None
        else (set(end_locs.values()) | set(valid_neighbor_ids))
    )
    state = _Phase5ResolutionState(
        start_location_id=start_location_id,
        new_player_location_id=new_player_location_id,
        player_moved=new_player_location_id != start_location_id,
        all_character_locations=all_character_locations,
        cognitions=cognitions,
        char_deltas=char_deltas,
        valid_neighbor_ids=valid_neighbor_ids,
        party_action=party_action,
        turn_id=turn_id,
        names=names,
        loc_names=location_names or {},
        rng=rng,
        eff_edges=edges or (),
        eff_valid=eff_valid_pre,
        world_timestamp=world_timestamp,
        excuse_anchor_ts=prev_world_timestamp or world_timestamp,
        turn_elapsed_minutes=turn_elapsed_minutes,
        prev_physical_stances=prev_physical_stances,
        choice_targets=choice_target_ids or set(),
        in_transit_ids=in_transit_ids,
        end_locs=end_locs,
    )

    working_parties, npc_leader_dest, pre_partition_working_ids = _resolve_npc_parties_at_start(
        working_parties, state
    )

    _resolve_co_located_character_destinations(
        working_parties, state, npc_leader_dest, prior_char_movement_plans
    )

    member_locs_final = {**state.end_locs, USER_PARTY_MEMBER_ID: new_player_location_id}
    reconciled = reconcile_parties_strict_colocation(
        working_parties,
        member_locs_final,
        turn_id=turn_id,
        name_map=names,
        rng=rng,
        split_plan_transfers_out=split_transfers,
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
