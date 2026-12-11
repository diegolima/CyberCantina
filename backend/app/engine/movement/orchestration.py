"""Batch off-screen unit movement advancement, excused departures, and in-transit queries."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from app.engine.movement.advancement import advance_movement_plan
from app.engine.movement.appointment_lifecycle import (
    AppointmentOutcome,
    reconcile_appointment_lifecycles,
)
from app.engine.movement.appointment_replay import (
    apply_post_pass2_unpause,
    build_untouched_unit_traces,
    replay_released_units,
)
from app.engine.movement.appointment_trace import (
    AppointmentUnitMeta,
    TraceSink,
    build_player_trace,
    collect_appointment_relevant_unit_keys,
)
from app.engine.movement.appointments import reconcile_held_plan_appointments
from app.engine.movement.plan_builder import reroute_movement_plan_after_relocation
from app.engine.movement.routine_advancement import advance_routine_movement_plan
from app.engine.movement.routines import evaluate_routine_schedule_state
from app.engine.movement.routing import (
    MIN_EFFECTIVE_LEG_MINUTES,
    _MovementUnit,
    compute_shortest_path,
)
from app.engine.world_clock import parse_world_timestamp
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    PartyRecord,
    USER_PARTY_MEMBER_ID,
    is_plan_paused_in_party,
    pause_plan_in_party,
)
from app.schemas.world import LocationEdge, LocationNode


@dataclass(frozen=True)
class OffscreenAdvanceResult:
    """Full off-screen movement & appointment reconciliation result returned to the Clerk."""

    parties: list[PartyRecord]
    char_plans: dict[str, MovementPlan | None]
    moved_char_locations: dict[str, str]
    events: list[MovementEvent]
    appointment_outcomes: list[AppointmentOutcome]


def execute_excused_departure_step(
    *,
    unit_kind: Literal["party", "solo"],
    unit_id: str,
    unit_name: str,
    party_id: str | None,
    character_id: str | None,
    current_location_id: str,
    plan: MovementPlan,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    turn_elapsed_minutes: float,
    player_location_id: str | None,
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
) -> tuple[str, MovementPlan | None, list[MovementEvent]]:
    """Deterministically execute smart catch-up and step off-scene when an overdue Mode 2 unit excuses itself."""
    if (
        plan.route_stops
        or plan.mode != "routine"
        or (not plan.routine_entries and not plan.appointments)
        or is_plan_paused_in_party(plan)
    ):
        return current_location_id, plan, []
    anchor_ts = prev_world_timestamp or new_world_timestamp
    if parse_world_timestamp(anchor_ts) is None:
        return current_location_id, plan, []

    eff_elapsed = max(float(turn_elapsed_minutes or 0.0), MIN_EFFECTIVE_LEG_MINUTES)
    base_plan = plan.model_copy(
        update={
            "status": "dwelling" if plan.status == "paused_on_scene" else plan.status,
            "status_reason": None,
            "delayed_target_location_id": None,
            "delayed_target_time": None,
            "delayed_label": None,
            "intended_departure_time": None,
            "late_by_minutes": 0,
        }
    )
    anchor_cue = evaluate_routine_schedule_state(
        base_plan,
        current_location_id=current_location_id,
        world_timestamp=anchor_ts,
        edges=edges,
        valid_location_ids=valid_location_ids,
    )
    initial_first_hop: str | None = None
    if anchor_cue.target_location_id and anchor_cue.target_location_id != current_location_id:
        initial_path_res = compute_shortest_path(
            current_location_id,
            anchor_cue.target_location_id,
            edges,
            known_secret_links=base_plan.known_secret_links,
            bypass_blocked_links=base_plan.bypass_blocked_links,
            unit_speed_modifier=base_plan.unit_speed_modifier,
        )
        if initial_path_res and len(initial_path_res[0]) >= 2:
            initial_first_hop = initial_path_res[0][1]

    stepped_loc, stepped_plan, sub_events = advance_routine_movement_plan(
        unit_kind=unit_kind,
        unit_id=unit_id,
        unit_name=unit_name,
        party_id=party_id,
        character_id=character_id,
        current_location_id=current_location_id,
        plan=base_plan,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        elapsed_minutes=eff_elapsed,
        start_player_location_id=None,
        new_player_location_id=player_location_id,
        prev_world_timestamp=anchor_ts,
        new_world_timestamp=new_world_timestamp or anchor_ts,
        co_located_hold=False,
        allow_initial_co_located_departure=True,
    )
    if stepped_plan is None:
        return stepped_loc, None, sub_events
    if stepped_loc == current_location_id and not stepped_plan.in_transit:
        return stepped_loc, stepped_plan, sub_events

    still_at_origin_in_transit = (
        stepped_plan.in_transit
        and stepped_loc == current_location_id
        and len(stepped_plan.waypoints) >= 2
        and stepped_plan.waypoints[0] == current_location_id
    )
    first_hop = initial_first_hop or (
        stepped_plan.waypoints[1]
        if still_at_origin_in_transit
        else next(
            (ev.to_location_id for ev in sub_events if ev.to_location_id and ev.to_location_id != current_location_id),
            stepped_loc,
        )
    )
    next_wp = stepped_plan.waypoints[1] if still_at_origin_in_transit else None
    ratio = (
        next((ev.progress_ratio for ev in sub_events if ev.progress_ratio is not None), None)
        if still_at_origin_in_transit
        else None
    )
    if first_hop and first_hop != current_location_id:
        hop_label = location_names.get(first_hop, first_hop)
        note = f"{unit_name} excused themselves and headed toward {hop_label}."
    else:
        note = f"{unit_name} excused themselves and left."

    departure_ev = MovementEvent(
        unit_kind=unit_kind,
        unit_id=unit_id,
        unit_name=unit_name,
        party_id=party_id,
        character_id=character_id,
        kind="excused_departure",
        from_location_id=current_location_id,
        to_location_id=first_hop or stepped_loc,
        next_waypoint_id=next_wp,
        progress_ratio=ratio,
        note=note,
    )
    filtered_sub = [ev for ev in sub_events if ev.kind not in ("in_transit", "moved")]
    return stepped_loc, stepped_plan, [departure_ev, *filtered_sub]


def execute_route_departure_step(
    *,
    unit_kind: Literal["party", "solo"],
    unit_id: str,
    unit_name: str,
    party_id: str | None,
    character_id: str | None,
    current_location_id: str,
    plan: MovementPlan,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    turn_elapsed_minutes: float,
    player_location_id: str | None,
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
) -> tuple[str, MovementPlan | None, list[MovementEvent]]:
    """Deterministically execute an armed Mode 1 Route departure onto its outgoing edge."""
    if (
        not plan.route_stops
        or not plan.depart_next_turn
        or is_plan_paused_in_party(plan)
        or plan.in_transit
        or plan.dwell_remaining_minutes > 1e-9
        or plan.status in ("arrived", "blocked")
    ):
        return current_location_id, plan, []
    targets = list(plan.target_location_ids)
    if not targets:
        return current_location_id, plan.model_copy(update={"depart_next_turn": False}), []
    idx = plan.target_index if 0 <= plan.target_index < len(targets) else 0
    goal = targets[idx]
    if goal not in valid_location_ids or goal == current_location_id:
        return current_location_id, plan.model_copy(update={"depart_next_turn": False}), []
    initial_path_res = compute_shortest_path(
        current_location_id,
        goal,
        edges,
        known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links,
        unit_speed_modifier=plan.unit_speed_modifier,
    )
    if initial_path_res is None or len(initial_path_res[0]) < 2:
        return current_location_id, plan.model_copy(update={"depart_next_turn": False}), []
    initial_first_hop = initial_path_res[0][1]

    eff_elapsed = max(float(turn_elapsed_minutes or 0.0), MIN_EFFECTIVE_LEG_MINUTES)
    base_plan = plan.model_copy(
        update={
            "status": "moving",
            "depart_next_turn": False,
            "status_reason": None,
        }
    )
    stepped_loc, stepped_plan, sub_events = advance_movement_plan(
        unit_kind=unit_kind,
        unit_id=unit_id,
        unit_name=unit_name,
        party_id=party_id,
        character_id=character_id,
        current_location_id=current_location_id,
        plan=base_plan,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        elapsed_minutes=eff_elapsed,
        start_player_location_id=None,
        new_player_location_id=player_location_id,
        prev_world_timestamp=prev_world_timestamp,
        new_world_timestamp=new_world_timestamp,
        co_located_hold=False,
        allow_initial_co_located_departure=True,
    )
    if stepped_loc == current_location_id and not (
        stepped_plan is not None and stepped_plan.in_transit
    ):
        return stepped_loc, stepped_plan, sub_events

    still_at_origin_in_transit = bool(
        stepped_plan is not None
        and stepped_plan.in_transit
        and stepped_loc == current_location_id
        and len(stepped_plan.waypoints) >= 2
        and stepped_plan.waypoints[0] == current_location_id
    )
    first_hop = initial_first_hop or (
        stepped_plan.waypoints[1]
        if (still_at_origin_in_transit and stepped_plan is not None)
        else next(
            (ev.to_location_id for ev in sub_events if ev.to_location_id and ev.to_location_id != current_location_id),
            stepped_loc,
        )
    )
    next_wp = (
        stepped_plan.waypoints[1]
        if (still_at_origin_in_transit and stepped_plan is not None)
        else None
    )
    ratio = (
        next((ev.progress_ratio for ev in sub_events if ev.progress_ratio is not None), None)
        if still_at_origin_in_transit
        else None
    )
    if first_hop and first_hop != current_location_id:
        hop_label = location_names.get(first_hop, first_hop)
        note = f"{unit_name} departed toward {hop_label}."
    else:
        note = f"{unit_name} departed."

    departure_ev = MovementEvent(
        unit_kind=unit_kind,
        unit_id=unit_id,
        unit_name=unit_name,
        party_id=party_id,
        character_id=character_id,
        kind="route_departure",
        from_location_id=current_location_id,
        to_location_id=first_hop or stepped_loc,
        next_waypoint_id=next_wp,
        progress_ratio=ratio,
        note=note,
    )
    filtered_sub = [ev for ev in sub_events if ev.kind not in ("in_transit", "moved")]
    return stepped_loc, stepped_plan, [departure_ev, *filtered_sub]


def _unpause_plan_after_player_exit(
    plan: MovementPlan | None,
    unit_location_id: str,
    *,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    new_player_location_id: str | None,
    new_world_timestamp: str | None,
) -> MovementPlan | None:
    if (
        plan is None
        or plan.status != "paused_on_scene"
        or new_player_location_id is None
        or unit_location_id == new_player_location_id
    ):
        return plan
    if plan.mode == "routine" and not plan.route_stops:
        return reroute_movement_plan_after_relocation(
            plan,
            unit_location_id,
            edges,
            valid_location_ids=valid_location_ids,
            player_location_id=new_player_location_id,
            world_timestamp=new_world_timestamp,
        )
    if plan.route_stops:
        if plan.dwell_remaining_minutes > 1e-9:
            return plan.model_copy(update={"status": "dwelling", "depart_next_turn": False})
        cur_goal = (
            plan.target_location_ids[plan.target_index]
            if 0 <= plan.target_index < len(plan.target_location_ids)
            else None
        )
        if edges and (len(plan.waypoints) < 2 or unit_location_id == cur_goal):
            return reroute_movement_plan_after_relocation(
                plan,
                unit_location_id,
                edges,
                valid_location_ids=valid_location_ids,
                player_location_id=new_player_location_id,
                world_timestamp=new_world_timestamp,
            )
        return plan.model_copy(update={"status": "moving", "depart_next_turn": False})
    return plan


def get_in_transit_character_ids(
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot] | None = None,
) -> set[str]:
    """Return IDs of all characters currently mid-edge (`in_transit=True`)."""
    in_transit_ids: set[str] = set()
    for p in parties:
        if p.movement_plan is not None and p.movement_plan.in_transit:
            for mid in p.member_ids:
                if mid != USER_PARTY_MEMBER_ID:
                    in_transit_ids.add(mid)
    for cid, st in (character_states or {}).items():
        if (
            st.movement_plan is not None
            and st.movement_plan.in_transit
            and not is_plan_paused_in_party(st.movement_plan)
        ):
            in_transit_ids.add(cid)
    return in_transit_ids


def _resolve_unit_skip_or_hold(
    plan: MovementPlan,
    location_id: str,
    *,
    is_skipped: bool,
    in_delay_set: bool,
    new_player_location_id: str | None,
) -> tuple[bool, bool]:
    """Return (should_skip_entirely, is_delay_hold) for a party or solo unit."""
    is_delay_hold = (
        plan.mode == "routine"
        and (
            in_delay_set
            or (
                is_skipped
                and not plan.in_transit
                and new_player_location_id is not None
                and location_id == new_player_location_id
            )
        )
    )
    return (is_skipped and not is_delay_hold), is_delay_hold


def _advance_party_units(
    *,
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    start_player_location_id: str | None,
    new_player_location_id: str | None,
    elapsed_minutes: float,
    skip_p_set: set[str],
    delay_p_set: set[str],
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
    moved_char_locations: dict[str, str],
    all_events: list[MovementEvent],
    trace_sinks: Mapping[tuple[Literal["party", "solo"], str], TraceSink] | None = None,
    defer_lifecycle_to_pass2: bool = False,
) -> list[PartyRecord]:
    updated_parties: list[PartyRecord] = []
    for p in parties:
        if USER_PARTY_MEMBER_ID in p.member_ids or p.movement_plan is None:
            updated_parties.append(p)
            continue
        skip_now, is_delay_hold = _resolve_unit_skip_or_hold(
            p.movement_plan,
            p.location_id,
            is_skipped=p.id in skip_p_set,
            in_delay_set=p.id in delay_p_set,
            new_player_location_id=new_player_location_id,
        )
        if skip_now:
            if defer_lifecycle_to_pass2:
                updated_parties.append(p)
                continue
            eff_p_plan: MovementPlan | None = p.movement_plan
            if eff_p_plan.appointments and new_world_timestamp:
                eff_p_plan, appt_evs = reconcile_held_plan_appointments(
                    eff_p_plan,
                    current_location_id=p.location_id,
                    world_timestamp=new_world_timestamp,
                    meta=AppointmentUnitMeta("party", p.id, p.name or "NPC Group", p.id, None),
                    location_names=location_names,
                    valid_location_ids=valid_location_ids,
                )
                all_events.extend(appt_evs)
            eff_p_plan = _unpause_plan_after_player_exit(
                eff_p_plan,
                p.location_id,
                edges=edges,
                valid_location_ids=valid_location_ids,
                new_player_location_id=new_player_location_id,
                new_world_timestamp=new_world_timestamp,
            )
            updated_parties.append(p.model_copy(update={"movement_plan": eff_p_plan}))
            continue
        unit = _MovementUnit(
            unit_kind="party",
            unit_id=p.id,
            unit_name=p.name or "NPC Group",
            party_id=p.id,
            character_id=None,
            current_location_id=p.location_id,
            plan=p.movement_plan,
        )
        new_loc, new_plan, evs = advance_movement_plan(
            unit_kind=unit.unit_kind,
            unit_id=unit.unit_id,
            unit_name=unit.unit_name,
            party_id=unit.party_id,
            character_id=unit.character_id,
            current_location_id=unit.current_location_id,
            plan=unit.plan,
            edges=edges,
            valid_location_ids=valid_location_ids,
            location_names=location_names,
            elapsed_minutes=elapsed_minutes,
            start_player_location_id=start_player_location_id,
            new_player_location_id=new_player_location_id,
            prev_world_timestamp=prev_world_timestamp,
            new_world_timestamp=new_world_timestamp,
            co_located_hold=is_delay_hold,
            trace_sink=trace_sinks.get(("party", p.id)) if trace_sinks else None,
            defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
        )
        updated_parties.append(
            p.model_copy(update={"location_id": new_loc, "movement_plan": new_plan})
        )
        all_events.extend(evs)
        for mid in p.member_ids:
            if new_loc != p.location_id:
                moved_char_locations[mid] = new_loc
            else:
                prev_st = character_states.get(mid)
                if prev_st is not None and prev_st.current_location_id != new_loc:
                    moved_char_locations[mid] = new_loc
    return updated_parties


def _advance_solo_units(
    *,
    character_states: Mapping[str, CharacterStateSnapshot],
    character_names: Mapping[str, str],
    npc_party_member_ids: set[str],
    player_party_member_ids: set[str],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    start_player_location_id: str | None,
    new_player_location_id: str | None,
    elapsed_minutes: float,
    skip_c_set: set[str],
    delay_c_set: set[str],
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
    updated_char_plans: dict[str, MovementPlan | None],
    moved_char_locations: dict[str, str],
    all_events: list[MovementEvent],
    trace_sinks: Mapping[tuple[Literal["party", "solo"], str], TraceSink] | None = None,
    defer_lifecycle_to_pass2: bool = False,
) -> None:
    for cid, snap in character_states.items():
        if cid in npc_party_member_ids or cid in player_party_member_ids:
            continue
        if snap.movement_plan is None or is_plan_paused_in_party(snap.movement_plan):
            continue
        skip_now, is_delay_hold = _resolve_unit_skip_or_hold(
            snap.movement_plan,
            snap.current_location_id,
            is_skipped=cid in skip_c_set,
            in_delay_set=cid in delay_c_set,
            new_player_location_id=new_player_location_id,
        )
        if skip_now:
            if defer_lifecycle_to_pass2:
                continue
            eff_s_plan: MovementPlan | None = snap.movement_plan
            if eff_s_plan.appointments and new_world_timestamp:
                eff_s_plan, appt_evs = reconcile_held_plan_appointments(
                    eff_s_plan,
                    current_location_id=snap.current_location_id,
                    world_timestamp=new_world_timestamp,
                    meta=AppointmentUnitMeta(
                        "solo", cid, character_names.get(cid, cid), None, cid
                    ),
                    location_names=location_names,
                    valid_location_ids=valid_location_ids,
                )
                all_events.extend(appt_evs)
            eff_s_plan = _unpause_plan_after_player_exit(
                eff_s_plan,
                snap.current_location_id,
                edges=edges,
                valid_location_ids=valid_location_ids,
                new_player_location_id=new_player_location_id,
                new_world_timestamp=new_world_timestamp,
            )
            if eff_s_plan != snap.movement_plan:
                updated_char_plans[cid] = eff_s_plan
            continue
        unit = _MovementUnit(
            unit_kind="solo",
            unit_id=cid,
            unit_name=character_names.get(cid, cid),
            party_id=None,
            character_id=cid,
            current_location_id=snap.current_location_id,
            plan=snap.movement_plan,
        )
        new_loc, new_plan, evs = advance_movement_plan(
            unit_kind=unit.unit_kind,
            unit_id=unit.unit_id,
            unit_name=unit.unit_name,
            party_id=unit.party_id,
            character_id=unit.character_id,
            current_location_id=unit.current_location_id,
            plan=unit.plan,
            edges=edges,
            valid_location_ids=valid_location_ids,
            location_names=location_names,
            elapsed_minutes=elapsed_minutes,
            start_player_location_id=start_player_location_id,
            new_player_location_id=new_player_location_id,
            prev_world_timestamp=prev_world_timestamp,
            new_world_timestamp=new_world_timestamp,
            co_located_hold=is_delay_hold,
            trace_sink=trace_sinks.get(("solo", cid)) if trace_sinks else None,
            defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
        )
        if new_plan != snap.movement_plan:
            updated_char_plans[cid] = new_plan
        if new_loc != snap.current_location_id:
            moved_char_locations[cid] = new_loc
        all_events.extend(evs)


def advance_all_offscreen_movements_with_appointments(
    *,
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot],
    character_names: Mapping[str, str],
    edges: Sequence[LocationEdge],
    locations: Sequence[LocationNode],
    start_player_location_id: str | None,
    new_player_location_id: str | None,
    elapsed_minutes: float,
    skip_party_ids: Sequence[str] | set[str] = (),
    skip_character_ids: Sequence[str] | set[str] = (),
    prev_world_timestamp: str | None = None,
    new_world_timestamp: str | None = None,
    delay_check_party_ids: Sequence[str] | set[str] = (),
    delay_check_character_ids: Sequence[str] | set[str] = (),
    start_char_locations: Mapping[str, str] | None = None,
    player_follower_char_ids: Iterable[str] = (),
    active_character_ids: Iterable[str] | None = None,
) -> OffscreenAdvanceResult:
    """Two-pass off-screen movement & appointment lifecycle reconciliation."""
    valid_location_ids = {loc.id for loc in locations}
    location_names = {loc.id: loc.name for loc in locations}
    npc_party_member_ids: set[str] = set()
    player_party_member_ids: set[str] = set()
    for p in parties:
        target = player_party_member_ids if USER_PARTY_MEMBER_ID in p.member_ids else npc_party_member_ids
        target.update(m for m in p.member_ids if m != USER_PARTY_MEMBER_ID)

    relevant_keys = collect_appointment_relevant_unit_keys(parties, character_states)
    trace_sinks: dict[tuple[Literal["party", "solo"], str], TraceSink] = {
        (uk, uid): TraceSink(travel_group=f"{uk}:{uid}") for uk, uid in relevant_keys
    }
    updated_char_plans: dict[str, MovementPlan | None] = {}
    moved_char_locations: dict[str, str] = {}
    all_events: list[MovementEvent] = []

    updated_parties = _advance_party_units(
        parties=parties,
        character_states=character_states,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        start_player_location_id=start_player_location_id,
        new_player_location_id=new_player_location_id,
        elapsed_minutes=elapsed_minutes,
        skip_p_set=set(skip_party_ids),
        delay_p_set=set(delay_check_party_ids),
        prev_world_timestamp=prev_world_timestamp,
        new_world_timestamp=new_world_timestamp,
        moved_char_locations=moved_char_locations,
        all_events=all_events,
        trace_sinks=trace_sinks,
        defer_lifecycle_to_pass2=True,
    )
    for mid_set, pause_status in (
        (npc_party_member_ids, "paused_in_npc_party"),
        (player_party_member_ids, "paused_in_player_party"),
    ):
        for mid in mid_set:
            prev_st = character_states.get(mid)
            if prev_st is not None and prev_st.movement_plan is not None:
                paused: MovementPlan | None = pause_plan_in_party(prev_st.movement_plan, pause_status)  # type: ignore[arg-type]
                if paused != prev_st.movement_plan:
                    updated_char_plans[mid] = paused

    _advance_solo_units(
        character_states=character_states,
        character_names=character_names,
        npc_party_member_ids=npc_party_member_ids,
        player_party_member_ids=player_party_member_ids,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        start_player_location_id=start_player_location_id,
        new_player_location_id=new_player_location_id,
        elapsed_minutes=elapsed_minutes,
        skip_c_set=set(skip_character_ids),
        delay_c_set=set(delay_check_character_ids),
        prev_world_timestamp=prev_world_timestamp,
        new_world_timestamp=new_world_timestamp,
        updated_char_plans=updated_char_plans,
        moved_char_locations=moved_char_locations,
        all_events=all_events,
        trace_sinks=trace_sinks,
        defer_lifecycle_to_pass2=True,
    )

    all_char_plans: dict[str, MovementPlan | None] = {
        cid: updated_char_plans.get(cid, snap.movement_plan)
        for cid, snap in character_states.items()
        if cid in updated_char_plans or snap.movement_plan is not None
    }
    post_char_locs = {cid: moved_char_locations.get(cid, s.current_location_id) for cid, s in character_states.items()}
    outcomes: list[AppointmentOutcome] = []
    new_dt = parse_world_timestamp(new_world_timestamp)
    if new_dt is not None:
        prev_dt = parse_world_timestamp(prev_world_timestamp) or (
            new_dt - timedelta(minutes=max(0.0, float(elapsed_minutes)))
        )
        unit_traces = build_untouched_unit_traces(
            trace_sinks=trace_sinks,
            parties=parties,
            character_states=character_states,
            start_char_locations=start_char_locations,
            prev_dt=prev_dt,
            new_dt=new_dt,
        )
        player_trace = build_player_trace(start_player_location_id, new_player_location_id, prev_dt, new_dt)
        p2 = reconcile_appointment_lifecycles(
            parties=updated_parties,
            char_plans=all_char_plans,
            char_locations=post_char_locs,
            character_names=character_names,
            unit_traces=unit_traces,
            player_trace=player_trace,
            player_follower_char_ids=set(player_follower_char_ids) | player_party_member_ids,
            active_character_ids=active_character_ids,
            valid_location_ids=valid_location_ids,
            location_names=location_names,
            prev_dt=prev_dt,
            new_dt=new_dt,
        )
        updated_parties, all_char_plans = p2.parties, p2.char_plans
        all_events.extend(p2.events)
        outcomes.extend(p2.outcomes)
        replay_released_units(
            requests=p2.release_requests, parties=updated_parties, char_plans=all_char_plans,
            character_states=character_states, character_names=character_names, edges=edges,
            valid_location_ids=valid_location_ids, location_names=location_names,
            new_player_location_id=new_player_location_id, new_dt=new_dt,
            new_world_timestamp=new_world_timestamp, moved_char_locations=moved_char_locations, all_events=all_events,
        )

    apply_post_pass2_unpause(
        parties=updated_parties, char_plans=all_char_plans, character_states=character_states,
        moved_char_locations=moved_char_locations, edges=edges, valid_location_ids=valid_location_ids,
        new_player_location_id=new_player_location_id, new_world_timestamp=new_world_timestamp,
        unpause_fn=_unpause_plan_after_player_exit,
    )
    final_updated_plans = {
        cid: final_pl
        for cid, final_pl in all_char_plans.items()
        if final_pl != (character_states[cid].movement_plan if cid in character_states else None)
    }
    return OffscreenAdvanceResult(
        parties=updated_parties, char_plans=final_updated_plans,
        moved_char_locations=moved_char_locations, events=all_events, appointment_outcomes=outcomes,
    )


def advance_all_offscreen_movements(
    *,
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot],
    character_names: Mapping[str, str],
    edges: Sequence[LocationEdge],
    locations: Sequence[LocationNode],
    start_player_location_id: str | None,
    new_player_location_id: str | None,
    elapsed_minutes: float,
    skip_party_ids: Sequence[str] | set[str] = (),
    skip_character_ids: Sequence[str] | set[str] = (),
    prev_world_timestamp: str | None = None,
    new_world_timestamp: str | None = None,
    delay_check_party_ids: Sequence[str] | set[str] = (),
    delay_check_character_ids: Sequence[str] | set[str] = (),
) -> tuple[
    list[PartyRecord],
    dict[str, MovementPlan | None],
    dict[str, str],
    list[MovementEvent],
]:
    """Compatibility 4-tuple facade delegating to two-pass off-screen movement & appointment reconciliation."""
    res = advance_all_offscreen_movements_with_appointments(
        parties=parties,
        character_states=character_states,
        character_names=character_names,
        edges=edges,
        locations=locations,
        start_player_location_id=start_player_location_id,
        new_player_location_id=new_player_location_id,
        elapsed_minutes=elapsed_minutes,
        skip_party_ids=skip_party_ids,
        skip_character_ids=skip_character_ids,
        prev_world_timestamp=prev_world_timestamp,
        new_world_timestamp=new_world_timestamp,
        delay_check_party_ids=delay_check_party_ids,
        delay_check_character_ids=delay_check_character_ids,
    )
    return res.parties, res.char_plans, res.moved_char_locations, res.events
