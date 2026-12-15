"""Shared Mode 2 tick state, on-scene hold helpers, and edge resolution for routine advancement."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from app.engine.movement.appointment_trace import TraceSink, has_live_ongoing_appointment
from app.engine.movement.appointments import (
    AppointmentUnitMeta,
    appointment_end_dt,
    appointment_miss_dt,
    appointment_scheduled_dt,
    complete_arrived_appointment_if_done,
    evaluate_appointment_departure,
    reconcile_held_plan_appointments,
)
from app.engine.movement.routines import (
    _evaluate_stop_departure,
    _next_occurrence_after,
    evaluate_routine_schedule_state,
)
from app.engine.movement.routing import _select_best_traversable_edge, compute_shortest_path
from app.engine.movement.threshold import (
    compute_path_or_threshold_approach,
    format_waiting_threshold_reason,
)
from app.engine.world_clock import format_world_timestamp
from app.schemas.party import (
    AppointmentEntry,
    MovementEvent,
    MovementPlan,
    MovementPlanStatus,
    RoutineEntry,
)
from app.schemas.world import LocationEdge

RoutineEventKind = Literal[
    "moved",
    "in_transit",
    "arrived_destination",
    "arrived_at_player_location",
    "rerouted",
    "knocked_at_threshold",
    "blocked",
]


@dataclass
class _RoutineTickState:
    unit_kind: Literal["party", "solo"]
    unit_id: str
    unit_name: str
    party_id: str | None
    character_id: str | None
    loc: str
    initial_loc: str
    cur_clock: datetime
    eff_end_dt: datetime
    target_index: int
    arr_dt: datetime
    waypoints: list[str]
    leg_elapsed: float
    in_transit: bool
    status: MovementPlanStatus
    status_reason: str | None
    stored_dep_at: str | None
    blocked_target_location_id: str | None = None
    appointments: list[AppointmentEntry] = field(default_factory=list)
    active_appointment_id: str | None = None
    did_multiday_fast_forward: bool = False
    trace_sink: TraceSink | None = None
    deferred_skip_appt_ids: set[str] = field(default_factory=set)
    events: list[MovementEvent] = field(default_factory=list)


def _unit_meta(state: _RoutineTickState) -> AppointmentUnitMeta:
    return AppointmentUnitMeta(
        unit_kind=state.unit_kind,
        unit_id=state.unit_id,
        unit_name=state.unit_name,
        party_id=state.party_id,
        character_id=state.character_id,
    )


def _record_routine_trace(
    state: _RoutineTickState,
    location_id: str | None,
    from_dt: datetime,
    to_dt: datetime,
) -> None:
    if state.trace_sink is not None:
        state.trace_sink.record(location_id, from_dt, to_dt)


def _record_routine_leg_appointment_arrival(
    state: _RoutineTickState,
    goal: str,
    location_names: Mapping[str, str],
    *,
    defer_lifecycle_to_pass2: bool = False,
) -> None:
    """Record arrival at the active appointment's venue and complete it if its linger has elapsed."""
    if not state.appointments or state.loc != goal:
        return
    appt_idx = next(
        (i for i, a in enumerate(state.appointments) if state.active_appointment_id and a.id == state.active_appointment_id),
        0,
    )
    appt0 = state.appointments[appt_idx]
    if appt0.location_id != goal:
        return
    if appt0.arrived_at is None and state.cur_clock <= appointment_miss_dt(appt0):
        state.appointments[appt_idx] = appt0.model_copy(
            update={"arrived_at": format_world_timestamp(state.cur_clock)}
        )
    if defer_lifecycle_to_pass2:
        return
    done_ev = complete_arrived_appointment_if_done(
        state.appointments[appt_idx], state.cur_clock, _unit_meta(state), location_names
    )
    if done_ev is not None:
        state.events.append(done_ev)
        state.appointments.pop(appt_idx)
        state.active_appointment_id = None
        state.did_multiday_fast_forward = False


