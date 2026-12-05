"""Mode 2 daily clock routine single-unit advancement."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from app.engine.movement.routines import (
    _evaluate_stop_departure,
    _next_occurrence_after,
    _resolve_anchor_occurrence,
    _roll_to_active_routine_occurrence,
    evaluate_routine_schedule_state,
)
from app.engine.movement.routing import (
    MAX_TICK_STEPS,
    _select_best_traversable_edge,
    compute_leg_duration_minutes,
    compute_shortest_path,
)
from app.engine.world_clock import format_world_timestamp, parse_world_timestamp
from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    MovementPlanStatus,
    RoutineEntry,
    is_plan_paused_in_party,
)
from app.schemas.world import LocationEdge

RoutineEventKind = Literal[
    "moved",
    "in_transit",
    "arrived_destination",
    "arrived_at_player_location",
    "rerouted",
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
    did_multiday_fast_forward: bool = False
    events: list[MovementEvent] = field(default_factory=list)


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
    is_overdue = cue.cue_kind == "overdue"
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
        return "ready", active_edge

    was_in_transit = state.in_transit
    if was_in_transit:
        state.in_transit = False
        state.leg_elapsed = 0.0
        if new_player_location_id and state.loc == new_player_location_id:
            state.status = "paused_on_scene"
            state.waypoints = [state.loc]
            return "break", None
    path_res = compute_shortest_path(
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
    if was_in_transit:
        _emit_routine_event(
            state,
            "rerouted",
            from_loc=state.loc,
            to_loc=goal,
            note=f"{state.unit_name} rerouted around a disrupted path.",
        )
    state.waypoints = path_res[0]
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


def _prepare_routine_departure_for_step(
    state: _RoutineTickState,
    plan: MovementPlan,
    entries: list[RoutineEntry],
    goal: str,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
) -> Literal["ready", "break"]:
    """Evaluate departure deadline when stationary; return 'break' to pause/halt tick loop."""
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
        if state.eff_end_dt <= dep_dt:
            state.cur_clock = state.eff_end_dt
            state.status = "dwelling"
            state.status_reason = None
            state.waypoints = [state.loc]
            return "break"
        state.cur_clock = dep_dt
    state.waypoints = route_wps
    state.stored_dep_at = format_world_timestamp(dep_dt)
    state.status = "moving"
    state.status_reason = None
    return "ready"


def _complete_routine_leg(
    state: _RoutineTickState,
    entries: list[RoutineEntry],
    u: str,
    v: str,
    goal: str,
    needed: float,
    location_names: Mapping[str, str],
    new_player_location_id: str | None,
) -> bool:
    """Finish edge u -> v and advance clock/target index; return True to keep looping."""
    state.cur_clock = state.cur_clock + timedelta(seconds=needed * 60.0)
    state.leg_elapsed = 0.0
    state.in_transit = False
    state.loc = v
    state.waypoints = state.waypoints[1:] if len(state.waypoints) > 1 else [state.loc]
    state.status_reason = None

    if new_player_location_id and state.loc == new_player_location_id:
        state.status = "paused_on_scene"
        if state.loc == goal and state.cur_clock >= state.arr_dt:
            state.target_index, state.arr_dt = _next_occurrence_after(
                entries, state.target_index, state.arr_dt
            )
        room_name = location_names.get(state.loc, state.loc)
        _emit_routine_event(
            state,
            "arrived_at_player_location",
            from_loc=u,
            to_loc=state.loc,
            note=f"{state.unit_name} arrived at {room_name}.",
        )
        return False

    if state.loc == goal:
        if state.cur_clock < state.arr_dt:
            if state.eff_end_dt < state.arr_dt:
                state.cur_clock = state.eff_end_dt
                state.status = "dwelling"
                state.status_reason = None
                state.waypoints = [state.loc]
                return False
            state.cur_clock = state.arr_dt
        state.target_index, state.arr_dt = _next_occurrence_after(
            entries, state.target_index, state.arr_dt
        )
        state.waypoints = [state.loc]
        state.status = "dwelling"
        state.status_reason = None
        return True

    state.status = "moving"
    return True


def _step_routine_tick(
    state: _RoutineTickState,
    plan: MovementPlan,
    entries: list[RoutineEntry],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    new_player_location_id: str | None,
) -> bool:
    """Execute one iteration of the Mode 2 tick loop. Return True to continue, False to break."""
    if not state.did_multiday_fast_forward and not state.in_transit:
        span_minutes = (state.eff_end_dt - state.cur_clock).total_seconds() / 60.0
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
                    excess_weeks = max(0, int(span_minutes // 10080.0) - 1)
                    excess_days = excess_weeks * 7
                if excess_days > 0:
                    state.cur_clock = state.cur_clock + timedelta(days=excess_days)
                    state.arr_dt = state.arr_dt + timedelta(days=excess_days)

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
                state,
                "blocked",
                from_loc=state.loc,
                to_loc=goal,
                note=f"{state.unit_name} stopped: {state.status_reason}",
            )
        return False

    if state.loc == goal and not state.in_transit:
        if state.cur_clock < state.arr_dt:
            if state.eff_end_dt < state.arr_dt:
                state.cur_clock = state.eff_end_dt
                state.status = "dwelling"
                state.status_reason = None
                state.waypoints = [state.loc]
                return False
            state.cur_clock = state.arr_dt
        state.target_index, state.arr_dt = _next_occurrence_after(
            entries, state.target_index, state.arr_dt
        )
        state.status = "dwelling"
        state.status_reason = None
        state.waypoints = [state.loc]
        return True

    if not state.in_transit and _prepare_routine_departure_for_step(
        state, plan, entries, goal, edges, valid_location_ids
    ) == "break":
        return False

    action, active_edge = _resolve_active_routine_edge(
        state, plan, goal, edges, new_player_location_id
    )
    if action == "break":
        return False
    if action == "continue" or active_edge is None:
        return True

    u = state.waypoints[0]
    v = state.waypoints[1]
    leg_duration = compute_leg_duration_minutes(active_edge, plan.unit_speed_modifier)
    needed = max(0.0, leg_duration - state.leg_elapsed)
    avail_minutes = max(0.0, (state.eff_end_dt - state.cur_clock).total_seconds() / 60.0)

    if avail_minutes + 1e-9 < needed:
        state.leg_elapsed += avail_minutes
        state.cur_clock = state.eff_end_dt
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
        state, entries, u, v, goal, needed, location_names, new_player_location_id
    )


def _finalize_routine_plan(
    state: _RoutineTickState,
    plan: MovementPlan,
    entries: list[RoutineEntry],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    new_player_location_id: str | None,
) -> tuple[str, MovementPlan, list[MovementEvent]]:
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

    eff_ts_str = format_world_timestamp(state.eff_end_dt)
    sched_arr_str = format_world_timestamp(state.arr_dt)
    if state.status == "blocked":
        final_plan = plan.model_copy(
            update={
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
        unit_speed_modifier=plan.unit_speed_modifier,
        known_secret_links=list(plan.known_secret_links),
        bypass_blocked_links=list(plan.bypass_blocked_links),
        status=state.status,
        status_reason=state.status_reason,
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
) -> tuple[str, MovementPlan, list[MovementEvent]]:
    """Advance one Mode 2 daily clock routine unit deterministically."""
    if is_plan_paused_in_party(plan):
        return current_location_id, plan, []
    entries = list(plan.routine_entries)
    if not entries:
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
    if _should_hold_routine_on_scene(
        current_location_id=current_location_id,
        plan=plan,
        start_player_location_id=start_player_location_id,
        new_player_location_id=new_player_location_id,
        co_located_hold=co_located_hold,
        allow_initial_co_located_departure=allow_initial_co_located_departure,
    ):
        return (
            current_location_id,
            _sync_routine_hold_plan(
                current_location_id, plan, ref_ts, edges=edges, valid_location_ids=valid_location_ids
            ),
            [],
        )

    if elapsed_minutes <= 0 and new_dt <= prev_dt:
        if (
            not plan.in_transit
            and new_player_location_id
            and current_location_id == new_player_location_id
            and plan.status != "blocked"
        ):
            return (
                current_location_id,
                _sync_routine_hold_plan(
                    current_location_id,
                    plan,
                    ref_ts,
                    edges=edges,
                    valid_location_ids=valid_location_ids,
                ),
                [],
            )
        return current_location_id, plan, []

    if plan.status == "blocked" and (
        entries[plan.target_index if 0 <= plan.target_index < len(entries) else 0].location_id
        not in valid_location_ids
    ):
        return current_location_id, plan, []

    eff_end_dt = (
        new_dt if new_dt > prev_dt else prev_dt + timedelta(minutes=max(0.0, float(elapsed_minutes)))
    )
    target_index, arr_dt = _resolve_anchor_occurrence(
        entries, plan.target_index, prev_dt, plan.scheduled_arrival_at
    )
    status = plan.status
    status_reason = plan.status_reason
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
        stored_dep_at=plan.scheduled_departure_at,
    )

    steps = 0
    while state.cur_clock < state.eff_end_dt and steps < MAX_TICK_STEPS:
        steps += 1
        if not _step_routine_tick(
            state, plan, entries, edges, valid_location_ids, location_names, new_player_location_id
        ):
            break

    return _finalize_routine_plan(
        state, plan, entries, edges, valid_location_ids, location_names, new_player_location_id
    )
