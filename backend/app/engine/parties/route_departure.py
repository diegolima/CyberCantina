"""Armed Mode 1 Route departure eligibility, suppression guards, and Phase 5 execution."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
import html
import random
from typing import Literal
import uuid

from app.engine.movement import compute_shortest_path, execute_route_departure_step
from app.engine.parties.lifecycle import default_party_name, elect_party_leader
from app.schemas.actor_identity import party_contains_controlled_actor
from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    PartyActionSpec,
    PartyRecord,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    is_plan_paused_in_party,
)
from app.schemas.turn import ChoiceResolution, PreTurnAnalysis
from app.schemas.world import LocationEdge


def disarm_route_departure(plan: MovementPlan | None) -> MovementPlan | None:
    """Clear the one-shot `depart_next_turn` flag on a MovementPlan if set."""
    if plan is None or not plan.depart_next_turn:
        return plan
    return plan.model_copy(update={"depart_next_turn": False})


def is_unit_eligible_for_armed_route_departure(
    plan: MovementPlan | None,
    *,
    current_location_id: str,
    world_edges: Sequence[LocationEdge] = (),
    valid_location_ids: set[str] | None = None,
    non_secret_reachable_location_ids: set[str] | None = None,
) -> tuple[bool, str | None, str | None, bool]:
    """Return `(eligible, target_location_id, stop_label, is_secret_target)` for an armed Route."""
    if (
        plan is None
        or not plan.route_stops
        or not plan.depart_next_turn
        or plan.in_transit
        or is_plan_paused_in_party(plan)
        or plan.status != "paused_on_scene"
        or plan.dwell_remaining_minutes > 1e-9
    ):
        return False, None, None, False

    targets = list(plan.target_location_ids)
    if not targets:
        return False, None, None, False
    idx = plan.target_index if 0 <= plan.target_index < len(targets) else 0
    target_loc = targets[idx]
    stop_label = plan.route_stops[idx].label if idx < len(plan.route_stops) else None
    if not target_loc or target_loc == SECRET_ROUTINE_LOCATION_SENTINEL:
        return False, None, None, target_loc == SECRET_ROUTINE_LOCATION_SENTINEL
    if target_loc == current_location_id:
        return False, None, None, False
    if valid_location_ids is not None and target_loc not in valid_location_ids:
        return False, None, None, False

    path_res = compute_shortest_path(
        current_location_id,
        target_loc,
        world_edges,
        known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links,
        unit_speed_modifier=plan.unit_speed_modifier,
    )
    if path_res is None or len(path_res[0]) < 2:
        return False, None, None, False

    first_hop = path_res[0][1]
    is_secret = bool(
        non_secret_reachable_location_ids is not None
        and (
            target_loc not in non_secret_reachable_location_ids
            or first_hop not in non_secret_reachable_location_ids
        )
    )
    return True, target_loc, stop_label, is_secret


def is_route_departure_suppressed(
    character_id: str,
    *,
    physical_stance: str | None,
    pre_turn: PreTurnAnalysis | None = None,
    choice_resolution: ChoiceResolution | None = None,
    choice_targets: set[str] | None = None,
    party_action: PartyActionSpec | None = None,
    is_narrator: bool = False,
    autonomy_stance: str | None = None,
) -> bool:
    """Return True if a character's armed Route departure must be suppressed (and disarmed)."""
    if physical_stance in ("restrained", "incapacitated") or autonomy_stance == "cautious":
        return True
    if is_narrator:
        return False
    if choice_resolution is not None or (
        choice_targets is not None and character_id in choice_targets
    ):
        return True
    eff_pa = party_action if party_action is not None else (pre_turn.party_action if pre_turn else None)
    if eff_pa is not None and eff_pa.kind == "invite" and (
        not eff_pa.target_character_ids or character_id in eff_pa.target_character_ids
    ):
        return True
    return False


def format_route_departure_destination(
    target_location_id: str | None,
    stop_label: str | None,
    is_secret_target: bool,
    loc_names: Mapping[str, str] | None,
) -> str:
    """Render an HTML-safe, Player-Mode-redacted destination label for Zone 3/4 directives."""
    if is_secret_target or not target_location_id:
        return "an undisclosed destination"
    loc_str = html.escape((loc_names or {}).get(target_location_id, target_location_id), quote=False)
    safe_lbl = html.escape(" ".join(str(stop_label).split()), quote=False) if stop_label else None
    return f"{safe_lbl} at {loc_str}" if safe_lbl else loc_str


