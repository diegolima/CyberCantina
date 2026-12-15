"""Mode 2 daily clock routine single-unit advancement."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Literal

from app.engine.movement.appointment_trace import TraceSink
from app.engine.movement.appointments import (
    AppointmentUnitMeta,
    reconcile_held_plan_appointments,
    step_appointment_tick,
)
from app.engine.movement.routine_support import (
    RoutineEventKind,
    _RoutineTickState,
    _emit_routine_event,
    _finalize_routine_plan,
    _handle_routine_hold_or_noop,
    _make_invalid_clock_routine_plan,
    _record_routine_leg_appointment_arrival,
    _record_routine_trace,
    _advance_waiting_routine_clock,
    _resolve_active_routine_edge,
    _resolve_multiday_fast_forward_limit_dt,
    _routine_cycle_touches_player,
    _unit_meta,
)
from app.engine.movement.routines import (
    _evaluate_stop_departure,
    _find_earliest_occurrence_strictly_after,
    _find_latest_occurrence_at_or_before,
    _next_occurrence_after,
    _resolve_anchor_occurrence,
    _roll_to_active_routine_occurrence,
    evaluate_routine_schedule_state,
)
from app.engine.movement.routing import (
    MAX_TICK_STEPS,
    compute_leg_duration_minutes,
)
from app.engine.movement.threshold import resolve_threshold_arrival_at_node
from app.engine.world_clock import format_world_timestamp, parse_world_timestamp
from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    MovementPlanStatus,
    RoutineEntry,
    is_plan_paused_in_party,
)
from app.schemas.world import LocationEdge

__all__ = [
    "RoutineEventKind",
    "_routine_cycle_touches_player",
    "advance_routine_movement_plan",
]


def _prepare_routine_departure_for_step(
    state: _RoutineTickState,
    plan: MovementPlan,
    entries: list[RoutineEntry],
    goal: str,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    max_dwell_cap_dt: datetime | None = None,
) -> Literal["ready", "cap_hit", "break"]:
    """Evaluate departure deadline when stationary; return 'break' to pause or 'cap_hit' at appt deadline."""
    dep_dt, ok, route_wps, err = _evaluate_stop_departure(
        current_location_id=state.loc,
        entry=entries[state.target_index],
        arrival_dt=state.arr_dt,
        edges=edges,
        valid_location_ids=valid_location_ids,
        known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links,
        unit_speed_modifier=plan.unit_speed_modifier,
    )
    if not ok or dep_dt is None:
        was_blocked = state.status == "blocked"
        state.status = "blocked"
        state.status_reason = err or "No passable route to destination."
        state.waypoints = [state.loc]
        if not was_blocked:
            _emit_routine_event(
                state,
                "blocked",
                from_loc=state.loc,
                to_loc=goal,
                note=f"{state.unit_name} blocked: no passable route.",
            )
        return "break"
    if state.cur_clock < dep_dt:
        wait_until = min(dep_dt, max_dwell_cap_dt) if max_dwell_cap_dt is not None else dep_dt
        dwell_start = state.cur_clock
        if state.eff_end_dt <= wait_until:
            state.cur_clock = state.eff_end_dt
            _record_routine_trace(state, state.loc, dwell_start, state.cur_clock)
            if not (state.status == "waiting_at_threshold" and state.blocked_target_location_id == goal):
                state.status = "dwelling"
                state.status_reason = None
            state.waypoints = [state.loc]
            return "break"
        state.cur_clock = wait_until
        _record_routine_trace(state, state.loc, dwell_start, state.cur_clock)
        if max_dwell_cap_dt is not None and wait_until < dep_dt:
            state.status = "dwelling"
            state.status_reason = None
            state.waypoints = [state.loc]
            return "cap_hit"
    if state.status != "waiting_at_threshold":
        state.status = "moving"
        state.status_reason = None
    state.waypoints = route_wps
    state.stored_dep_at = format_world_timestamp(dep_dt)
    return "ready"


def _complete_routine_leg(
    state: _RoutineTickState,
    plan: MovementPlan,
    entries: list[RoutineEntry],
    u: str,
    v: str,
    goal: str,
    needed: float,
    location_names: Mapping[str, str],
    new_player_location_id: str | None,
    *,
    edges: Sequence[LocationEdge] = (),
    defer_lifecycle_to_pass2: bool = False,
) -> bool:
    """Finish edge u -> v and advance clock/target index; return True to keep looping."""
    leg_start_dt = state.cur_clock
    state.cur_clock = state.cur_clock + timedelta(seconds=needed * 60.0)
    _record_routine_trace(state, None, leg_start_dt, state.cur_clock)
    state.leg_elapsed = 0.0
    state.in_transit = False
    state.loc = v
    state.waypoints = state.waypoints[1:] if len(state.waypoints) > 1 else [state.loc]
    state.status_reason = None

    is_appt_goal = bool(
        state.active_appointment_id and any(a.id == state.active_appointment_id for a in state.appointments)
    )
    if new_player_location_id and state.loc == new_player_location_id:
        state.status = "paused_on_scene"
        if is_appt_goal:
            _record_routine_leg_appointment_arrival(
                state, goal, location_names, defer_lifecycle_to_pass2=defer_lifecycle_to_pass2
            )
        elif state.loc == goal and state.cur_clock >= state.arr_dt and entries:
            state.target_index, state.arr_dt = _next_occurrence_after(entries, state.target_index, state.arr_dt)
        room_name = location_names.get(state.loc, state.loc)
        _emit_routine_event(
            state,
            "arrived_at_player_location",
            from_loc=u,
            to_loc=state.loc,
            note=f"{state.unit_name} arrived at {room_name}.",
        )
        _record_routine_trace(state, state.loc, state.cur_clock, state.cur_clock)
        return False

    if state.loc == goal:
        if is_appt_goal:
            _record_routine_leg_appointment_arrival(
                state, goal, location_names, defer_lifecycle_to_pass2=defer_lifecycle_to_pass2
            )
            state.waypoints = [state.loc]
            state.status = "dwelling"
            return True
        if state.cur_clock < state.arr_dt:
            if state.eff_end_dt < state.arr_dt:
                state.cur_clock = state.eff_end_dt
                state.status = "dwelling"
                state.waypoints = [state.loc]
                return False
            state.cur_clock = state.arr_dt
        if entries:
            state.target_index, state.arr_dt = _next_occurrence_after(entries, state.target_index, state.arr_dt)
        state.waypoints = [state.loc]
        state.status = "dwelling"
        return True

    state.status = "moving"
    is_thr, thr_reason = resolve_threshold_arrival_at_node(
        state.loc,
        goal,
        edges,
        known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links,
        unit_speed_modifier=plan.unit_speed_modifier,
        location_names=location_names,
    )
    if is_thr:
        state.status = "waiting_at_threshold"
        state.blocked_target_location_id = goal
        state.status_reason = thr_reason
        state.waypoints = [state.loc]
        if new_player_location_id and goal == new_player_location_id:
            goal_name = location_names.get(goal, goal)
            _emit_routine_event(
                state,
                "knocked_at_threshold",
                from_loc=state.loc,
                to_loc=goal,
                note=f"{state.unit_name} knocked at the locked door to {goal_name}.",
            )
    return True


def _apply_appt_outcome_and_prepare_goal(
    state: _RoutineTickState,
    plan: MovementPlan,
    entries: list[RoutineEntry],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    *,
    defer_lifecycle_to_pass2: bool = False,
) -> tuple[Literal["continue", "break", "move_to_goal", "delegate_routine"], str | None, datetime | None]:
    next_r_loc: str | None = None
    next_r_dep_dt: datetime | None = None
    if entries and not state.in_transit:
        r_entry = entries[state.target_index]
        next_r_loc = r_entry.location_id
        if state.loc == next_r_loc:
            next_r_dep_dt = state.arr_dt
        else:
            next_r_dep_dt, _, _, _ = _evaluate_stop_departure(
                current_location_id=state.loc,
                entry=r_entry,
                arrival_dt=state.arr_dt,
                edges=edges,
                valid_location_ids=valid_location_ids,
                known_secret_links=plan.known_secret_links,
                bypass_blocked_links=plan.bypass_blocked_links,
                unit_speed_modifier=plan.unit_speed_modifier,
            )
    prev_len = len(state.appointments)
    prev_clock = state.cur_clock
    was_in_transit = state.in_transit
    out = step_appointment_tick(
        appointments=state.appointments,
        active_appointment_id=state.active_appointment_id,
        has_routine_entries=bool(entries),
        next_routine_location_id=next_r_loc,
        next_routine_dep_dt=next_r_dep_dt,
        loc=state.loc,
        cur_clock=state.cur_clock,
        eff_end_dt=state.eff_end_dt,
        waypoints=state.waypoints,
        leg_elapsed=state.leg_elapsed,
        in_transit=state.in_transit,
        status=state.status,
        plan=plan,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        meta=_unit_meta(state),
        events=state.events,
        defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
        deferred_skip_ids=state.deferred_skip_appt_ids,
    )
    if out.appointments is not None:
        state.appointments = out.appointments
    state.active_appointment_id = out.active_appointment_id
    if out.cur_clock is not None:
        if out.cur_clock > prev_clock:
            _record_routine_trace(state, None if was_in_transit else state.loc, prev_clock, out.cur_clock)
        state.cur_clock = out.cur_clock
    if out.status is not None:
        keep_wait = (
            out.action == "move_to_goal"
            and state.status == "waiting_at_threshold"
            and state.blocked_target_location_id == out.goal_location_id
        )
        if not keep_wait:
            state.status = out.status
            state.status_reason = out.status_reason
    else:
        state.status_reason = out.status_reason
    if out.waypoints is not None:
        state.waypoints = out.waypoints
    if out.in_transit is not None:
        state.in_transit = out.in_transit
    if out.leg_elapsed is not None:
        state.leg_elapsed = out.leg_elapsed
    if out.stored_dep_at is not None:
        state.stored_dep_at = out.stored_dep_at
    if len(state.appointments) < prev_len and out.active_appointment_id is None:
        state.did_multiday_fast_forward = False
    if out.action == "continue" and entries and out.active_appointment_id is None and len(state.appointments) < prev_len:
        state.target_index, state.arr_dt = _roll_to_active_routine_occurrence(
            entries=entries,
            initial_index=state.target_index,
            initial_arrival_dt=state.arr_dt,
            now_dt=state.cur_clock,
            current_location_id=state.loc,
            edges=edges,
            valid_location_ids=valid_location_ids,
            known_secret_links=plan.known_secret_links,
            bypass_blocked_links=plan.bypass_blocked_links,
            unit_speed_modifier=plan.unit_speed_modifier,
        )
    return out.action, out.goal_location_id, out.max_dwell_cap_dt


def _step_routine_tick(
    state: _RoutineTickState,
    plan: MovementPlan,
    entries: list[RoutineEntry],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    new_player_location_id: str | None,
    *,
    defer_lifecycle_to_pass2: bool = False,
) -> bool:
    """Execute one iteration of the Mode 2 tick loop. Return True to continue, False to break."""
    if not state.did_multiday_fast_forward and not state.in_transit and entries:
        ff_limit_dt = _resolve_multiday_fast_forward_limit_dt(
            state, plan, entries, edges, valid_location_ids
        )
        span_minutes = (
            (ff_limit_dt - state.cur_clock).total_seconds() / 60.0
            if ff_limit_dt is not None
            else 0.0
        )
        if span_minutes >= 2880.0:
            state.did_multiday_fast_forward = True
            if not _routine_cycle_touches_player(
                plan,
                state.loc,
                edges,
                valid_location_ids,
                new_player_location_id,
                active_target_index=state.target_index,
            ):
                if all(e.days_of_week is None for e in entries):
                    excess_days = max(0, int(span_minutes // 1440.0) - 1)
                else:
                    excess_days = max(0, int(span_minutes // 10080.0) - 1) * 7
                if excess_days > 0:
                    state.cur_clock = state.cur_clock + timedelta(days=excess_days)
                    state.arr_dt = state.arr_dt + timedelta(days=excess_days)

    goal: str | None = None
    cap_dt: datetime | None = None
    if state.appointments:
        appt_act, appt_goal, cap_dt = _apply_appt_outcome_and_prepare_goal(
            state, plan, entries, edges, valid_location_ids, location_names,
            defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
        )
        if appt_act == "continue":
            return bool(entries or state.appointments)
        if appt_act == "break":
            return False
        if appt_act == "move_to_goal":
            goal = appt_goal

    if goal is None:
        if not entries:
            return False
        goal = entries[state.target_index].location_id
        if goal not in valid_location_ids:
            was_blocked = state.status == "blocked"
            state.status = "blocked"
            state.status_reason = f"Target location '{goal}' no longer exists."
            state.in_transit = False
            state.leg_elapsed = 0.0
            state.waypoints = [state.loc]
            if not was_blocked:
                _emit_routine_event(
                    state, "blocked", from_loc=state.loc, to_loc=goal, note=f"{state.unit_name} stopped: {state.status_reason}"
                )
            return False

        if state.loc == goal and not state.in_transit:
            if state.cur_clock < state.arr_dt:
                wait_until = min(state.arr_dt, cap_dt) if cap_dt is not None else state.arr_dt
                dwell_start = state.cur_clock
                if state.eff_end_dt < wait_until:
                    state.cur_clock = state.eff_end_dt
                    _record_routine_trace(state, state.loc, dwell_start, state.cur_clock)
                    state.status = "dwelling"
                    state.status_reason = None
                    state.waypoints = [state.loc]
                    return False
                state.cur_clock = wait_until
                _record_routine_trace(state, state.loc, dwell_start, state.cur_clock)
                if cap_dt is not None and wait_until < state.arr_dt:
                    state.status = "dwelling"
                    state.waypoints = [state.loc]
                    return True
            state.target_index, state.arr_dt = _next_occurrence_after(entries, state.target_index, state.arr_dt)
            state.status = "dwelling"
            state.status_reason = None
            state.waypoints = [state.loc]
            return True

        if not state.in_transit:
            prep = _prepare_routine_departure_for_step(
                state, plan, entries, goal, edges, valid_location_ids, max_dwell_cap_dt=cap_dt
            )
            if prep == "break":
                return False
            if prep == "cap_hit":
                return True

    action, active_edge = _resolve_active_routine_edge(
        state, plan, goal, edges, new_player_location_id, location_names=location_names
    )
    if action == "break":
        if state.status == "waiting_at_threshold":
            return _advance_waiting_routine_clock(
                state, plan, entries, goal, edges, valid_location_ids, location_names, new_player_location_id
            )
        return False
    if action == "continue" or active_edge is None:
        return True

    u, v = state.waypoints[0], state.waypoints[1]
    leg_duration = compute_leg_duration_minutes(active_edge, plan.unit_speed_modifier)
    needed = max(0.0, leg_duration - state.leg_elapsed)
    avail_minutes = max(0.0, (state.eff_end_dt - state.cur_clock).total_seconds() / 60.0)

    if avail_minutes + 1e-9 < needed:
        transit_start = state.cur_clock
        state.leg_elapsed += avail_minutes
        state.cur_clock = state.eff_end_dt
        _record_routine_trace(state, None, transit_start, state.cur_clock)
        state.in_transit = True
        state.status = "moving"
        state.status_reason = None
        ratio = min(1.0, max(0.0, state.leg_elapsed / leg_duration))
        v_name = location_names.get(v, v)
        _emit_routine_event(
            state,
            "in_transit",
            from_loc=u,
            to_loc=v,
            next_wp=v,
            ratio=round(ratio, 4),
            note=f"{state.unit_name} is in transit toward {v_name}.",
        )
        return False

    return _complete_routine_leg(
        state, plan, entries, u, v, goal, needed, location_names, new_player_location_id,
        edges=edges,
        defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
    )


def advance_routine_movement_plan(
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
    """Advance one Mode 2 daily clock routine or appointment unit deterministically."""
    if is_plan_paused_in_party(plan):
        return current_location_id, plan, []
    entries = list(plan.routine_entries)
    appointments = list(plan.appointments)
    if not entries and not appointments:
        return current_location_id, plan, []

    new_dt = parse_world_timestamp(new_world_timestamp)
    if new_dt is None:
        return current_location_id, _make_invalid_clock_routine_plan(plan, current_location_id), []

    prev_dt = parse_world_timestamp(prev_world_timestamp)
    if prev_dt is not None and new_dt < prev_dt:
        return current_location_id, plan, []
    if prev_dt is None:
        prev_dt = new_dt - timedelta(minutes=max(0.0, float(elapsed_minutes)))

    ref_ts = new_world_timestamp or format_world_timestamp(new_dt)
    meta = AppointmentUnitMeta(unit_kind, unit_id, unit_name, party_id, character_id)
    early = _handle_routine_hold_or_noop(
        plan=plan,
        current_location_id=current_location_id,
        prev_dt=prev_dt,
        new_dt=new_dt,
        elapsed_minutes=elapsed_minutes,
        ref_ts=ref_ts,
        meta=meta,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        start_player_location_id=start_player_location_id,
        new_player_location_id=new_player_location_id,
        co_located_hold=co_located_hold,
        allow_initial_co_located_departure=allow_initial_co_located_departure,
        trace_sink=trace_sink,
        defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
    )
    if early is not None:
        return early

    if (
        plan.status == "blocked"
        and entries
        and not appointments
        and entries[plan.target_index if 0 <= plan.target_index < len(entries) else 0].location_id not in valid_location_ids
    ):
        if trace_sink is not None:
            trace_sink.record(current_location_id, prev_dt, max(prev_dt, new_dt))
        return current_location_id, plan, []

    eff_end_dt = new_dt if new_dt > prev_dt else prev_dt + timedelta(minutes=max(0.0, float(elapsed_minutes)))
    status = plan.status
    status_reason = plan.status_reason
    if entries:
        target_index, arr_dt = _resolve_anchor_occurrence(entries, plan.target_index, prev_dt, plan.scheduled_arrival_at)
        if status == "paused_on_scene" or not plan.in_transit:
            target_index, arr_dt = _roll_to_active_routine_occurrence(
                entries=entries,
                initial_index=target_index,
                initial_arrival_dt=arr_dt,
                now_dt=prev_dt,
                current_location_id=current_location_id,
                edges=edges,
                valid_location_ids=valid_location_ids,
                known_secret_links=plan.known_secret_links,
                bypass_blocked_links=plan.bypass_blocked_links,
                unit_speed_modifier=plan.unit_speed_modifier,
            )
    else:
        target_index, arr_dt = 0, eff_end_dt
    if status == "paused_on_scene":
        status = "dwelling"
        status_reason = None

    state = _RoutineTickState(
        unit_kind=unit_kind,
        unit_id=unit_id,
        unit_name=unit_name,
        party_id=party_id,
        character_id=character_id,
        loc=current_location_id,
        initial_loc=current_location_id,
        cur_clock=prev_dt,
        eff_end_dt=eff_end_dt,
        target_index=target_index,
        arr_dt=arr_dt,
        waypoints=list(plan.waypoints) or [current_location_id],
        leg_elapsed=float(plan.leg_elapsed_minutes),
        in_transit=bool(plan.in_transit),
        status=status,
        status_reason=status_reason,
        blocked_target_location_id=plan.blocked_target_location_id if status == "waiting_at_threshold" else None,
        stored_dep_at=plan.scheduled_departure_at,
        appointments=appointments,
        active_appointment_id=plan.active_appointment_id,
        trace_sink=trace_sink,
    )

    steps = 0
    while state.cur_clock < state.eff_end_dt and steps < MAX_TICK_STEPS:
        steps += 1
        if not _step_routine_tick(
            state, plan, entries, edges, valid_location_ids, location_names, new_player_location_id,
            defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
        ):
            break

    if state.cur_clock < state.eff_end_dt:
        _record_routine_trace(state, None if state.in_transit else state.loc, state.cur_clock, state.eff_end_dt)
    elif state.trace_sink is not None:
        _record_routine_trace(state, None if state.in_transit else state.loc, state.eff_end_dt, state.eff_end_dt)

    return _finalize_routine_plan(state, plan, entries, edges, valid_location_ids, location_names, new_player_location_id)


def _sync_handoff_clock_plan(
    *,
    handoff_plan: MovementPlan,
    loc: str,
    handoff_dt: datetime,
    sync_ts: str,
    on_scene: bool,
    rolled_arr_dt: datetime,
    entries: list[RoutineEntry],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    meta: AppointmentUnitMeta,
    defer_lifecycle_to_pass2: bool = False,
) -> tuple[MovementPlan | None, list[MovementEvent]]:
    if defer_lifecycle_to_pass2:
        rec_plan: MovementPlan | None = handoff_plan
        rec_evs: list[MovementEvent] = []
    else:
        rec_plan, rec_evs = reconcile_held_plan_appointments(
            handoff_plan,
            current_location_id=loc,
            world_timestamp=sync_ts,
            meta=meta,
            location_names=location_names,
            valid_location_ids=valid_location_ids,
        )
        if rec_plan is None:
            return None, rec_evs
    cue = evaluate_routine_schedule_state(
        rec_plan, current_location_id=loc, world_timestamp=sync_ts, edges=edges, valid_location_ids=valid_location_ids
    )
    if cue.blocked_reason:
        return (
            rec_plan.model_copy(
                update={
                    "status": "blocked",
                    "status_reason": cue.blocked_reason,
                    "target_index": cue.target_index,
                    "scheduled_arrival_at": cue.scheduled_arrival_at,
                    "scheduled_departure_at": None,
                }
            ),
            rec_evs,
        )
    if entries and not cue.is_appointment:
        eff_arr_dt = parse_world_timestamp(cue.scheduled_arrival_at) or rolled_arr_dt
        dep_dt, _, wps, _ = _evaluate_stop_departure(
            current_location_id=loc,
            entry=entries[cue.target_index],
            arrival_dt=eff_arr_dt,
            edges=edges,
            valid_location_ids=valid_location_ids,
            known_secret_links=rec_plan.known_secret_links,
            bypass_blocked_links=rec_plan.bypass_blocked_links,
            unit_speed_modifier=rec_plan.unit_speed_modifier,
        )
    else:
        dep_dt = parse_world_timestamp(cue.scheduled_departure_at)
        wps = [loc]
    is_overdue = on_scene and cue.cue_kind == "overdue"
    next_status: MovementPlanStatus = (
        "paused_on_scene"
        if on_scene
        else ("moving" if (not cue.is_at_target_room and dep_dt is not None and handoff_dt >= dep_dt) else "dwelling")
    )
    synced = rec_plan.model_copy(
        update={
            "status": next_status,
            "target_index": cue.target_index,
            "waypoints": wps or [loc],
            "scheduled_arrival_at": cue.scheduled_arrival_at,
            "scheduled_departure_at": cue.scheduled_departure_at,
            "delayed_target_location_id": cue.target_location_id if is_overdue else None,
            "delayed_target_time": cue.target_time if is_overdue else None,
            "delayed_label": cue.label if is_overdue else None,
            "intended_departure_time": cue.intended_departure_time if is_overdue else None,
            "late_by_minutes": cue.late_by_minutes if is_overdue else 0,
        }
    )
    return synced, rec_evs


def handoff_completed_route_to_clock_plan(
    *,
    meta: AppointmentUnitMeta,
    loc: str,
    remaining_minutes: float,
    prior_events: list[MovementEvent],
    plan: MovementPlan,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    elapsed_minutes: float,
    new_player_location_id: str | None,
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
    trace_sink: TraceSink | None = None,
    defer_lifecycle_to_pass2: bool = False,
) -> tuple[str, MovementPlan | None, list[MovementEvent]] | None:
    """Clear a completed non-looping Route and resume any Appointments/Routine via smart catch-up."""
    if not plan.routine_entries and not plan.appointments:
        return None
    end_dt = parse_world_timestamp(new_world_timestamp)
    prev_dt = parse_world_timestamp(prev_world_timestamp)
    if end_dt is None and prev_dt is None:
        return None
    if end_dt is not None:
        handoff_dt = end_dt - timedelta(seconds=round(max(0.0, remaining_minutes) * 60.0))
    else:
        assert prev_dt is not None
        consumed = max(0.0, float(elapsed_minutes) - max(0.0, remaining_minutes))
        handoff_dt = prev_dt + timedelta(seconds=round(consumed * 60.0))
        end_dt = prev_dt + timedelta(seconds=round(float(elapsed_minutes) * 60.0))

    entries = list(plan.routine_entries)
    if entries:
        prior_occ = _find_latest_occurrence_at_or_before(entries, handoff_dt)
        seed_idx, seed_arr_dt = (
            prior_occ if prior_occ is not None else _find_earliest_occurrence_strictly_after(entries, handoff_dt)
        )
        rolled_idx, rolled_arr_dt = _roll_to_active_routine_occurrence(
            entries=entries,
            initial_index=seed_idx,
            initial_arrival_dt=seed_arr_dt,
            now_dt=handoff_dt,
            current_location_id=loc,
            edges=edges,
            valid_location_ids=valid_location_ids,
            known_secret_links=plan.known_secret_links,
            bypass_blocked_links=plan.bypass_blocked_links,
            unit_speed_modifier=plan.unit_speed_modifier,
        )
        sched_arr_str = format_world_timestamp(rolled_arr_dt)
    else:
        rolled_idx, rolled_arr_dt = 0, handoff_dt
        sched_arr_str = plan.appointments[0].scheduled_arrival_at

    handoff_ts, end_ts = format_world_timestamp(handoff_dt), format_world_timestamp(end_dt)
    on_scene = bool(new_player_location_id and loc == new_player_location_id)
    handoff_plan = MovementPlan(
        mode="routine",
        route_stops=[],
        target_location_ids=[],
        loop=bool(entries),
        dwell_minutes=0,
        unit_speed_modifier=plan.unit_speed_modifier,
        known_secret_links=list(plan.known_secret_links),
        bypass_blocked_links=list(plan.bypass_blocked_links),
        routine_entries=entries,
        appointments=list(plan.appointments),
        status="paused_on_scene" if on_scene else "dwelling",
        target_index=rolled_idx,
        waypoints=[loc],
        scheduled_arrival_at=sched_arr_str,
    )
    if remaining_minutes > 1e-9 and not on_scene:
        r_loc, r_plan, r_evs = advance_routine_movement_plan(
            unit_kind=meta.unit_kind,
            unit_id=meta.unit_id,
            unit_name=meta.unit_name,
            party_id=meta.party_id,
            character_id=meta.character_id,
            current_location_id=loc,
            plan=handoff_plan,
            edges=edges,
            valid_location_ids=valid_location_ids,
            location_names=location_names,
            elapsed_minutes=remaining_minutes,
            start_player_location_id=None,
            new_player_location_id=new_player_location_id,
            prev_world_timestamp=handoff_ts,
            new_world_timestamp=end_ts,
            co_located_hold=False,
            trace_sink=trace_sink,
            defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
        )
        return r_loc, r_plan, [*prior_events, *r_evs]

    if trace_sink is not None:
        trace_sink.record(loc, handoff_dt, end_dt)
    synced, rec_evs = _sync_handoff_clock_plan(
        handoff_plan=handoff_plan,
        loc=loc,
        handoff_dt=handoff_dt,
        sync_ts=end_ts if on_scene else handoff_ts,
        on_scene=on_scene,
        rolled_arr_dt=rolled_arr_dt,
        entries=entries,
        edges=edges,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        meta=meta,
        defer_lifecycle_to_pass2=defer_lifecycle_to_pass2,
    )
    return loc, synced, [*prior_events, *rec_evs]