def _resolve_multiday_fast_forward_limit_dt(
    state: _RoutineTickState,
    plan: MovementPlan,
    entries: list[RoutineEntry],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
) -> datetime | None:
    """Return conservative fast-forward end timestamp, stopping ahead of any pending appointment."""
    if not state.appointments:
        return state.eff_end_dt
    if (
        state.active_appointment_id is not None
        or any(
            a.arrived_at is not None
            or (a.status in ("ongoing", "ongoing_partial") and a.end_requested_at is None)
            for a in state.appointments
        )
    ):
        return None
    earliest_appt = min(state.appointments, key=appointment_scheduled_dt)
    if earliest_appt.location_id not in valid_location_ids:
        return None

    candidate_origins = {state.loc, *(e.location_id for e in entries)}
    max_travel_minutes = 0.0
    for origin in candidate_origins:
        if origin not in valid_location_ids:
            continue
        path_res = compute_shortest_path(
            origin,
            earliest_appt.location_id,
            edges,
            known_secret_links=plan.known_secret_links,
            bypass_blocked_links=plan.bypass_blocked_links,
            unit_speed_modifier=plan.unit_speed_modifier,
        )
        if path_res is None:
            if origin == state.loc:
                return None
            continue
        if path_res[1] > max_travel_minutes:
            max_travel_minutes = path_res[1]

    appt_guard_dt = (
        appointment_scheduled_dt(earliest_appt)
        - timedelta(minutes=max_travel_minutes)
        - timedelta(days=1)
    )
    return min(state.eff_end_dt, appt_guard_dt)


