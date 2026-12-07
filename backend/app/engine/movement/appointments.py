"""One-time dated appointment scheduling, lookahead conflict checks, and chronological tick logic."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
import math
from typing import Literal

from app.engine.movement.routing import (
    UPCOMING_ROUTINE_WINDOW_MINUTES,
    _select_best_traversable_edge,
    compute_leg_duration_minutes,
    compute_shortest_path,
)
from app.engine.world_clock import format_world_timestamp, parse_world_timestamp
from app.schemas.party import (
    AppointmentEntry,
    MovementEvent,
    MovementLinkOverride,
    MovementPlan,
    MovementPlanStatus,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    format_routine_hhmm,
)
from app.schemas.world import LocationEdge

AppointmentEventKind = Literal["appointment_completed", "appointment_missed", "blocked"]


@dataclass
class AppointmentUnitMeta:
    unit_kind: Literal["party", "solo"]
    unit_id: str
    unit_name: str
    party_id: str | None
    character_id: str | None


@dataclass
class AppointmentCueData:
    """Evaluated live cue telemetry for the earliest relevant pending appointment."""

    cue_kind: Literal["none", "upcoming", "overdue"]
    appointment_id: str
    scheduled_arrival_at: str
    scheduled_departure_at: str | None
    intended_departure_time: str | None
    target_location_id: str | None
    target_time: str
    label: str | None
    late_by_minutes: int
    approaching_minutes: int | None
    is_at_target_room: bool
    is_secret_target: bool
    blocked_reason: str | None = None
    suppress_routine_cues: bool = False


@dataclass
class AppointmentStepOutcome:
    """Result of evaluating appointments at the start of one clock tick."""

    action: Literal["continue", "break", "move_to_goal", "delegate_routine"]
    goal_location_id: str | None = None
    max_dwell_cap_dt: datetime | None = None
    appointments: list[AppointmentEntry] | None = None
    active_appointment_id: str | None = None
    cur_clock: datetime | None = None
    status: MovementPlanStatus | None = None
    status_reason: str | None = None
    waypoints: list[str] | None = None
    in_transit: bool | None = None
    leg_elapsed: float | None = None
    stored_dep_at: str | None = None


def appointment_scheduled_dt(appt: AppointmentEntry) -> datetime:
    parsed = parse_world_timestamp(appt.scheduled_arrival_at)
    if parsed is None:
        raise ValueError(f"Invalid appointment timestamp '{appt.scheduled_arrival_at}'.")
    return parsed


def appointment_miss_dt(appt: AppointmentEntry) -> datetime:
    return appointment_scheduled_dt(appt) + timedelta(minutes=int(appt.grace_minutes))


def appointment_completion_dt(appt: AppointmentEntry) -> datetime:
    sched_dt = appointment_scheduled_dt(appt)
    arr_dt = parse_world_timestamp(appt.arrived_at) if appt.arrived_at else None
    anchor = max(sched_dt, arr_dt) if arr_dt is not None else sched_dt
    return anchor + timedelta(minutes=int(appt.linger_minutes))


def _format_appt_target_time(sched_dt: datetime, now_dt: datetime) -> str:
    if sched_dt.date() == now_dt.date():
        return format_routine_hhmm(sched_dt.hour, sched_dt.minute)
    return format_world_timestamp(sched_dt)


def _format_appt_desc(appt: AppointmentEntry, location_names: Mapping[str, str]) -> str:
    loc_name = location_names.get(appt.location_id, appt.location_id)
    if appt.label:
        return f"'{appt.label}' at {loc_name} ({appt.scheduled_arrival_at})"
    return f"at {loc_name} ({appt.scheduled_arrival_at})"


def _emit_appt_event(
    events: list[MovementEvent],
    meta: AppointmentUnitMeta,
    kind: AppointmentEventKind,
    from_loc: str,
    to_loc: str,
    note: str,
) -> None:
    events.append(
        MovementEvent(
            unit_kind=meta.unit_kind,
            unit_id=meta.unit_id,
            unit_name=meta.unit_name,
            party_id=meta.party_id,
            character_id=meta.character_id,
            kind=kind,
            from_location_id=from_loc,
            to_location_id=to_loc,
            note=note,
        )
    )


def _emit_missed_appt(
    events: list[MovementEvent],
    meta: AppointmentUnitMeta,
    loc: str,
    appt: AppointmentEntry,
    location_names: Mapping[str, str],
    *,
    missing_location: bool = False,
) -> None:
    note = (
        f"{meta.unit_name} missed appointment ({appt.scheduled_arrival_at}): target location no longer exists."
        if missing_location
        else f"{meta.unit_name} missed appointment {_format_appt_desc(appt, location_names)}."
    )
    _emit_appt_event(events, meta, "appointment_missed", loc, appt.location_id, note)


def _compute_waypoints_travel_minutes(
    waypoints: Sequence[str],
    edges: Sequence[LocationEdge],
    *,
    known_secret_links: Sequence[MovementLinkOverride] = (),
    bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    unit_speed_modifier: float = 1.0,
) -> float | None:
    if len(waypoints) <= 1:
        return 0.0
    total = 0.0
    for i in range(len(waypoints) - 1):
        edge = _select_best_traversable_edge(
            waypoints[i],
            waypoints[i + 1],
            edges,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
            unit_speed_modifier=unit_speed_modifier,
        )
        if edge is None:
            return None
        total += compute_leg_duration_minutes(edge, unit_speed_modifier)
    return total


def evaluate_appointment_departure(
    *,
    current_location_id: str,
    appt: AppointmentEntry,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str] | None,
    known_secret_links: Sequence[MovementLinkOverride],
    bypass_blocked_links: Sequence[MovementLinkOverride],
    unit_speed_modifier: float,
    in_transit: bool = False,
    waypoints: Sequence[str] = (),
    leg_elapsed_minutes: float = 0.0,
    fallback_departure_at: str | None = None,
) -> tuple[datetime | None, bool, list[str], str | None]:
    """Compute required departure timestamp and shortest waypoints for a single appointment."""
    arrival_dt = appointment_scheduled_dt(appt)
    goal = appt.location_id
    if goal == SECRET_ROUTINE_LOCATION_SENTINEL:
        parsed_fb = parse_world_timestamp(fallback_departure_at)
        return (parsed_fb if parsed_fb is not None else arrival_dt), True, [current_location_id], None
    if valid_location_ids is not None and goal not in valid_location_ids:
        return None, False, [current_location_id], f"Target location '{goal}' no longer exists."
    if current_location_id == goal and not in_transit:
        return arrival_dt, True, [current_location_id], None
    if in_transit and len(waypoints) >= 2 and waypoints[-1] == goal:
        parsed_fb = parse_world_timestamp(fallback_departure_at)
        rem_mins = _compute_waypoints_travel_minutes(
            waypoints,
            edges,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
            unit_speed_modifier=unit_speed_modifier,
        )
        if rem_mins is not None:
            dep = parsed_fb or (
                arrival_dt - timedelta(seconds=round(max(0.0, rem_mins - leg_elapsed_minutes) * 60.0))
            )
            return dep, True, list(waypoints), None
    path_res = compute_shortest_path(
        current_location_id,
        goal,
        edges,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        unit_speed_modifier=unit_speed_modifier,
    )
    if path_res is None:
        return None, False, [current_location_id], "No passable route to destination."
    path, travel_mins = path_res
    return arrival_dt - timedelta(seconds=round(travel_mins * 60.0)), True, path, None


def is_routine_stop_conflicting_with_appointment(
    *,
    cur_clock: datetime,
    current_location_id: str,
    routine_location_id: str,
    routine_dep_dt: datetime,
    appt: AppointmentEntry,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str] | None,
    known_secret_links: Sequence[MovementLinkOverride],
    bypass_blocked_links: Sequence[MovementLinkOverride],
    unit_speed_modifier: float,
) -> bool:
    """Return True when departing for a Routine stop would make the unit miss or trap away from appt."""
    if routine_location_id == appt.location_id:
        return False
    if valid_location_ids is not None and (
        routine_location_id not in valid_location_ids or appt.location_id not in valid_location_ids
    ):
        return False

    t1 = 0.0
    if current_location_id != routine_location_id:
        p1 = compute_shortest_path(
            current_location_id,
            routine_location_id,
            edges,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
            unit_speed_modifier=unit_speed_modifier,
        )
        if p1 is None:
            return False
        t1 = p1[1]

    p2 = compute_shortest_path(
        routine_location_id,
        appt.location_id,
        edges,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        unit_speed_modifier=unit_speed_modifier,
    )
    if p2 is None:
        return True
    projected = max(cur_clock, routine_dep_dt) + timedelta(seconds=round((t1 + p2[1]) * 60.0))
    return projected > appointment_scheduled_dt(appt)


def _select_active_cue_appointment(
    appointments: Sequence[AppointmentEntry],
    now_dt: datetime,
) -> AppointmentEntry | None:
    for appt in appointments:
        if appt.arrived_at is None:
            if now_dt <= appointment_miss_dt(appt):
                return appt
        elif now_dt < appointment_completion_dt(appt):
            return appt
    return None


def evaluate_appointment_schedule_state(
    plan: MovementPlan,
    *,
    current_location_id: str,
    now_dt: datetime,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str] | None = None,
    non_secret_reachable_ids: set[str] | None = None,
) -> AppointmentCueData | None:
    """Evaluate the earliest relevant pending appointment for cues or appointment-only telemetry."""
    if not plan.appointments or plan.route_stops:
        return None
    appt = _select_active_cue_appointment(plan.appointments, now_dt)
    if appt is None:
        return None

    sched_dt = appointment_scheduled_dt(appt)
    target_time_str = _format_appt_target_time(sched_dt, now_dt)
    is_secret = bool(
        appt.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
        or (non_secret_reachable_ids is not None and appt.location_id not in non_secret_reachable_ids)
    )
    safe_loc = None if is_secret else appt.location_id
    safe_label = None if is_secret else appt.label

    def _cue(
        kind: Literal["none", "upcoming", "overdue"],
        *,
        sched_dep: str | None,
        intended_dep: str | None,
        late_mins: int = 0,
        approaching: int | None = None,
        at_room: bool = False,
        blocked_reason: str | None = None,
        suppress_routine: bool = True,
    ) -> AppointmentCueData:
        return AppointmentCueData(
            cue_kind=kind,
            appointment_id=appt.id,
            scheduled_arrival_at=appt.scheduled_arrival_at,
            scheduled_departure_at=sched_dep,
            intended_departure_time=intended_dep,
            target_location_id=safe_loc,
            target_time=target_time_str,
            label=safe_label,
            late_by_minutes=late_mins,
            approaching_minutes=approaching,
            is_at_target_room=at_room,
            is_secret_target=is_secret,
            blocked_reason=blocked_reason,
            suppress_routine_cues=suppress_routine,
        )

    if current_location_id == appt.location_id and not plan.in_transit:
        return _cue(
            "none",
            sched_dep=appt.scheduled_arrival_at,
            intended_dep=format_routine_hhmm(sched_dt.hour, sched_dt.minute),
            at_room=True,
        )

    dep_dt, ok, _, err = evaluate_appointment_departure(
        current_location_id=current_location_id,
        appt=appt,
        edges=edges,
        valid_location_ids=valid_location_ids,
        known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links,
        unit_speed_modifier=plan.unit_speed_modifier,
        in_transit=plan.in_transit and plan.active_appointment_id == appt.id,
        waypoints=plan.waypoints,
        leg_elapsed_minutes=plan.leg_elapsed_minutes,
        fallback_departure_at=plan.scheduled_departure_at,
    )
    if not ok or dep_dt is None:
        if not plan.routine_entries or now_dt >= sched_dt or dep_dt is None:
            return _cue(
                "none",
                sched_dep=None,
                intended_dep=None,
                blocked_reason="Target destination is unavailable." if is_secret else err,
            )
        return None

    dep_hhmm = format_routine_hhmm(dep_dt.hour, dep_dt.minute)
    sched_dep_str = format_world_timestamp(dep_dt)
    if now_dt > dep_dt:
        late_secs = (now_dt - dep_dt).total_seconds()
        return _cue("overdue", sched_dep=sched_dep_str, intended_dep=dep_hhmm, late_mins=max(1, int(late_secs // 60)))

    delta_secs = (dep_dt - now_dt).total_seconds()
    if 0 <= delta_secs <= UPCOMING_ROUTINE_WINDOW_MINUTES * 60:
        approaching = 0 if delta_secs <= 0 else max(1, int(math.ceil(delta_secs / 60.0)))
        return _cue("upcoming", sched_dep=sched_dep_str, intended_dep=dep_hhmm, approaching=approaching)

    if not plan.routine_entries:
        return _cue("none", sched_dep=sched_dep_str, intended_dep=dep_hhmm, suppress_routine=False)
    return None


def _should_expire_mid_transit(
    *,
    appt: AppointmentEntry,
    miss_dt: datetime,
    loc: str,
    cur_clock: datetime,
    eff_end_dt: datetime,
    waypoints: Sequence[str],
    leg_elapsed: float,
    plan: MovementPlan,
    edges: Sequence[LocationEdge],
) -> bool:
    if len(waypoints) < 2 or waypoints[0] != loc:
        return False
    edge = _select_best_traversable_edge(
        waypoints[0],
        waypoints[1],
        edges,
        known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links,
        unit_speed_modifier=plan.unit_speed_modifier,
    )
    if edge is None:
        return False
    needed = max(0.0, compute_leg_duration_minutes(edge, plan.unit_speed_modifier) - leg_elapsed)
    leg_finish_dt = cur_clock + timedelta(seconds=round(needed * 60.0))
    if waypoints[1] == appt.location_id and leg_finish_dt <= miss_dt and leg_finish_dt <= eff_end_dt:
        return False
    return eff_end_dt > miss_dt and leg_finish_dt > miss_dt


def _step_at_appointment_room(
    *,
    appts: list[AppointmentEntry],
    loc: str,
    cur_clock: datetime,
    eff_end_dt: datetime,
    meta: AppointmentUnitMeta,
    location_names: Mapping[str, str],
    events: list[MovementEvent],
) -> AppointmentStepOutcome:
    appt = appts[0]
    if appt.arrived_at is None:
        appt = appt.model_copy(update={"arrived_at": format_world_timestamp(cur_clock)})
        appts[0] = appt
    complete_dt = appointment_completion_dt(appt)
    if cur_clock < complete_dt:
        if eff_end_dt < complete_dt:
            return AppointmentStepOutcome(
                action="break",
                appointments=appts,
                active_appointment_id=appt.id,
                cur_clock=eff_end_dt,
                status="dwelling",
                waypoints=[loc],
            )
        cur_clock = complete_dt
    _emit_appt_event(
        events,
        meta,
        "appointment_completed",
        loc,
        loc,
        f"{meta.unit_name} completed appointment {_format_appt_desc(appt, location_names)}.",
    )
    return AppointmentStepOutcome(
        action="continue",
        appointments=appts[1:],
        active_appointment_id=None,
        cur_clock=cur_clock,
        status="dwelling",
        waypoints=[loc],
    )


def _step_blocked_appointment(
    *,
    appts: list[AppointmentEntry],
    loc: str,
    miss_dt: datetime,
    eff_end_dt: datetime,
    err: str | None,
    status: MovementPlanStatus,
    meta: AppointmentUnitMeta,
    location_names: Mapping[str, str],
    events: list[MovementEvent],
) -> AppointmentStepOutcome:
    appt = appts[0]
    if status != "blocked":
        _emit_appt_event(events, meta, "blocked", loc, appt.location_id, f"{meta.unit_name} blocked: no passable route.")
    if eff_end_dt > miss_dt:
        _emit_missed_appt(events, meta, loc, appt, location_names)
        return AppointmentStepOutcome(
            action="continue",
            appointments=appts[1:],
            active_appointment_id=None,
            cur_clock=miss_dt,
            status="dwelling",
            waypoints=[loc],
        )
    return AppointmentStepOutcome(
        action="break",
        appointments=appts,
        active_appointment_id=appt.id,
        cur_clock=eff_end_dt,
        status="blocked",
        status_reason=err or "No passable route to destination.",
        waypoints=[loc],
    )


def step_appointment_tick(
    *,
    appointments: list[AppointmentEntry],
    active_appointment_id: str | None,
    has_routine_entries: bool,
    next_routine_location_id: str | None,
    next_routine_dep_dt: datetime | None,
    loc: str,
    cur_clock: datetime,
    eff_end_dt: datetime,
    waypoints: Sequence[str],
    leg_elapsed: float,
    in_transit: bool,
    status: MovementPlanStatus,
    plan: MovementPlan,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    meta: AppointmentUnitMeta,
    events: list[MovementEvent],
) -> AppointmentStepOutcome:
    """Evaluate earliest pending appointment at cur_clock; drive arrival, linger, miss, or lookahead."""
    appts = list(appointments)
    if not appts:
        return AppointmentStepOutcome(action="delegate_routine")
    appt = appts[0]
    if appt.location_id not in valid_location_ids:
        _emit_missed_appt(events, meta, loc, appt, location_names, missing_location=True)
        was_active = active_appointment_id == appt.id
        return AppointmentStepOutcome(
            action="continue",
            appointments=appts[1:],
            active_appointment_id=None if was_active else active_appointment_id,
            in_transit=False if was_active else in_transit,
            leg_elapsed=0.0 if was_active else leg_elapsed,
            waypoints=[loc] if was_active else list(waypoints),
            status="dwelling" if status == "blocked" else status,
        )

    sched_dt, miss_dt = appointment_scheduled_dt(appt), appointment_miss_dt(appt)
    if in_transit and active_appointment_id == appt.id and appt.arrived_at is None:
        if _should_expire_mid_transit(
            appt=appt,
            miss_dt=miss_dt,
            loc=loc,
            cur_clock=cur_clock,
            eff_end_dt=eff_end_dt,
            waypoints=waypoints,
            leg_elapsed=leg_elapsed,
            plan=plan,
            edges=edges,
        ):
            _emit_missed_appt(events, meta, loc, appt, location_names)
            return AppointmentStepOutcome(
                action="continue",
                appointments=appts[1:],
                active_appointment_id=None,
                cur_clock=miss_dt,
                in_transit=False,
                leg_elapsed=0.0,
                waypoints=[loc],
                status="dwelling",
            )

    if not in_transit and appt.arrived_at is None and cur_clock > miss_dt:
        _emit_missed_appt(events, meta, loc, appt, location_names)
        return AppointmentStepOutcome(
            action="continue",
            appointments=appts[1:],
            active_appointment_id=None,
            status="dwelling" if status == "blocked" else status,
        )

    if loc == appt.location_id and not in_transit:
        return _step_at_appointment_room(
            appts=appts, loc=loc, cur_clock=cur_clock, eff_end_dt=eff_end_dt, meta=meta, location_names=location_names, events=events
        )
    if in_transit and active_appointment_id == appt.id:
        return AppointmentStepOutcome(
            action="move_to_goal", goal_location_id=appt.location_id, appointments=appts, active_appointment_id=appt.id
        )

    dep_dt, ok, wps, err = evaluate_appointment_departure(
        current_location_id=loc,
        appt=appt,
        edges=edges,
        valid_location_ids=valid_location_ids,
        known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links,
        unit_speed_modifier=plan.unit_speed_modifier,
    )
    if not ok or dep_dt is None:
        if cur_clock >= sched_dt or not has_routine_entries or dep_dt is None:
            return _step_blocked_appointment(
                appts=appts, loc=loc, miss_dt=miss_dt, eff_end_dt=eff_end_dt, err=err, status=status, meta=meta, location_names=location_names, events=events
            )
        return AppointmentStepOutcome(action="delegate_routine", appointments=appts)

    if cur_clock >= dep_dt:
        return AppointmentStepOutcome(
            action="move_to_goal",
            goal_location_id=appt.location_id,
            appointments=appts,
            active_appointment_id=appt.id,
            waypoints=wps,
            stored_dep_at=format_world_timestamp(dep_dt),
            status="moving",
        )

    has_conflict = bool(
        not in_transit
        and next_routine_location_id
        and next_routine_dep_dt is not None
        and is_routine_stop_conflicting_with_appointment(
            cur_clock=cur_clock,
            current_location_id=loc,
            routine_location_id=next_routine_location_id,
            routine_dep_dt=next_routine_dep_dt,
            appt=appt,
            edges=edges,
            valid_location_ids=valid_location_ids,
            known_secret_links=plan.known_secret_links,
            bypass_blocked_links=plan.bypass_blocked_links,
            unit_speed_modifier=plan.unit_speed_modifier,
        )
    )
    if not has_routine_entries or has_conflict:
        hold_act: Literal["break", "continue"] = "break" if eff_end_dt <= dep_dt else "continue"
        return AppointmentStepOutcome(
            action=hold_act,
            appointments=appts,
            active_appointment_id=appt.id if not has_routine_entries else None,
            cur_clock=eff_end_dt if eff_end_dt <= dep_dt else dep_dt,
            status="dwelling",
            waypoints=[loc],
            stored_dep_at=format_world_timestamp(dep_dt) if not has_routine_entries else None,
        )

    return AppointmentStepOutcome(action="delegate_routine", appointments=appts, max_dwell_cap_dt=dep_dt)


def complete_arrived_appointment_if_done(
    appt: AppointmentEntry,
    cur_clock: datetime,
    meta: AppointmentUnitMeta,
    location_names: Mapping[str, str],
) -> MovementEvent | None:
    """Return an `appointment_completed` event if an arrived appointment is due/past completion."""
    if appt.arrived_at is None or cur_clock < appointment_completion_dt(appt):
        return None
    events: list[MovementEvent] = []
    _emit_appt_event(
        events,
        meta,
        "appointment_completed",
        appt.location_id,
        appt.location_id,
        f"{meta.unit_name} completed appointment {_format_appt_desc(appt, location_names)}.",
    )
    return events[0]


def reconcile_held_plan_appointments(
    plan: MovementPlan | None,
    *,
    current_location_id: str,
    world_timestamp: str | None,
    meta: AppointmentUnitMeta,
    location_names: Mapping[str, str],
    valid_location_ids: set[str],
) -> tuple[MovementPlan | None, list[MovementEvent]]:
    """Reconcile appointments for on-scene, route-active, or party-paused plans against loc & clock."""
    if plan is None or not plan.appointments:
        return plan, []
    now_dt = parse_world_timestamp(world_timestamp)
    if now_dt is None:
        return plan, []

    events: list[MovementEvent] = []
    remaining: list[AppointmentEntry] = []
    changed = False
    for appt in plan.appointments:
        if appt.location_id not in valid_location_ids:
            changed = True
            _emit_missed_appt(events, meta, current_location_id, appt, location_names, missing_location=True)
            continue
        miss_dt = appointment_miss_dt(appt)
        if current_location_id == appt.location_id and not plan.in_transit:
            if appt.arrived_at is None:
                if now_dt <= miss_dt:
                    appt = appt.model_copy(update={"arrived_at": format_world_timestamp(now_dt)})
                    changed = True
                else:
                    changed = True
                    _emit_missed_appt(events, meta, current_location_id, appt, location_names)
                    continue
            if now_dt >= appointment_completion_dt(appt):
                changed = True
                _emit_appt_event(
                    events,
                    meta,
                    "appointment_completed",
                    current_location_id,
                    current_location_id,
                    f"{meta.unit_name} completed appointment {_format_appt_desc(appt, location_names)}.",
                )
                continue
            remaining.append(appt)
            continue
        if appt.arrived_at is None and now_dt > miss_dt:
            changed = True
            _emit_missed_appt(events, meta, current_location_id, appt, location_names)
            continue
        remaining.append(appt)

    if not changed:
        return plan, events
    if not remaining and not plan.route_stops and not plan.routine_entries:
        return None, events
    valid_ids = {a.id for a in remaining}
    next_active = plan.active_appointment_id if plan.active_appointment_id in valid_ids else None
    return plan.model_copy(update={"appointments": remaining, "active_appointment_id": next_active}), events


reconcile_route_appointments_after_tick = reconcile_held_plan_appointments