@dataclass
class ArmedPartyRouteResult:
    handled: bool
    disarmed_party: PartyRecord | None = None
    partitioned_parties: list[PartyRecord] = field(default_factory=list)
    departed_party_id: str | None = None
    departed_char_ids: set[str] = field(default_factory=set)
    in_transit_char_ids: set[str] = field(default_factory=set)
    end_locs: dict[str, str] = field(default_factory=dict)
    followed_player_ids: list[str] = field(default_factory=list)
    stayed_behind_ids: list[str] = field(default_factory=list)
    solo_update: tuple[str, MovementPlan | None] | None = None
    events: list[MovementEvent] = field(default_factory=list)


def run_armed_npc_party_route_departure(
    npc_party: PartyRecord,
    *,
    start_location_id: str,
    new_player_location_id: str,
    player_moved: bool,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    loc_names: Mapping[str, str],
    turn_elapsed_minutes: float,
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
    names: Mapping[str, str],
    rng: random.Random | None,
    turn_id: str,
    in_transit_ids: set[str],
    is_suppressed: Callable[[str], bool],
    is_following_player: Callable[[str], bool],
) -> ArmedPartyRouteResult:
    """Execute or disarm an armed Mode 1 Route departure for a co-located NPC party."""
    plan = npc_party.movement_plan
    if plan is None or not plan.route_stops or not plan.depart_next_turn:
        return ArmedPartyRouteResult(handled=False)

    lid = npc_party.leader_id
    eligible, _, _, _ = is_unit_eligible_for_armed_route_departure(
        plan,
        current_location_id=start_location_id,
        world_edges=edges,
        valid_location_ids=valid_location_ids,
    )
    if not eligible or is_suppressed(lid):
        return ArmedPartyRouteResult(
            handled=False,
            disarmed_party=npc_party.model_copy(update={"movement_plan": disarm_route_departure(plan)}),
        )

    departing_members: list[str] = [lid]
    staying_members: list[str] = []
    following_members: list[str] = []
    for mid in npc_party.member_ids:
        if mid == lid:
            continue
        if player_moved and is_following_player(mid):
            following_members.append(mid)
        elif mid in in_transit_ids or is_suppressed(mid):
            staying_members.append(mid)
        else:
            departing_members.append(mid)

    is_multi = len(departing_members) >= 2
    depart_unit_kind: Literal["party", "solo"] = "party" if is_multi else "solo"
    depart_unit_id = npc_party.id if is_multi else lid
    depart_unit_name = (
        (npc_party.name or default_party_name(departing_members, names))
        if is_multi
        else names.get(lid, lid)
    )
    stepped_loc, stepped_plan, step_events = execute_route_departure_step(
        unit_kind=depart_unit_kind,
        unit_id=depart_unit_id,
        unit_name=depart_unit_name,
        party_id=npc_party.id if is_multi else None,
        character_id=None if is_multi else lid,
        current_location_id=start_location_id,
        plan=plan,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=loc_names,
        turn_elapsed_minutes=turn_elapsed_minutes,
        player_location_id=new_player_location_id,
        prev_world_timestamp=prev_world_timestamp,
        new_world_timestamp=new_world_timestamp,
    )
    is_stepped_in_transit = stepped_plan is not None and stepped_plan.in_transit
    if stepped_loc == start_location_id and not is_stepped_in_transit:
        return ArmedPartyRouteResult(
            handled=False,
            disarmed_party=npc_party.model_copy(update={"movement_plan": disarm_route_departure(plan)}),
        )

    return build_departing_npc_party_result(
        npc_party,
        start_location_id=start_location_id,
        new_player_location_id=new_player_location_id,
        player_moved=player_moved,
        stepped_loc=stepped_loc,
        stepped_plan=stepped_plan,
        step_events=step_events,
        departing_members=departing_members,
        staying_members=staying_members,
        following_members=following_members,
        names=names,
        rng=rng,
        turn_id=turn_id,
    )


