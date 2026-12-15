"""Mode 1 manual/patrol single-unit advancement and Mode 2 dispatch wrapper."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from app.engine.movement.appointment_trace import (
    TraceSink,
    resolve_direct_window_and_suspension,
)
from app.engine.movement.appointments import (
    AppointmentUnitMeta,
    reconcile_route_appointments_after_tick,
)
from app.engine.movement.routine_advancement import (
    advance_routine_movement_plan,
    handoff_completed_route_to_clock_plan,
)
from app.engine.movement.routing import (
    MAX_TICK_STEPS,
    _compute_cycle_duration_without_player,
    _select_best_traversable_edge,
    compute_leg_duration_minutes,
)
from app.engine.movement.threshold import (
    compute_path_or_threshold_approach,
    format_waiting_threshold_reason,
    resolve_threshold_arrival_at_node,
)
from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    MovementPlanStatus,
    RouteStop,
    is_plan_paused_in_party,
)
from app.schemas.world import LocationEdge

DirectEventKind = Literal[
    "moved",
    "in_transit",
    "arrived_destination",
    "arrived_at_player_location",
    "rerouted",
    "knocked_at_threshold",
    "blocked",
]


@dataclass
class _DirectTickState:
    unit_kind: Literal["party", "solo"]
    unit_id: str
    unit_name: str
    party_id: str | None
    character_id: str | None
    targets: list[str]
    route_stops: list[RouteStop]
    eff_loop: bool
    loc: str
    initial_loc: str
    status: MovementPlanStatus
    status_reason: str | None
    target_index: int
    waypoints: list[str]
    leg_elapsed: float
    dwell_remaining: float
    in_transit: bool
    remaining: float
    did_cycle_fast_forward: bool = False
    completed_route: bool = False
    blocked_target_location_id: str | None = None
    trace_sink: TraceSink | None = None
    prev_dt: datetime | None = None
    elapsed_minutes: float = 0.0
    events: list[MovementEvent] = field(default_factory=list)


def _record_direct_span(
    state: _DirectTickState,
    location_id: str | None,
    rem_before: float,
    rem_after: float,
) -> None:
    if state.trace_sink is None or state.prev_dt is None:
        return
    t0 = state.prev_dt + timedelta(seconds=round(max(0.0, state.elapsed_minutes - rem_before) * 60.0))
    t1 = state.prev_dt + timedelta(seconds=round(max(0.0, state.elapsed_minutes - rem_after) * 60.0))
    state.trace_sink.record(location_id, t0, t1)


def _stop_linger_minutes(state: _DirectTickState, idx: int) -> int:
    if 0 <= idx < len(state.route_stops):
        return max(0, int(state.route_stops[idx].linger_minutes))
    return 0


def _emit_direct_event(
    state: _DirectTickState,
    kind: DirectEventKind,
    *,
    from_loc: str,
    to_loc: str,
    next_wp: str | None = None,
    ratio: float | None = None,
    note: str = "",
) -> None:
    state.events.append(
        MovementEvent(
            unit_kind=state.unit_kind,
            unit_id=state.unit_id,
            unit_name=state.unit_name,
            party_id=state.party_id,
            character_id=state.character_id,
            kind=kind,
            from_location_id=from_loc,
            to_location_id=to_loc,
            next_waypoint_id=next_wp,
            progress_ratio=ratio,
            note=note,
        )
    )


def _step_direct_dwell(
    state: _DirectTickState,
    plan: MovementPlan,
    goal: str,
    edges: Sequence[LocationEdge],
    new_player_location_id: str | None = None,
    location_names: Mapping[str, str] | None = None,
) -> Literal["continue", "break"]:
    rem_before = state.remaining
    consume = min(state.remaining, state.dwell_remaining)
    state.dwell_remaining = max(0.0, state.dwell_remaining - consume)
    state.remaining = max(0.0, state.remaining - consume)
    _record_direct_span(state, state.loc, rem_before, state.remaining)
    if state.dwell_remaining > 1e-9:
        return "continue"
    state.dwell_remaining = 0.0
    if not state.eff_loop and state.target_index >= len(state.targets) - 1 and (state.loc == goal or state.status == "waiting_at_threshold"):
        state.status = "arrived"
        state.blocked_target_location_id = None
        state.status_reason = None
        state.waypoints = [state.loc]
        state.completed_route = True
        return "break"
    state.target_index = (
        (state.target_index + 1) % len(state.targets)
        if state.eff_loop
        else state.target_index + 1
    )
    next_goal = state.targets[state.target_index]
    state.status = "moving"
    path_res = compute_path_or_threshold_approach(
        state.loc,
        next_goal,
        edges,
        known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links,
        unit_speed_modifier=plan.unit_speed_modifier,
    )
    if path_res is None:
        state.status = "blocked"
        state.blocked_target_location_id = None
        state.status_reason = "No passable route to destination."
        state.waypoints = [state.loc]
        _emit_direct_event(
            state,
            "blocked",
            from_loc=state.loc,
            to_loc=next_goal,
            note=f"{state.unit_name} blocked: no passable route.",
        )
        return "break"
    path, _, staging_id = path_res
    if staging_id is not None and staging_id == state.loc:
        return _enter_direct_threshold_wait(state, plan, next_goal, edges, new_player_location_id, location_names)
    state.blocked_target_location_id = None
    state.waypoints = path
    return "continue"


def _enter_direct_threshold_wait(
    state: _DirectTickState, plan: MovementPlan, goal: str, edges: Sequence[LocationEdge],
    new_player_location_id: str | None, location_names: Mapping[str, str] | None,
) -> Literal["continue", "break"]:
    was_waiting = state.status == "waiting_at_threshold" and state.blocked_target_location_id == goal
    goal_name = (location_names or {}).get(goal, goal)
    state.status, state.blocked_target_location_id = "waiting_at_threshold", goal
    state.status_reason = format_waiting_threshold_reason(goal_name)
    state.waypoints, state.in_transit, state.leg_elapsed = [state.loc], False, 0.0
    if not was_waiting and new_player_location_id and goal == new_player_location_id:
        _emit_direct_event(state, "knocked_at_threshold", from_loc=state.loc, to_loc=goal, note=f"{state.unit_name} knocked at the locked door to {goal_name}.")
    linger = _stop_linger_minutes(state, state.target_index)
    if linger > 0:
        if not was_waiting and state.dwell_remaining <= 1e-9:
            state.dwell_remaining = float(linger)
        consume = min(state.remaining, state.dwell_remaining)
        state.dwell_remaining = max(0.0, state.dwell_remaining - consume)
        state.remaining = max(0.0, state.remaining - consume)
        _record_direct_span(state, state.loc, state.remaining + consume, state.remaining)
        if state.dwell_remaining > 1e-9:
            return "break"
        state.blocked_target_location_id, state.status_reason = None, None
        if not state.eff_loop and state.target_index >= len(state.targets) - 1:
            state.status, state.waypoints, state.completed_route = "arrived", [state.loc], True
            return "break"
        state.target_index = (state.target_index + 1) % len(state.targets) if state.eff_loop else state.target_index + 1
        state.status = "moving"
        return "continue"
    _record_direct_span(state, state.loc, state.remaining, 0.0)
    state.remaining = 0.0
    return "break"


def _resolve_active_direct_edge(
    state: _DirectTickState,
    plan: MovementPlan,
    goal: str,
    edges: Sequence[LocationEdge],
    new_player_location_id: str | None,
    location_names: Mapping[str, str] | None = None,
) -> tuple[Literal["ready", "continue", "break"], LocationEdge | None]:
    active_edge: LocationEdge | None = None
    if len(state.waypoints) >= 2 and state.waypoints[0] == state.loc:
        active_edge = _select_best_traversable_edge(
            state.waypoints[0],
            state.waypoints[1],
            edges,
            known_secret_links=plan.known_secret_links,
            bypass_blocked_links=plan.bypass_blocked_links,
            unit_speed_modifier=plan.unit_speed_modifier,
        )
    if active_edge is not None and (state.in_transit or state.waypoints[-1] == goal):
        state.blocked_target_location_id = None
        return "ready", active_edge

    was_in_transit = state.in_transit
    if was_in_transit:
        state.in_transit = False
        state.leg_elapsed = 0.0
        if new_player_location_id and state.loc == new_player_location_id:
            state.status = "paused_on_scene"
            state.blocked_target_location_id = None
            state.dwell_remaining = 0.0
            state.waypoints = [state.loc]
            return "break", None
    path_res = compute_path_or_threshold_approach(
        state.loc,
        goal,
        edges,
        known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links,
        unit_speed_modifier=plan.unit_speed_modifier,
    )
    if path_res is None:
        state.status = "blocked"
        state.blocked_target_location_id = None
        state.status_reason = "No passable route to destination."
        state.waypoints = [state.loc]
        state.in_transit = False
        state.leg_elapsed = 0.0
        _emit_direct_event(state, "blocked", from_loc=state.loc, to_loc=goal, note=f"{state.unit_name} blocked: no passable route.")
        return "break", None
    path, _, staging_id = path_res
    if staging_id is not None and staging_id == state.loc:
        return _enter_direct_threshold_wait(state, plan, goal, edges, new_player_location_id, location_names), None
    state.blocked_target_location_id = None
    if state.status == "waiting_at_threshold":
        state.dwell_remaining = 0.0
        state.status = "moving"
        state.status_reason = None
    if was_in_transit:
        _emit_direct_event(state, "rerouted", from_loc=state.loc, to_loc=goal, note=f"{state.unit_name} rerouted around a disrupted path.")
    state.waypoints = path
    if len(state.waypoints) < 2:
        return "continue", None
    active_edge = _select_best_traversable_edge(
        state.waypoints[0], state.waypoints[1], edges,
        known_secret_links=plan.known_secret_links, bypass_blocked_links=plan.bypass_blocked_links, unit_speed_modifier=plan.unit_speed_modifier,
    )
    if active_edge is None:
        state.status = "blocked"
        state.status_reason = "No passable route to destination."
        state.waypoints = [state.loc]
        return "break", None
    return "ready", active_edge


def _complete_direct_leg(
    state: _DirectTickState,
    plan: MovementPlan,
    u: str,
    v: str,
    goal: str,
    needed: float,
    location_names: Mapping[str, str],
    new_player_location_id: str | None,
    edges: Sequence[LocationEdge] = (),
) -> bool:
    """Complete edge u -> v for Mode 1 unit; return True to keep stepping."""
    rem_before = state.remaining
    state.remaining = max(0.0, state.remaining - needed)
    _record_direct_span(state, None, rem_before, state.remaining)
    state.leg_elapsed = 0.0
    state.in_transit = False
    state.loc = v
    state.waypoints = state.waypoints[1:] if len(state.waypoints) > 1 else [state.loc]
    state.status_reason = None

    if new_player_location_id and state.loc == new_player_location_id:
        state.status = "paused_on_scene"
        state.dwell_remaining = 0.0
        if state.loc == goal and not (not state.eff_loop and state.target_index >= len(state.targets) - 1):
            state.target_index = (
                (state.target_index + 1) % len(state.targets)
                if state.eff_loop
                else state.target_index + 1
            )
        room_name = location_names.get(state.loc, state.loc)
        _emit_direct_event(
            state,
            "arrived_at_player_location",
            from_loc=u,
            to_loc=state.loc,
            note=f"{state.unit_name} arrived at {room_name}.",
        )
        _record_direct_span(state, state.loc, state.remaining, state.remaining)
        return False

    if state.loc == goal:
        dest_name = location_names.get(state.loc, state.loc)
        linger = _stop_linger_minutes(state, state.target_index)
        is_final_non_loop = not state.eff_loop and state.target_index >= len(state.targets) - 1
        if linger > 0:
            state.waypoints = [state.loc]
            state.status = "dwelling"
            state.dwell_remaining = float(linger)
            if is_final_non_loop:
                _emit_direct_event(
                    state,
                    "arrived_destination",
                    from_loc=u,
                    to_loc=state.loc,
                    note=f"{state.unit_name} arrived at {dest_name}.",
                )
            return True
        if is_final_non_loop:
            state.status = "arrived"
            state.waypoints = [state.loc]
            state.dwell_remaining = 0.0
            state.completed_route = True
            _emit_direct_event(
                state,
                "arrived_destination",
                from_loc=u,
                to_loc=state.loc,
                note=f"{state.unit_name} arrived at {dest_name}.",
            )
            return False
        state.target_index = (
            (state.target_index + 1) % len(state.targets)
            if state.eff_loop
            else state.target_index + 1
        )
        state.waypoints = [state.loc]
        state.status = "moving"
        return True

    is_thr, _ = resolve_threshold_arrival_at_node(
        state.loc, goal, edges, known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links, unit_speed_modifier=plan.unit_speed_modifier, location_names=location_names,
    )
    if is_thr:
        return _enter_direct_threshold_wait(state, plan, goal, edges, new_player_location_id, location_names) == "continue"
    state.status = "moving"
    return True


def _step_direct_tick(
    state: _DirectTickState,
    plan: MovementPlan,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    new_player_location_id: str | None,
    cycle_duration: float | None,
) -> bool:
    """Execute one iteration of Mode 1 tick loop. Return True to continue, False to break."""
    goal = state.targets[state.target_index]
    if goal not in valid_location_ids:
        state.status = "blocked"
        state.status_reason = f"Target location '{goal}' no longer exists."
        state.in_transit = False
        state.leg_elapsed = 0.0
        state.dwell_remaining = 0.0
        state.waypoints = [state.loc]
        _emit_direct_event(
            state,
            "blocked",
            from_loc=state.loc,
            to_loc=goal,
            note=f"{state.unit_name} stopped: {state.status_reason}",
        )
        return False

    if (
        not state.did_cycle_fast_forward
        and cycle_duration is not None
        and not state.in_transit
        and state.dwell_remaining <= 1e-9
        and state.eff_loop
    ):
        prev_idx = (state.target_index - 1) % len(state.targets)
        if state.loc == state.targets[prev_idx] and state.remaining >= cycle_duration:
            state.remaining %= cycle_duration
            state.waypoints = [state.loc]
            state.did_cycle_fast_forward = True
            if state.remaining <= 1e-9:
                return False

    if state.status == "dwelling" or (state.status != "waiting_at_threshold" and state.dwell_remaining > 1e-9):
        return _step_direct_dwell(state, plan, goal, edges, new_player_location_id, location_names) == "continue"

    if state.loc == goal and not state.in_transit:
        linger = _stop_linger_minutes(state, state.target_index)
        is_final_non_loop = not state.eff_loop and state.target_index >= len(state.targets) - 1
        if linger > 0:
            state.waypoints = [state.loc]
            state.status = "dwelling"
            state.dwell_remaining = float(linger)
            return True
        if is_final_non_loop:
            state.status = "arrived"
            state.waypoints = [state.loc]
            state.in_transit = False
            state.leg_elapsed = 0.0
            state.dwell_remaining = 0.0
            state.completed_route = True
            return False
        next_idx = (state.target_index + 1) % len(state.targets) if state.eff_loop else state.target_index + 1
        state.target_index = next_idx
        state.waypoints = [state.loc]
        state.status = "moving"
        return True

    action, active_edge = _resolve_active_direct_edge(
        state, plan, goal, edges, new_player_location_id, location_names
    )
    if action == "break":
        return False
    if action == "continue" or active_edge is None:
        return True

    u = state.waypoints[0]
    v = state.waypoints[1]
    leg_duration = compute_leg_duration_minutes(active_edge, plan.unit_speed_modifier)
    needed = max(0.0, leg_duration - state.leg_elapsed)

    if state.remaining + 1e-9 < needed:
        rem_before = state.remaining
        state.leg_elapsed += state.remaining
        state.remaining = 0.0
        _record_direct_span(state, None, rem_before, 0.0)
        state.in_transit = True
        state.status = "moving"
        state.status_reason = None
        ratio = min(1.0, max(0.0, state.leg_elapsed / leg_duration))
        v_name = location_names.get(v, v)
        _emit_direct_event(
            state,
            "in_transit",
            from_loc=u,
            to_loc=v,
            next_wp=v,
            ratio=round(ratio, 4),
            note=f"{state.unit_name} is in transit toward {v_name}.",
        )
        return False

    return _complete_direct_leg(
        state, plan, u, v, goal, needed, location_names, new_player_location_id, edges=edges
    )


def _handoff_completed_route_to_routine(
    *,
    state: _DirectTickState,
    plan: MovementPlan,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    elapsed_minutes: float,
    new_player_location_id: str | None,
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
    defer_lifecycle_to_pass2: bool = False,
) -> tuple[str, MovementPlan | None, list[MovementEvent]] | None:
    """Clear a completed non-looping Route and resume any Appointments/Routine via smart catch-up."""
    if not state.completed_route or (not plan.routine_entries and not plan.appointments):
        return None
    meta = AppointmentUnitMeta(
        state.unit_kind, state.unit_id, state.unit_name, state.party_id, state.character_id
    )
    return handoff_completed_route_to_clock_plan(
        meta=meta,
        loc=state.loc,
        remaining_minutes=state.remaining,
        prior_events=state.events,
        plan=plan,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        elapsed_minutes=elapsed_minutes,
        new_player_location_id=new_player_location_id,
        prev_world_timestamp=prev_world_timestamp,
        new_world_timestamp=new_world_timestamp,
        trace_sink=state.trace_sink,
        defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
    )


def _finalize_direct_plan(
    *,
    state: _DirectTickState,
    plan: MovementPlan,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    elapsed_minutes: float,
    new_player_location_id: str | None,
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
    defer_lifecycle_to_pass2: bool = False,
) -> tuple[str, MovementPlan | None, list[MovementEvent]]:
    """Synthesize moved event if needed, run Routine handoff when done, and build next plan."""
    if state.loc != state.initial_loc and not any(
        ev.kind in ("arrived_at_player_location", "arrived_destination", "moved")
        for ev in state.events
    ):
        loc_name = location_names.get(state.loc, state.loc)
        state.events.insert(
            0,
            MovementEvent(
                unit_kind=state.unit_kind,
                unit_id=state.unit_id,
                unit_name=state.unit_name,
                party_id=state.party_id,
                character_id=state.character_id,
                kind="moved",
                from_location_id=state.initial_loc,
                to_location_id=state.loc,
                note=f"{state.unit_name} moved to {loc_name}.",
            ),
        )

    handoff = _handoff_completed_route_to_routine(
        state=state,
        plan=plan,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        elapsed_minutes=elapsed_minutes,
        new_player_location_id=new_player_location_id,
        prev_world_timestamp=prev_world_timestamp,
        new_world_timestamp=new_world_timestamp,
        defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
    )
    if handoff is not None:
        return handoff

    if state.remaining > 0:
        _record_direct_span(state, None if state.in_transit else state.loc, state.remaining, 0.0)
    else:
        _record_direct_span(state, None if state.in_transit else state.loc, 0.0, 0.0)

    next_plan: MovementPlan | None = MovementPlan(
        mode=plan.mode,
        target_location_ids=state.targets,
        route_stops=state.route_stops,
        routine_entries=list(plan.routine_entries),
        appointments=list(plan.appointments),
        active_appointment_id=plan.active_appointment_id,
        route_suspended_by_appointment_id=plan.route_suspended_by_appointment_id,
        loop=state.eff_loop,
        dwell_minutes=plan.dwell_minutes,
        unit_speed_modifier=plan.unit_speed_modifier,
        known_secret_links=list(plan.known_secret_links),
        bypass_blocked_links=list(plan.bypass_blocked_links),
        status=state.status,
        status_reason=state.status_reason,
        blocked_target_location_id=state.blocked_target_location_id,
        target_index=state.target_index,
        waypoints=state.waypoints or [state.loc],
        leg_elapsed_minutes=round(max(0.0, state.leg_elapsed), 4),
        dwell_remaining_minutes=round(max(0.0, state.dwell_remaining), 4),
        in_transit=state.in_transit,
    )
    if next_plan.appointments and new_world_timestamp and not defer_lifecycle_to_pass2:
        meta = AppointmentUnitMeta(state.unit_kind, state.unit_id, state.unit_name, state.party_id, state.character_id)
        next_plan, appt_evs = reconcile_route_appointments_after_tick(
            next_plan,
            current_location_id=state.loc,
            world_timestamp=new_world_timestamp,
            meta=meta,
            location_names=location_names,
            valid_location_ids=valid_location_ids,
        )
        state.events.extend(appt_evs)
    return state.loc, next_plan, state.events


def _reconcile_early_return_appointments(
    plan: MovementPlan,
    *,
    meta: AppointmentUnitMeta,
    current_location_id: str,
    prev_dt: datetime | None = None,
    new_dt: datetime | None = None,
    new_world_timestamp: str | None,
    location_names: Mapping[str, str],
    valid_location_ids: set[str],
    trace_sink: TraceSink | None = None,
    defer_lifecycle_to_pass2: bool = False,
) -> tuple[str, MovementPlan | None, list[MovementEvent]]:
    if trace_sink is not None and prev_dt is not None:
        end_dt = new_dt if new_dt is not None and new_dt >= prev_dt else prev_dt
        trace_sink.record(None if plan.in_transit else current_location_id, prev_dt, end_dt)
    if defer_lifecycle_to_pass2:
        return current_location_id, plan, []
    if plan.appointments and new_world_timestamp:
        rec_plan, rec_evs = reconcile_route_appointments_after_tick(
            plan,
            current_location_id=current_location_id,
            world_timestamp=new_world_timestamp,
            meta=meta,
            location_names=location_names,
            valid_location_ids=valid_location_ids,
        )
        return current_location_id, rec_plan, rec_evs
    return current_location_id, plan, []


def advance_movement_plan(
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
    elapsed_minutes: float,
    start_player_location_id: str | None,
    new_player_location_id: str | None,
    prev_world_timestamp: str | None = None,
    new_world_timestamp: str | None = None,
    co_located_hold: bool = False,
    allow_initial_co_located_departure: bool = False,
    trace_sink: TraceSink | None = None,
    defer_lifecycle_to_pass2: bool = False,
) -> tuple[str, MovementPlan | None, list[MovementEvent]]:
    """Advance one unit's MovementPlan deterministically by elapsed_minutes (Route, Appointments, or Routine)."""
    if is_plan_paused_in_party(plan):
        return current_location_id, plan, []
    if not plan.route_stops and (plan.mode == "routine" or plan.routine_entries or plan.appointments):
        return advance_routine_movement_plan(
            unit_kind=unit_kind,
            unit_id=unit_id,
            unit_name=unit_name,
            party_id=party_id,
            character_id=character_id,
            current_location_id=current_location_id,
            plan=plan,
            edges=edges,
            valid_location_ids=valid_location_ids,
            location_names=location_names,
            elapsed_minutes=elapsed_minutes,
            start_player_location_id=start_player_location_id,
            new_player_location_id=new_player_location_id,
            prev_world_timestamp=prev_world_timestamp,
            new_world_timestamp=new_world_timestamp,
            co_located_hold=co_located_hold,
            allow_initial_co_located_departure=allow_initial_co_located_departure,
            trace_sink=trace_sink,
            defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
        )
    prev_dt, new_dt, elapsed_minutes, early_ret = resolve_direct_window_and_suspension(
        plan=plan,
        current_location_id=current_location_id,
        elapsed_minutes=elapsed_minutes,
        prev_world_timestamp=prev_world_timestamp,
        new_world_timestamp=new_world_timestamp,
        new_player_location_id=new_player_location_id,
        trace_sink=trace_sink,
        defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
    )
    if early_ret is not None:
        return early_ret
    unit_meta = AppointmentUnitMeta(unit_kind, unit_id, unit_name, party_id, character_id)
    if plan.status in ("arrived", "blocked"):
        return _reconcile_early_return_appointments(
            plan, meta=unit_meta, current_location_id=current_location_id, prev_dt=prev_dt, new_dt=new_dt,
            new_world_timestamp=new_world_timestamp, location_names=location_names,
            valid_location_ids=valid_location_ids, trace_sink=trace_sink, defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
        )

    targets, route_stops = list(plan.target_location_ids), list(plan.route_stops)
    if not targets:
        if trace_sink is not None and prev_dt is not None:
            trace_sink.record(None if plan.in_transit else current_location_id, prev_dt, new_dt or prev_dt)
        return current_location_id, plan, []

    if not plan.in_transit and start_player_location_id and current_location_id == start_player_location_id:
        eff_paused = plan.model_copy(update={"status": "paused_on_scene"}) if plan.status != "paused_on_scene" else plan
        return _reconcile_early_return_appointments(
            eff_paused, meta=unit_meta, current_location_id=current_location_id, prev_dt=prev_dt, new_dt=new_dt,
            new_world_timestamp=new_world_timestamp, location_names=location_names,
            valid_location_ids=valid_location_ids, trace_sink=trace_sink, defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
        )

    eff_loop = bool(plan.loop and len(dict.fromkeys(targets)) >= 2)
    status, status_reason = plan.status, plan.status_reason
    target_index = plan.target_index if 0 <= plan.target_index < len(targets) else 0
    dwell_remaining, in_transit = float(plan.dwell_remaining_minutes), bool(plan.in_transit)

    if status == "paused_on_scene":
        if not in_transit and new_player_location_id and current_location_id == new_player_location_id:
            return _reconcile_early_return_appointments(
                plan, meta=unit_meta, current_location_id=current_location_id, prev_dt=prev_dt, new_dt=new_dt,
                new_world_timestamp=new_world_timestamp, location_names=location_names,
                valid_location_ids=valid_location_ids, trace_sink=trace_sink, defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
            )
        status, status_reason = ("dwelling" if dwell_remaining > 1e-9 else "moving"), None
    elif status == "dwelling" and dwell_remaining <= 1e-9 and current_location_id != targets[target_index]:
        status, status_reason = "moving", None

    cycle_duration = _compute_cycle_duration_without_player(
        plan, edges, valid_location_ids, new_player_location_id
    )
    state = _DirectTickState(
        unit_kind=unit_kind,
        unit_id=unit_id,
        unit_name=unit_name,
        party_id=party_id,
        character_id=character_id,
        targets=targets,
        route_stops=route_stops,
        eff_loop=eff_loop,
        loc=current_location_id,
        initial_loc=current_location_id,
        status=status,
        status_reason=status_reason,
        blocked_target_location_id=plan.blocked_target_location_id if status == "waiting_at_threshold" else None,
        target_index=target_index,
        waypoints=list(plan.waypoints),
        leg_elapsed=float(plan.leg_elapsed_minutes),
        dwell_remaining=dwell_remaining,
        in_transit=in_transit,
        remaining=float(elapsed_minutes),
        trace_sink=trace_sink,
        prev_dt=prev_dt,
        elapsed_minutes=float(elapsed_minutes),
    )

    steps = 0
    while state.remaining > 1e-9 and steps < MAX_TICK_STEPS:
        steps += 1
        if not _step_direct_tick(
            state, plan, edges, valid_location_ids, location_names, new_player_location_id, cycle_duration
        ):
            break

    return _finalize_direct_plan(
        state=state,
        plan=plan,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        elapsed_minutes=elapsed_minutes,
        new_player_location_id=new_player_location_id,
        prev_world_timestamp=prev_world_timestamp,
        new_world_timestamp=new_world_timestamp,
        defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
    )