def _emit_routine_event(
    state: _RoutineTickState,
    kind: RoutineEventKind,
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


def _routine_cycle_touches_player(
    plan: MovementPlan,
    current_location_id: str,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    new_player_location_id: str | None,
    *,
    active_target_index: int | None = None,
) -> bool:
    """Return True if player sits on any routine stop or cycle shortest-path leg."""
    if not new_player_location_id:
        return False
    entries = plan.routine_entries
    if not entries:
        return True
    raw_idx = active_target_index if active_target_index is not None else plan.target_index
    idx = raw_idx if 0 <= raw_idx < len(entries) else 0
    if current_location_id == new_player_location_id:
        return True
    stops = [e.location_id for e in entries]
    if new_player_location_id in stops:
        return True
    check_pairs: list[tuple[str, str]] = [(current_location_id, stops[idx])]
    if any(e.days_of_week is not None for e in entries):
        week_stops = [
            e.location_id
            for wd in range(7)
            for e in entries
            if e.days_of_week is None or wd in e.days_of_week
        ]
        wn = len(week_stops)
        for i in range(wn):
            src, dst = week_stops[i], week_stops[(i + 1) % wn]
            if src != dst and (src, dst) not in check_pairs:
                check_pairs.append((src, dst))
    else:
        n = len(stops)
        for i in range(n):
            nxt = (i + 1) % n
            if stops[i] != stops[nxt]:
                check_pairs.append((stops[i], stops[nxt]))
    for src, dst in check_pairs:
        if src not in valid_location_ids or dst not in valid_location_ids:
            return True
        if src == dst:
            continue
        path_res = compute_shortest_path(
            src,
            dst,
            edges,
            known_secret_links=plan.known_secret_links,
            bypass_blocked_links=plan.bypass_blocked_links,
            unit_speed_modifier=plan.unit_speed_modifier,
        )
        if path_res is None or new_player_location_id in path_res[0]:
            return True
    return False


def _sync_routine_hold_plan(
    cur_loc: str,
    base_plan: MovementPlan,
    ref_ts: str,
    *,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
) -> MovementPlan:
    cue = evaluate_routine_schedule_state(
        base_plan,
        current_location_id=cur_loc,
        world_timestamp=ref_ts,
        edges=edges,
        valid_location_ids=valid_location_ids,
    )
    if cue.blocked_reason and not base_plan.in_transit:
        return base_plan.model_copy(
            update={
                "status": "blocked",
                "status_reason": cue.blocked_reason,
                "target_index": cue.target_index,
                "waypoints": [cur_loc],
                "leg_elapsed_minutes": 0.0,
                "dwell_remaining_minutes": 0.0,
                "in_transit": False,
                "scheduled_arrival_at": cue.scheduled_arrival_at,
                "scheduled_departure_at": None,
                "delayed_target_location_id": None,
                "delayed_target_time": None,
                "delayed_label": None,
                "intended_departure_time": None,
                "late_by_minutes": 0,
            }
        )
    is_overdue = cue.cue_kind == "overdue" and not has_live_ongoing_appointment(base_plan)
    return base_plan.model_copy(
        update={
            "status": "paused_on_scene",
            "status_reason": None,
            "target_index": cue.target_index,
            "waypoints": [cur_loc],
            "leg_elapsed_minutes": 0.0,
            "dwell_remaining_minutes": 0.0,
            "in_transit": False,
            "scheduled_arrival_at": cue.scheduled_arrival_at,
            "scheduled_departure_at": cue.scheduled_departure_at,
            "delayed_target_location_id": cue.target_location_id if is_overdue else None,
            "delayed_target_time": cue.target_time if is_overdue else None,
            "delayed_label": cue.label if is_overdue else None,
            "intended_departure_time": cue.intended_departure_time if is_overdue else None,
            "late_by_minutes": cue.late_by_minutes if is_overdue else 0,
        }
    )


def _should_hold_routine_on_scene(
    *,
    current_location_id: str,
    plan: MovementPlan,
    start_player_location_id: str | None,
    new_player_location_id: str | None,
    co_located_hold: bool,
    allow_initial_co_located_departure: bool,
) -> bool:
    if allow_initial_co_located_departure:
        return False
    is_on_scene_start = bool(
        not plan.in_transit
        and start_player_location_id
        and current_location_id == start_player_location_id
    )
    is_on_scene_hold = bool(
        not plan.in_transit
        and new_player_location_id
        and current_location_id == new_player_location_id
        and (co_located_hold or plan.status == "paused_on_scene")
    )
    return bool(co_located_hold or is_on_scene_start or is_on_scene_hold)


def _resolve_active_routine_edge(
    state: _RoutineTickState,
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
        was_blocked = state.status == "blocked"
        state.status = "blocked"
        state.blocked_target_location_id = None
        state.status_reason = "No passable route to destination."
        state.waypoints = [state.loc]
        state.in_transit = False
        state.leg_elapsed = 0.0
        if not was_blocked:
            _emit_routine_event(
                state,
                "blocked",
                from_loc=state.loc,
                to_loc=goal,
                note=f"{state.unit_name} blocked: no passable route.",
            )
        return "break", None
    path, _, staging_id = path_res
    if staging_id is not None and staging_id == state.loc:
        was_waiting = state.status == "waiting_at_threshold" and state.blocked_target_location_id == goal
        goal_name = (location_names or {}).get(goal, goal)
        state.status = "waiting_at_threshold"
        state.blocked_target_location_id = goal
        state.status_reason = format_waiting_threshold_reason(goal_name)
        state.waypoints = [state.loc]
        state.in_transit = False
        state.leg_elapsed = 0.0
        if not was_waiting and new_player_location_id and goal == new_player_location_id:
            _emit_routine_event(
                state,
                "knocked_at_threshold",
                from_loc=state.loc,
                to_loc=goal,
                note=f"{state.unit_name} knocked at the locked door to {goal_name}.",
            )
        return "break", None
    state.blocked_target_location_id = None
    if was_in_transit:
        _emit_routine_event(
            state,
            "rerouted",
            from_loc=state.loc,
            to_loc=goal,
            note=f"{state.unit_name} rerouted around a disrupted path.",
        )
    state.waypoints = path
    if len(state.waypoints) < 2:
        return "continue", None
    active_edge = _select_best_traversable_edge(
        state.waypoints[0],
        state.waypoints[1],
        edges,
        known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links,
        unit_speed_modifier=plan.unit_speed_modifier,
    )
    if active_edge is None:
        state.status = "blocked"
        state.status_reason = "No passable route to destination."
        state.waypoints = [state.loc]
        return "break", None
    return "ready", active_edge


def _advance_waiting_routine_clock(
    state: _RoutineTickState,
    plan: MovementPlan,
    entries: list[RoutineEntry],
    goal: str,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    new_player_location_id: str | None,
) -> bool:
    """Advance clock cleanly while waiting_at_threshold for an appointment or next routine stop."""
    skip_appts = state.deferred_skip_appt_ids
    appt = (
        next(
            (a for a in state.appointments if a.id == state.active_appointment_id and a.location_id == goal and a.end_requested_at is None),
            None,
        )
        if state.active_appointment_id
        else None
    )
    if appt is None:
        appt = next(
            (a for a in state.appointments if a.location_id == goal and a.end_requested_at is None and a.id not in skip_appts),
            None,
        )
    if appt is not None:
        sched_dt = appointment_scheduled_dt(appt)
        end_dt = appointment_end_dt(appt)
        if state.cur_clock < sched_dt <= state.eff_end_dt:
            _record_routine_trace(state, state.loc, state.cur_clock, sched_dt)
            state.cur_clock = sched_dt
            if new_player_location_id and goal == new_player_location_id:
                goal_name = location_names.get(goal, goal)
                _emit_routine_event(
                    state,
                    "knocked_at_threshold",
                    from_loc=state.loc,
                    to_loc=goal,
                    note=f"{state.unit_name} knocked at {goal_name} for their scheduled appointment.",
                )
        hold_to = min(state.eff_end_dt, end_dt)
        if state.cur_clock < hold_to:
            _record_routine_trace(state, state.loc, state.cur_clock, hold_to)
            state.cur_clock = hold_to
        return False

    if entries:
        nxt_idx, nxt_arr_dt = _next_occurrence_after(entries, state.target_index, state.arr_dt)
        nxt_dep_dt, nxt_ok, _, _ = _evaluate_stop_departure(
            current_location_id=state.loc,
            entry=entries[nxt_idx],
            arrival_dt=nxt_arr_dt,
            edges=edges,
            valid_location_ids=valid_location_ids,
            known_secret_links=plan.known_secret_links,
            bypass_blocked_links=plan.bypass_blocked_links,
            unit_speed_modifier=plan.unit_speed_modifier,
        )
        if nxt_ok and nxt_dep_dt is not None and nxt_dep_dt <= state.eff_end_dt:
            if state.cur_clock < nxt_dep_dt:
                _record_routine_trace(state, state.loc, state.cur_clock, nxt_dep_dt)
                state.cur_clock = nxt_dep_dt
            state.target_index, state.arr_dt = nxt_idx, nxt_arr_dt
            state.status = "dwelling"
            state.status_reason = None
            state.blocked_target_location_id = None
            return True

    if state.cur_clock < state.eff_end_dt:
        _record_routine_trace(state, state.loc, state.cur_clock, state.eff_end_dt)
        state.cur_clock = state.eff_end_dt
    return False


def _make_invalid_clock_routine_plan(plan: MovementPlan, current_location_id: str) -> MovementPlan:
    return plan.model_copy(
        update={
            "status": "blocked",
            "status_reason": "World clock does not support timed routines.",
            "in_transit": False,
            "leg_elapsed_minutes": 0.0,
            "dwell_remaining_minutes": 0.0,
            "waypoints": [current_location_id],
            "delayed_target_location_id": None,
            "delayed_target_time": None,
            "delayed_label": None,
            "intended_departure_time": None,
            "late_by_minutes": 0,
        }
    )


def _finalize_routine_plan(
    state: _RoutineTickState,
    plan: MovementPlan,
    entries: list[RoutineEntry],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    new_player_location_id: str | None,
) -> tuple[str, MovementPlan | None, list[MovementEvent]]:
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

    if not entries and not state.appointments:
        return state.loc, None, state.events

    eff_ts_str = format_world_timestamp(state.eff_end_dt)
    sched_arr_str = (
        state.appointments[0].scheduled_arrival_at
        if (state.appointments and (state.active_appointment_id == state.appointments[0].id or not entries))
        else format_world_timestamp(state.arr_dt)
    )
    if state.status == "blocked":
        final_plan = plan.model_copy(
            update={
                "routine_entries": entries,
                "appointments": list(state.appointments),
                "active_appointment_id": state.active_appointment_id,
                "status": "blocked",
                "status_reason": state.status_reason,
                "target_index": state.target_index,
                "waypoints": state.waypoints or [state.loc],
                "leg_elapsed_minutes": 0.0,
                "dwell_remaining_minutes": 0.0,
                "in_transit": False,
                "scheduled_arrival_at": sched_arr_str,
                "scheduled_departure_at": None,
                "delayed_target_location_id": None,
                "delayed_target_time": None,
                "delayed_label": None,
                "intended_departure_time": None,
                "late_by_minutes": 0,
            }
        )
        return state.loc, final_plan, state.events

    if state.status == "paused_on_scene" or (
        not state.in_transit and new_player_location_id and state.loc == new_player_location_id
    ):
        hold_seed = plan.model_copy(
            update={
                "routine_entries": entries,
                "appointments": list(state.appointments),
                "active_appointment_id": state.active_appointment_id,
                "status": "paused_on_scene",
                "target_index": state.target_index,
                "waypoints": [state.loc],
                "leg_elapsed_minutes": 0.0,
                "dwell_remaining_minutes": 0.0,
                "in_transit": False,
                "scheduled_arrival_at": sched_arr_str,
                "scheduled_departure_at": state.stored_dep_at,
            }
        )
        return (
            state.loc,
            _sync_routine_hold_plan(
                state.loc, hold_seed, eff_ts_str, edges=edges, valid_location_ids=valid_location_ids
            ),
            state.events,
        )

    if state.in_transit:
        sched_dep_str = state.stored_dep_at
    elif state.appointments and (state.active_appointment_id == state.appointments[0].id or not entries):
        dep_dt, ok, _, _ = evaluate_appointment_departure(
            current_location_id=state.loc,
            appt=state.appointments[0],
            edges=edges,
            valid_location_ids=valid_location_ids,
            known_secret_links=plan.known_secret_links,
            bypass_blocked_links=plan.bypass_blocked_links,
            unit_speed_modifier=plan.unit_speed_modifier,
        )
        sched_dep_str = format_world_timestamp(dep_dt) if (ok and dep_dt is not None) else None
    else:
        dep_dt, ok, _, _ = _evaluate_stop_departure(
            current_location_id=state.loc,
            entry=entries[state.target_index],
            arrival_dt=state.arr_dt,
            edges=edges,
            valid_location_ids=valid_location_ids,
            known_secret_links=plan.known_secret_links,
            bypass_blocked_links=plan.bypass_blocked_links,
            unit_speed_modifier=plan.unit_speed_modifier,
        )
        sched_dep_str = format_world_timestamp(dep_dt) if (ok and dep_dt is not None) else None

    next_plan = MovementPlan(
        mode="routine",
        routine_entries=entries,
        appointments=list(state.appointments),
        active_appointment_id=state.active_appointment_id,
        unit_speed_modifier=plan.unit_speed_modifier,
        known_secret_links=list(plan.known_secret_links),
        bypass_blocked_links=list(plan.bypass_blocked_links),
        status=state.status,
        status_reason=state.status_reason,
        blocked_target_location_id=state.blocked_target_location_id,
        target_index=state.target_index,
        waypoints=state.waypoints or [state.loc],
        leg_elapsed_minutes=round(max(0.0, state.leg_elapsed), 4),
        dwell_remaining_minutes=0.0,
        in_transit=state.in_transit,
        scheduled_arrival_at=sched_arr_str,
        scheduled_departure_at=sched_dep_str,
        delayed_target_location_id=None,
        delayed_target_time=None,
        delayed_label=None,
        intended_departure_time=None,
        late_by_minutes=0,
    )
    return state.loc, next_plan, state.events


def _handle_routine_hold_or_noop(
    *,
    plan: MovementPlan,
    current_location_id: str,
    prev_dt: datetime,
    new_dt: datetime,
    elapsed_minutes: float,
    ref_ts: str,
    meta: AppointmentUnitMeta,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    start_player_location_id: str | None,
    new_player_location_id: str | None,
    co_located_hold: bool,
    allow_initial_co_located_departure: bool,
    trace_sink: TraceSink | None,
    defer_lifecycle_to_pass2: bool,
) -> tuple[str, MovementPlan | None, list[MovementEvent]] | None:
    """Handle on-scene hold and zero-elapsed returns cleanly with optional trace recording."""
    hold_end = max(prev_dt, new_dt)
    if _should_hold_routine_on_scene(
        current_location_id=current_location_id,
        plan=plan,
        start_player_location_id=start_player_location_id,
        new_player_location_id=new_player_location_id,
        co_located_hold=co_located_hold,
        allow_initial_co_located_departure=allow_initial_co_located_departure,
    ):
        if defer_lifecycle_to_pass2:
            if trace_sink is not None:
                trace_sink.record(None if plan.in_transit else current_location_id, prev_dt, hold_end)
            return (
                current_location_id,
                _sync_routine_hold_plan(current_location_id, plan, ref_ts, edges=edges, valid_location_ids=valid_location_ids),
                [],
            )
        rec_plan, rec_evs = reconcile_held_plan_appointments(
            plan,
            current_location_id=current_location_id,
            world_timestamp=ref_ts,
            meta=meta,
            location_names=location_names,
            valid_location_ids=valid_location_ids,
        )
        if rec_plan is None:
            return current_location_id, None, rec_evs
        return (
            current_location_id,
            _sync_routine_hold_plan(current_location_id, rec_plan, ref_ts, edges=edges, valid_location_ids=valid_location_ids),
            rec_evs,
        )

    if elapsed_minutes <= 0 and new_dt <= prev_dt:
        if defer_lifecycle_to_pass2:
            if trace_sink is not None:
                trace_sink.record(None if plan.in_transit else current_location_id, prev_dt, hold_end)
            if not plan.in_transit and new_player_location_id and current_location_id == new_player_location_id and plan.status != "blocked":
                return (
                    current_location_id,
                    _sync_routine_hold_plan(current_location_id, plan, ref_ts, edges=edges, valid_location_ids=valid_location_ids),
                    [],
                )
            return current_location_id, plan, []
        if not plan.in_transit and new_player_location_id and current_location_id == new_player_location_id and plan.status != "blocked":
            rec_plan, rec_evs = reconcile_held_plan_appointments(
                plan,
                current_location_id=current_location_id,
                world_timestamp=ref_ts,
                meta=meta,
                location_names=location_names,
                valid_location_ids=valid_location_ids,
            )
            if rec_plan is None:
                return current_location_id, None, rec_evs
            return (
                current_location_id,
                _sync_routine_hold_plan(current_location_id, rec_plan, ref_ts, edges=edges, valid_location_ids=valid_location_ids),
                rec_evs,
            )
        return current_location_id, plan, []
    return None