def build_departing_npc_party_result(
    npc_party: PartyRecord,
    *,
    start_location_id: str,
    new_player_location_id: str,
    player_moved: bool,
    stepped_loc: str,
    stepped_plan: MovementPlan | None,
    step_events: list[MovementEvent],
    departing_members: list[str],
    staying_members: list[str],
    following_members: list[str],
    names: Mapping[str, str],
    rng: random.Random | None,
    turn_id: str,
) -> ArmedPartyRouteResult:
    """Build partitioned party/solo updates for a departing NPC party (Mode 1 or Mode 2)."""
    lid = npc_party.leader_id
    is_multi = len(departing_members) >= 2
    is_stepped_in_transit = stepped_plan is not None and stepped_plan.in_transit
    end_locs: dict[str, str] = {}
    for mid in departing_members:
        end_locs[mid] = stepped_loc
    for mid in staying_members:
        end_locs[mid] = start_location_id
    for mid in following_members:
        end_locs[mid] = new_player_location_id

    partitioned: list[PartyRecord] = []
    departed_party_id: str | None = None
    solo_update: tuple[str, MovementPlan | None] | None = None
    if is_multi:
        departed_party_id = npc_party.id
        partitioned.append(
            npc_party.model_copy(
                update={
                    "member_ids": departing_members,
                    "name": npc_party.name or default_party_name(departing_members, names),
                    "location_id": stepped_loc,
                    "movement_plan": stepped_plan,
                }
            )
        )
        if len(staying_members) >= 2:
            partitioned.append(
                PartyRecord(
                    id=f"party_{uuid.uuid4().hex[:8]}",
                    name=default_party_name(staying_members, names),
                    member_ids=staying_members,
                    leader_id=elect_party_leader(staying_members, rng=rng),
                    location_id=start_location_id,
                    shared_goal=npc_party.shared_goal,
                    formed_at_turn_id=turn_id,
                    movement_plan=None,
                )
            )
    else:
        solo_update = (lid, stepped_plan)
        if len(staying_members) >= 2:
            partitioned.append(
                PartyRecord(
                    id=npc_party.id,
                    name=default_party_name(staying_members, names),
                    member_ids=staying_members,
                    leader_id=elect_party_leader(staying_members, rng=rng),
                    location_id=start_location_id,
                    shared_goal=npc_party.shared_goal,
                    formed_at_turn_id=npc_party.formed_at_turn_id or turn_id,
                    movement_plan=None,
                )
            )

    return ArmedPartyRouteResult(
        handled=True,
        partitioned_parties=partitioned,
        departed_party_id=departed_party_id,
        departed_char_ids=set(departing_members),
        in_transit_char_ids=set(departing_members) if is_stepped_in_transit else set(),
        end_locs=end_locs,
        followed_player_ids=following_members,
        stayed_behind_ids=list(staying_members),
        solo_update=solo_update,
        events=step_events,
    )


def run_armed_solo_route_departure(
    character_id: str,
    *,
    plan: MovementPlan,
    start_location_id: str,
    new_player_location_id: str,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    loc_names: Mapping[str, str],
    turn_elapsed_minutes: float,
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
    unit_name: str,
    suppressed: bool,
) -> tuple[bool, str, MovementPlan | None, list[MovementEvent]]:
    """Execute or disarm an armed Mode 1 Route departure for a co-located solo NPC."""
    if suppressed:
        return False, start_location_id, disarm_route_departure(plan), []
    eligible, _, _, _ = is_unit_eligible_for_armed_route_departure(
        plan,
        current_location_id=start_location_id,
        world_edges=edges,
        valid_location_ids=valid_location_ids,
    )
    if not eligible:
        return False, start_location_id, disarm_route_departure(plan), []
    stepped_loc, stepped_plan, step_events = execute_route_departure_step(
        unit_kind="solo",
        unit_id=character_id,
        unit_name=unit_name,
        party_id=None,
        character_id=character_id,
        current_location_id=start_location_id,
        plan=plan,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=loc_names,
        turn_elapsed_minutes=turn_elapsed_minutes,
        player_location_id=new_player_location_id,
        prev_world_timestamp=prev_world_timestamp,
        new_world_timestamp=new_world_timestamp,
    )
    is_stepped_in_transit = stepped_plan is not None and stepped_plan.in_transit
    if is_stepped_in_transit:
        pass
    elif stepped_loc == start_location_id:
        return False, start_location_id, disarm_route_departure(plan), []
    return True, stepped_loc, stepped_plan, step_events


def apply_armed_party_route_result(
    npc_party: PartyRecord,
    res: ArmedPartyRouteResult,
    state: object,
    partitioned_working_parties: list[PartyRecord],
    handled_party_ids: set[str],
) -> None:
    """Apply an executed `ArmedPartyRouteResult` onto Phase 5 resolution state."""
    state.excused_handled_cids.update(npc_party.member_ids)  # type: ignore[attr-defined]
    state.stayed_behind_ids.extend(res.stayed_behind_ids)  # type: ignore[attr-defined]
    for fid in res.followed_player_ids:
        if fid not in state.followed_player_ids:  # type: ignore[attr-defined]
            state.followed_player_ids.append(fid)  # type: ignore[attr-defined]
    state.end_locs.update(res.end_locs)  # type: ignore[attr-defined]
    state.excused_in_transit_char_ids.update(res.in_transit_char_ids)  # type: ignore[attr-defined]
    state.excused_departed_char_ids.update(res.departed_char_ids)  # type: ignore[attr-defined]
    if res.departed_party_id:
        state.excused_departed_party_ids.add(res.departed_party_id)  # type: ignore[attr-defined]
    if res.solo_update is not None:
        cid_u, plan_u = res.solo_update
        state.excused_solo_updates[cid_u] = plan_u  # type: ignore[attr-defined]
    state.excused_departure_events.extend(res.events)  # type: ignore[attr-defined]
    partitioned_working_parties.extend(res.partitioned_parties)
    handled_party_ids.add(npc_party.id)


def apply_armed_solo_route_step(
    cid: str,
    plan: MovementPlan,
    state: object,
    *,
    suppressed: bool,
) -> bool:
    """Execute or disarm an armed solo Route departure and update Phase 5 state."""
    handled, stepped_loc, stepped_plan, step_events = run_armed_solo_route_departure(
        cid,
        plan=plan,
        start_location_id=state.start_location_id,  # type: ignore[attr-defined]
        new_player_location_id=state.new_player_location_id,  # type: ignore[attr-defined]
        edges=state.eff_edges,  # type: ignore[attr-defined]
        valid_location_ids=state.eff_valid,  # type: ignore[attr-defined]
        loc_names=state.loc_names,  # type: ignore[attr-defined]
        turn_elapsed_minutes=state.turn_elapsed_minutes,  # type: ignore[attr-defined]
        prev_world_timestamp=state.excuse_anchor_ts,  # type: ignore[attr-defined]
        new_world_timestamp=state.world_timestamp or state.excuse_anchor_ts,  # type: ignore[attr-defined]
        unit_name=state.names.get(cid, cid),  # type: ignore[attr-defined]
        suppressed=suppressed,
    )
    if handled:
        state.end_locs[cid] = stepped_loc  # type: ignore[attr-defined]
        state.excused_departed_char_ids.add(cid)  # type: ignore[attr-defined]
        state.excused_solo_updates[cid] = stepped_plan  # type: ignore[attr-defined]
        if stepped_plan is not None and stepped_plan.in_transit:
            state.excused_in_transit_char_ids.add(cid)  # type: ignore[attr-defined]
        state.excused_departure_events.extend(step_events)  # type: ignore[attr-defined]
        return True
    state.excused_solo_updates[cid] = stepped_plan  # type: ignore[attr-defined]
    return False


def resolve_narrator_armed_route_departures(
    prior_parties: Sequence[PartyRecord],
    state: object,
    *,
    followed_set: set[str],
    prior_char_movement_plans: Mapping[str, MovementPlan | None] | None,
    is_suppressed: Callable[[str], bool],
    is_following_player: Callable[[str], bool],
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> list[PartyRecord]:
    """Execute or disarm armed Route departures for co-located NPC parties & solos on Narrator turns."""
    handled_party_ids: set[str] = set()
    partitioned_working_parties: list[PartyRecord] = []
    disarmed_party_updates: dict[str, PartyRecord] = {}
    for p in prior_parties:
        if (
            party_contains_controlled_actor(
                p.member_ids,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
            or p.location_id != state.start_location_id  # type: ignore[attr-defined]
            or (p.movement_plan and p.movement_plan.in_transit)
            or p.movement_plan is None
            or not p.movement_plan.depart_next_turn
        ):
            continue
        if p.leader_id in followed_set:
            disarmed_party_updates[p.id] = p.model_copy(
                update={"movement_plan": disarm_route_departure(p.movement_plan)}
            )
            continue
        res = run_armed_npc_party_route_departure(
            p,
            start_location_id=state.start_location_id,  # type: ignore[attr-defined]
            new_player_location_id=state.new_player_location_id,  # type: ignore[attr-defined]
            player_moved=state.player_moved,  # type: ignore[attr-defined]
            edges=state.eff_edges,  # type: ignore[attr-defined]
            valid_location_ids=state.eff_valid,  # type: ignore[attr-defined]
            loc_names=state.loc_names,  # type: ignore[attr-defined]
            turn_elapsed_minutes=state.turn_elapsed_minutes,  # type: ignore[attr-defined]
            prev_world_timestamp=state.excuse_anchor_ts,  # type: ignore[attr-defined]
            new_world_timestamp=state.world_timestamp or state.excuse_anchor_ts,  # type: ignore[attr-defined]
            names=state.names,  # type: ignore[attr-defined]
            rng=state.rng,  # type: ignore[attr-defined]
            turn_id=state.turn_id,  # type: ignore[attr-defined]
            in_transit_ids=state.in_transit_ids,  # type: ignore[attr-defined]
            is_suppressed=is_suppressed,
            is_following_player=is_following_player,
        )
        if res.handled:
            apply_armed_party_route_result(p, res, state, partitioned_working_parties, handled_party_ids)
        elif res.disarmed_party is not None:
            disarmed_party_updates[p.id] = res.disarmed_party

    working_parties = [
        disarmed_party_updates.get(p.id, p)
        for p in prior_parties
        if p.id not in handled_party_ids
    ] + partitioned_working_parties
    working_party_member_ids = {m for wp in working_parties for m in wp.member_ids}

    for cid, orig_loc in state.all_character_locations.items():  # type: ignore[attr-defined]
        if (
            orig_loc != state.start_location_id  # type: ignore[attr-defined]
            or cid in state.in_transit_ids  # type: ignore[attr-defined]
            or cid in state.excused_handled_cids  # type: ignore[attr-defined]
            or cid in followed_set
            or cid in working_party_member_ids
        ):
            continue
        prior_c_plan = (prior_char_movement_plans or {}).get(cid)
        if prior_c_plan is not None and prior_c_plan.depart_next_turn:
            apply_armed_solo_route_step(cid, prior_c_plan, state, suppressed=is_suppressed(cid))
    return working_parties


def try_armed_npc_party_start_departure(
    npc_party: PartyRecord,
    state: object,
    partitioned_working_parties: list[PartyRecord],
    handled_party_ids: set[str],
    disarmed_party_updates: dict[str, PartyRecord],
    *,
    is_suppressed: Callable[[str], bool],
    is_following_player: Callable[[str], bool],
) -> bool:
    """Attempt armed Route departure for a co-located NPC party; disarm on suppression/ineligibility."""
    res = run_armed_npc_party_route_departure(
        npc_party,
        start_location_id=state.start_location_id,  # type: ignore[attr-defined]
        new_player_location_id=state.new_player_location_id,  # type: ignore[attr-defined]
        player_moved=state.player_moved,  # type: ignore[attr-defined]
        edges=state.eff_edges,  # type: ignore[attr-defined]
        valid_location_ids=state.eff_valid,  # type: ignore[attr-defined]
        loc_names=state.loc_names,  # type: ignore[attr-defined]
        turn_elapsed_minutes=state.turn_elapsed_minutes,  # type: ignore[attr-defined]
        prev_world_timestamp=state.excuse_anchor_ts,  # type: ignore[attr-defined]
        new_world_timestamp=state.world_timestamp or state.excuse_anchor_ts,  # type: ignore[attr-defined]
        names=state.names,  # type: ignore[attr-defined]
        rng=state.rng,  # type: ignore[attr-defined]
        turn_id=state.turn_id,  # type: ignore[attr-defined]
        in_transit_ids=state.in_transit_ids,  # type: ignore[attr-defined]
        is_suppressed=is_suppressed,
        is_following_player=is_following_player,
    )
    if res.handled:
        apply_armed_party_route_result(
            npc_party, res, state, partitioned_working_parties, handled_party_ids
        )
        return True
    if res.disarmed_party is not None:
        disarmed_party_updates[npc_party.id] = res.disarmed_party
    return False
