"""MovementPlan construction and relocation rerouting."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
import math

from app.engine.movement.appointments import evaluate_appointment_departure
from app.engine.movement.routines import (
    RoutineCueState,
    _evaluate_stop_departure,
    _find_earliest_occurrence_strictly_after,
    _resolve_anchor_occurrence,
    _sort_dedup_routine_entries,
    evaluate_routine_schedule_state,
)
from app.engine.movement.routing import (
    _collapse_consecutive_targets,
    _dedupe_link_overrides,
    compute_shortest_path,
)
from app.engine.world_clock import format_world_timestamp, parse_world_timestamp
from app.schemas.party import (
    AppointmentEntry,
    MovementLinkOverride,
    MovementPlan,
    MovementPlanMode,
    MovementPlanStatus,
    RouteStop,
    RoutineEntry,
    _collapse_consecutive_route_stops,
    _sort_and_validate_appointments,
    is_plan_paused_in_party,
)
from app.schemas.world import LocationEdge


def _live_ongoing_appointment_id(appointments: Sequence[AppointmentEntry]) -> str | None:
    return next(
        (
            a.id
            for a in appointments
            if a.status in ("ongoing_partial", "ongoing") and a.end_requested_at is None
        ),
        None,
    )


def _make_static_routed_plan(
    *,
    mode: MovementPlanMode,
    target_location_ids: list[str],
    route_stops: list[RouteStop] | None = None,
    routine_entries: Sequence[RoutineEntry] = (),
    appointments: Sequence[AppointmentEntry] = (),
    active_appointment_id: str | None = None,
    route_suspended_by_appointment_id: str | None = None,
    loop: bool,
    dwell_minutes: int,
    dwell_remaining_minutes: float = 0.0,
    unit_speed_modifier: float,
    known_secret_links: list[MovementLinkOverride],
    bypass_blocked_links: list[MovementLinkOverride],
    status: MovementPlanStatus,
    status_reason: str | None,
    target_index: int,
    waypoints: list[str],
    depart_next_turn: bool = False,
) -> MovementPlan:
    return MovementPlan(
        mode=mode,
        target_location_ids=target_location_ids,
        route_stops=list(route_stops or []),
        routine_entries=list(routine_entries),
        appointments=list(appointments),
        active_appointment_id=active_appointment_id,
        route_suspended_by_appointment_id=route_suspended_by_appointment_id,
        loop=loop,
        dwell_minutes=dwell_minutes,
        unit_speed_modifier=unit_speed_modifier,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        status=status,
        status_reason=status_reason,
        target_index=target_index,
        waypoints=waypoints,
        leg_elapsed_minutes=0.0,
        dwell_remaining_minutes=float(dwell_remaining_minutes),
        in_transit=False,
        depart_next_turn=depart_next_turn,
    )


def _advance_target_beyond_current_room(
    *,
    current_location_id: str,
    target_location_ids: list[str],
    eff_idx: int,
    loop: bool,
) -> tuple[int, str, bool]:
    goal = target_location_ids[eff_idx]
    for _ in range(len(target_location_ids)):
        if not loop and eff_idx >= len(target_location_ids) - 1:
            return eff_idx, goal, False
        eff_idx = (
            (eff_idx + 1) % len(target_location_ids)
            if loop
            else min(eff_idx + 1, len(target_location_ids) - 1)
        )
        goal = target_location_ids[eff_idx]
        if goal != current_location_id:
            return eff_idx, goal, True
    return eff_idx, goal, False


def _routed_plan_at_current_room(
    *,
    current_location_id: str,
    target_location_ids: list[str],
    eff_route_stops: list[RouteStop],
    routine_entries: Sequence[RoutineEntry],
    appointments: Sequence[AppointmentEntry] = (),
    active_appointment_id: str | None = None,
    route_suspended_by_appointment_id: str | None = None,
    eff_idx: int,
    dwell_minutes: int,
    unit_speed_modifier: float,
    known_secret_links: list[MovementLinkOverride],
    bypass_blocked_links: list[MovementLinkOverride],
    player_location_id: str | None,
    mode: MovementPlanMode,
) -> MovementPlan:
    linger_here = (
        eff_route_stops[eff_idx].linger_minutes
        if len(eff_route_stops) == 1 and eff_idx < len(eff_route_stops)
        else 0
    )
    on_scene = bool(player_location_id and current_location_id == player_location_id)
    return _make_static_routed_plan(
        mode=mode,
        target_location_ids=target_location_ids,
        route_stops=eff_route_stops,
        routine_entries=routine_entries,
        appointments=appointments,
        active_appointment_id=active_appointment_id,
        route_suspended_by_appointment_id=route_suspended_by_appointment_id,
        loop=False,
        dwell_minutes=dwell_minutes,
        dwell_remaining_minutes=float(linger_here) if linger_here > 0 else 0.0,
        unit_speed_modifier=unit_speed_modifier,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        status=("paused_on_scene" if on_scene else "dwelling") if linger_here > 0 else "arrived",
        status_reason=None,
        target_index=eff_idx,
        waypoints=[current_location_id],
    )


def _build_routed_plan_fields(
    *,
    current_location_id: str,
    target_location_ids: list[str],
    route_stops: list[RouteStop] | None = None,
    routine_entries: Sequence[RoutineEntry] = (),
    appointments: Sequence[AppointmentEntry] = (),
    active_appointment_id: str | None = None,
    route_suspended_by_appointment_id: str | None = None,
    target_index: int,
    loop: bool,
    dwell_minutes: int,
    unit_speed_modifier: float,
    known_secret_links: list[MovementLinkOverride],
    bypass_blocked_links: list[MovementLinkOverride],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str] | None,
    player_location_id: str | None,
    mode: MovementPlanMode,
    dwell_at_current_stop: bool = False,
    depart_next_turn: bool = False,
) -> MovementPlan:
    eff_route_stops = (
        list(route_stops)
        if route_stops is not None
        else [RouteStop(location_id=tid, linger_minutes=dwell_minutes) for tid in target_location_ids]
    )
    eff_idx = target_index % len(target_location_ids)
    goal = target_location_ids[eff_idx]
    ongoing_id = _live_ongoing_appointment_id(appointments)
    eff_active_appt = ongoing_id if ongoing_id is not None else active_appointment_id
    eff_suspended_id = (
        route_suspended_by_appointment_id
        if ongoing_id is not None and route_suspended_by_appointment_id == ongoing_id
        else None
    )
    base: dict[str, object] = {
        "mode": mode,
        "target_location_ids": target_location_ids,
        "route_stops": eff_route_stops,
        "routine_entries": routine_entries,
        "appointments": appointments,
        "active_appointment_id": eff_active_appt,
        "route_suspended_by_appointment_id": eff_suspended_id,
        "loop": loop,
        "dwell_minutes": dwell_minutes,
        "unit_speed_modifier": unit_speed_modifier,
        "known_secret_links": known_secret_links,
        "bypass_blocked_links": bypass_blocked_links,
    }
    if valid_location_ids is not None and goal not in valid_location_ids:
        return _make_static_routed_plan(
            **base,  # type: ignore[arg-type]
            status="blocked",
            status_reason=f"Target location '{goal}' no longer exists.",
            target_index=eff_idx,
            waypoints=[current_location_id],
        )

    on_scene = bool(player_location_id and current_location_id == player_location_id)
    if (
        dwell_at_current_stop
        and current_location_id == goal
        and eff_idx < len(eff_route_stops)
        and eff_route_stops[eff_idx].linger_minutes > 0
    ):
        return _make_static_routed_plan(
            **base,  # type: ignore[arg-type]
            dwell_remaining_minutes=float(eff_route_stops[eff_idx].linger_minutes),
            status="paused_on_scene" if on_scene else "dwelling",
            status_reason=None,
            target_index=eff_idx,
            waypoints=[current_location_id],
        )

    if current_location_id == goal and not loop and eff_idx >= len(target_location_ids) - 1:
        return _routed_plan_at_current_room(
            current_location_id=current_location_id,
            target_location_ids=target_location_ids,
            eff_route_stops=eff_route_stops,
            routine_entries=routine_entries,
            appointments=appointments,
            active_appointment_id=eff_active_appt,
            route_suspended_by_appointment_id=eff_suspended_id,
            eff_idx=eff_idx,
            dwell_minutes=dwell_minutes,
            unit_speed_modifier=unit_speed_modifier,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
            player_location_id=player_location_id,
            mode=mode,
        )

    if current_location_id == goal and len(target_location_ids) >= 2:
        eff_idx, goal, advanced = _advance_target_beyond_current_room(
            current_location_id=current_location_id,
            target_location_ids=target_location_ids,
            eff_idx=eff_idx,
            loop=loop,
        )
        if not advanced:
            return _make_static_routed_plan(
                **{**base, "loop": False},  # type: ignore[arg-type]
                status="arrived",
                status_reason=None,
                target_index=eff_idx,
                waypoints=[current_location_id],
            )
        if valid_location_ids is not None and goal not in valid_location_ids:
            return _make_static_routed_plan(
                **base,  # type: ignore[arg-type]
                status="blocked",
                status_reason=f"Target location '{goal}' no longer exists.",
                target_index=eff_idx,
                waypoints=[current_location_id],
            )

    path_res = compute_shortest_path(
        current_location_id,
        goal,
        edges,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        unit_speed_modifier=unit_speed_modifier,
    )
    if path_res is None:
        return _make_static_routed_plan(
            **base,  # type: ignore[arg-type]
            status="blocked",
            status_reason="No passable route to destination.",
            target_index=eff_idx,
            waypoints=[current_location_id],
        )

    waypoints, _ = path_res
    eff_depart_next_turn = bool(
        depart_next_turn
        and on_scene
        and len(waypoints) >= 2
        and waypoints[0] == current_location_id
    )
    return _make_static_routed_plan(
        **base,  # type: ignore[arg-type]
        status="paused_on_scene" if on_scene else "moving",
        status_reason=None,
        target_index=eff_idx,
        waypoints=waypoints,
        depart_next_turn=eff_depart_next_turn,
    )


def _make_ongoing_routine_plan(
    *,
    current_location_id: str,
    entries: list[RoutineEntry],
    appts: list[AppointmentEntry],
    ongoing_id: str,
    unit_speed_modifier: float,
    known_secret_links: list[MovementLinkOverride],
    bypass_blocked_links: list[MovementLinkOverride],
    player_location_id: str | None,
    eff_idx: int,
    seed_arr_str: str,
) -> MovementPlan:
    on_scene = bool(player_location_id and current_location_id == player_location_id)
    return MovementPlan(
        mode="routine",
        routine_entries=entries,
        appointments=appts,
        active_appointment_id=ongoing_id,
        unit_speed_modifier=unit_speed_modifier,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        status="paused_on_scene" if on_scene else "dwelling",
        status_reason=None,
        target_index=eff_idx,
        waypoints=[current_location_id],
        leg_elapsed_minutes=0.0,
        dwell_remaining_minutes=0.0,
        in_transit=False,
        scheduled_arrival_at=seed_arr_str,
        scheduled_departure_at=None,
        delayed_target_location_id=None,
        delayed_target_time=None,
        delayed_label=None,
        intended_departure_time=None,
        late_by_minutes=0,
    )


def _resolve_clock_plan_departure(
    *,
    cue: RoutineCueState,
    current_location_id: str,
    entries: list[RoutineEntry],
    appts: list[AppointmentEntry],
    arr_dt: datetime,
    now_dt: datetime,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str] | None,
    known_secret_links: list[MovementLinkOverride],
    bypass_blocked_links: list[MovementLinkOverride],
    unit_speed_modifier: float,
) -> tuple[datetime | None, list[str], str | None]:
    if cue.is_appointment or not entries:
        target_appt = next((a for a in appts if a.id == cue.appointment_id), appts[0]) if appts else None
        if target_appt is None:
            return None, [current_location_id], None
        dep_dt, _, waypoints, _ = evaluate_appointment_departure(
            current_location_id=current_location_id,
            appt=target_appt,
            edges=edges,
            valid_location_ids=valid_location_ids,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
            unit_speed_modifier=unit_speed_modifier,
        )
        active_id = (
            target_appt.id
            if (cue.is_at_target_room or (dep_dt is not None and now_dt >= dep_dt))
            else None
        )
        return dep_dt, waypoints, active_id

    eff_entry = entries[cue.target_index]
    eff_arr_dt = parse_world_timestamp(cue.scheduled_arrival_at) or arr_dt
    dep_dt, _, waypoints, _ = _evaluate_stop_departure(
        current_location_id=current_location_id,
        entry=eff_entry,
        arrival_dt=eff_arr_dt,
        edges=edges,
        valid_location_ids=valid_location_ids,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        unit_speed_modifier=unit_speed_modifier,
    )
    return dep_dt, waypoints, None


def _build_routine_plan_fields(
    *,
    current_location_id: str,
    routine_entries: Sequence[RoutineEntry],
    appointments: Sequence[AppointmentEntry] = (),
    target_index: int,
    unit_speed_modifier: float,
    known_secret_links: list[MovementLinkOverride],
    bypass_blocked_links: list[MovementLinkOverride],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str] | None,
    player_location_id: str | None,
    world_timestamp: str | None,
    existing_scheduled_arrival_at: str | None = None,
    use_strict_forward_anchor: bool = True,
) -> MovementPlan:
    entries = _sort_dedup_routine_entries(routine_entries) if routine_entries else []
    appts = _sort_and_validate_appointments(appointments) if appointments else []
    if not entries and not appts:
        _sort_dedup_routine_entries([])
    now_dt = parse_world_timestamp(world_timestamp)
    if now_dt is None:
        raise ValueError("Clock-driven routines require a canonical YYYY-MM-DD HH:MM world clock.")

    if entries:
        if use_strict_forward_anchor or not existing_scheduled_arrival_at:
            eff_idx, arr_dt = _find_earliest_occurrence_strictly_after(entries, now_dt)
            seed_arr_str = format_world_timestamp(arr_dt)
        else:
            eff_idx, arr_dt = _resolve_anchor_occurrence(
                entries, target_index, now_dt, existing_scheduled_arrival_at
            )
            seed_arr_str = format_world_timestamp(arr_dt)
    else:
        eff_idx, arr_dt = 0, now_dt
        seed_arr_str = appts[0].scheduled_arrival_at

    seed_plan = MovementPlan(
        mode="routine",
        routine_entries=entries,
        appointments=appts,
        active_appointment_id=_live_ongoing_appointment_id(appts),
        unit_speed_modifier=unit_speed_modifier,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        status="dwelling",
        target_index=eff_idx,
        waypoints=[current_location_id],
        scheduled_arrival_at=seed_arr_str,
    )
    ongoing_id = _live_ongoing_appointment_id(appts)
    if ongoing_id is not None:
        return _make_ongoing_routine_plan(
            current_location_id=current_location_id,
            entries=entries,
            appts=appts,
            ongoing_id=ongoing_id,
            unit_speed_modifier=unit_speed_modifier,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
            player_location_id=player_location_id,
            eff_idx=eff_idx,
            seed_arr_str=seed_arr_str,
        )
    cue = evaluate_routine_schedule_state(
        seed_plan,
        current_location_id=current_location_id,
        world_timestamp=world_timestamp,
        edges=edges,
        valid_location_ids=valid_location_ids,
    )
    if cue.blocked_reason:
        return MovementPlan(
            mode="routine",
            routine_entries=entries,
            appointments=appts,
            active_appointment_id=cue.appointment_id if cue.is_appointment else None,
            unit_speed_modifier=unit_speed_modifier,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
            status="blocked",
            status_reason=cue.blocked_reason,
            target_index=cue.target_index,
            waypoints=[current_location_id],
            leg_elapsed_minutes=0.0,
            dwell_remaining_minutes=0.0,
            in_transit=False,
            scheduled_arrival_at=cue.scheduled_arrival_at,
            scheduled_departure_at=None,
            delayed_target_location_id=None,
            delayed_target_time=None,
            delayed_label=None,
            intended_departure_time=None,
            late_by_minutes=0,
        )

    dep_dt, waypoints, eff_active_appt_id = _resolve_clock_plan_departure(
        cue=cue,
        current_location_id=current_location_id,
        entries=entries,
        appts=appts,
        arr_dt=arr_dt,
        now_dt=now_dt,
        edges=edges,
        valid_location_ids=valid_location_ids,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        unit_speed_modifier=unit_speed_modifier,
    )
    on_scene = bool(player_location_id and current_location_id == player_location_id)
    if on_scene:
        status: MovementPlanStatus = "paused_on_scene"
    elif (
        not cue.is_at_target_room
        and dep_dt is not None
        and now_dt >= dep_dt
    ):
        status = "moving"
    else:
        status = "dwelling"

    delayed_loc = cue.target_location_id if (on_scene and cue.cue_kind == "overdue") else None
    delayed_time = cue.target_time if (on_scene and cue.cue_kind == "overdue") else None
    delayed_label = cue.label if (on_scene and cue.cue_kind == "overdue") else None
    intended_dep = cue.intended_departure_time if (on_scene and cue.cue_kind == "overdue") else None
    late_mins = cue.late_by_minutes if (on_scene and cue.cue_kind == "overdue") else 0

    return MovementPlan(
        mode="routine",
        routine_entries=entries,
        appointments=appts,
        active_appointment_id=eff_active_appt_id,
        unit_speed_modifier=unit_speed_modifier,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        status=status,
        status_reason=None,
        target_index=cue.target_index,
        waypoints=waypoints or [current_location_id],
        leg_elapsed_minutes=0.0,
        dwell_remaining_minutes=0.0,
        in_transit=False,
        scheduled_arrival_at=cue.scheduled_arrival_at,
        scheduled_departure_at=cue.scheduled_departure_at,
        delayed_target_location_id=delayed_loc,
        delayed_target_time=delayed_time,
        delayed_label=delayed_label,
        intended_departure_time=intended_dep,
        late_by_minutes=late_mins,
    )


def build_movement_plan(
    *,
    current_location_id: str,
    target_location_ids: Sequence[str] = (),
    route_stops: Sequence[RouteStop] = (),
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str] | None = None,
    loop: bool = False,
    dwell_minutes: int = 0,
    unit_speed_modifier: float = 1.0,
    known_secret_links: Sequence[MovementLinkOverride] = (),
    bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    player_location_id: str | None = None,
    mode: MovementPlanMode = "manual",
    routine_entries: Sequence[RoutineEntry] = (),
    appointments: Sequence[AppointmentEntry] = (),
    active_appointment_id: str | None = None,
    route_suspended_by_appointment_id: str | None = None,
    world_timestamp: str | None = None,
    depart_next_turn: bool = False,
) -> MovementPlan:
    """Construct an initialized MovementPlan (Route override, Appointments, Routine baseline, or layered)."""
    speed_raw = float(unit_speed_modifier)
    if not math.isfinite(speed_raw):
        raise ValueError("unit_speed_modifier must be finite.")
    eff_speed = max(0.25, min(10.0, speed_raw))
    eff_dwell = max(0, min(10080, int(dwell_minutes)))
    k_links = _dedupe_link_overrides(known_secret_links)
    b_links = _dedupe_link_overrides(bypass_blocked_links)

    validated_routine = _sort_dedup_routine_entries(routine_entries) if routine_entries else []
    validated_appointments = (
        _sort_and_validate_appointments(
            [a if isinstance(a, AppointmentEntry) else AppointmentEntry.model_validate(a) for a in appointments]
        )
        if appointments
        else []
    )

    explicit_stops = bool(route_stops)
    if route_stops:
        parsed_stops = [
            s if isinstance(s, RouteStop) else RouteStop.model_validate(s)
            for s in route_stops
        ]
        eff_route_stops = _collapse_consecutive_route_stops(parsed_stops)
    elif target_location_ids and (mode != "routine" or (not validated_routine and not validated_appointments)):
        collapsed_targets = _collapse_consecutive_targets(target_location_ids)
        eff_route_stops = [
            RouteStop(location_id=tid, linger_minutes=eff_dwell)
            for tid in collapsed_targets
        ]
    else:
        eff_route_stops = []

    if not eff_route_stops:
        return _build_routine_plan_fields(
            current_location_id=current_location_id,
            routine_entries=validated_routine,
            appointments=validated_appointments,
            target_index=0,
            unit_speed_modifier=eff_speed,
            known_secret_links=k_links,
            bypass_blocked_links=b_links,
            edges=edges,
            valid_location_ids=valid_location_ids,
            player_location_id=player_location_id,
            world_timestamp=world_timestamp,
            use_strict_forward_anchor=True,
        )

    targets = [stop.location_id for stop in eff_route_stops]
    unique_count = len(dict.fromkeys(targets))
    eff_loop = bool(loop and unique_count >= 2)
    start_dwell_at_stop0 = bool(
        explicit_stops
        and eff_route_stops[0].location_id == current_location_id
        and eff_route_stops[0].linger_minutes > 0
    )

    start_idx = 0
    if not start_dwell_at_stop0 and len(targets) >= 2 and targets[0] == current_location_id:
        for i, tid in enumerate(targets):
            if tid != current_location_id:
                start_idx = i
                break

    return _build_routed_plan_fields(
        current_location_id=current_location_id,
        target_location_ids=targets,
        route_stops=eff_route_stops,
        routine_entries=validated_routine,
        appointments=validated_appointments,
        active_appointment_id=active_appointment_id,
        route_suspended_by_appointment_id=route_suspended_by_appointment_id,
        target_index=start_idx,
        loop=eff_loop,
        dwell_minutes=eff_dwell,
        unit_speed_modifier=eff_speed,
        known_secret_links=k_links,
        bypass_blocked_links=b_links,
        edges=edges,
        valid_location_ids=valid_location_ids,
        player_location_id=player_location_id,
        mode="manual",
        dwell_at_current_stop=start_dwell_at_stop0,
        depart_next_turn=depart_next_turn,
    )


def reroute_movement_plan_after_relocation(
    plan: MovementPlan | None,
    new_location_id: str,
    edges: Sequence[LocationEdge],
    *,
    valid_location_ids: set[str],
    player_location_id: str | None = None,
    force_resume: bool = False,
    world_timestamp: str | None = None,
) -> MovementPlan | None:
    """Reset transit state and deterministically reroute an existing plan after relocation or resume."""
    if plan is None:
        return None
    if is_plan_paused_in_party(plan) and not force_resume:
        return plan.model_copy(
            update={
                "waypoints": [new_location_id],
                "leg_elapsed_minutes": 0.0,
                "dwell_remaining_minutes": 0.0,
                "in_transit": False,
                "depart_next_turn": False,
                "delayed_target_location_id": None,
                "delayed_target_time": None,
                "delayed_label": None,
                "intended_departure_time": None,
                "late_by_minutes": 0,
            }
        )
    if not plan.route_stops and (plan.mode == "routine" or plan.routine_entries or plan.appointments):
        if not plan.routine_entries and not plan.appointments:
            return None
        if parse_world_timestamp(world_timestamp) is None:
            return plan.model_copy(
                update={
                    "status": "blocked",
                    "status_reason": "World clock does not support timed routines.",
                    "waypoints": [new_location_id],
                    "leg_elapsed_minutes": 0.0,
                    "dwell_remaining_minutes": 0.0,
                    "in_transit": False,
                    "delayed_target_location_id": None,
                    "delayed_target_time": None,
                    "delayed_label": None,
                    "intended_departure_time": None,
                    "late_by_minutes": 0,
                }
            )
        return _build_routine_plan_fields(
            current_location_id=new_location_id,
            routine_entries=list(plan.routine_entries),
            appointments=list(plan.appointments),
            target_index=plan.target_index,
            unit_speed_modifier=plan.unit_speed_modifier,
            known_secret_links=list(plan.known_secret_links),
            bypass_blocked_links=list(plan.bypass_blocked_links),
            edges=edges,
            valid_location_ids=valid_location_ids,
            player_location_id=player_location_id,
            world_timestamp=world_timestamp,
            existing_scheduled_arrival_at=plan.scheduled_arrival_at,
            use_strict_forward_anchor=bool(force_resume and not plan.scheduled_arrival_at),
        )
    if plan.route_stops and (
        live_ongoing_id := _live_ongoing_appointment_id(plan.appointments)
    ) is not None and plan.route_suspended_by_appointment_id == live_ongoing_id:
        on_scene = bool(player_location_id and new_location_id == player_location_id)
        return plan.model_copy(
            update={
                "status": "paused_on_scene" if on_scene else "dwelling",
                "status_reason": None,
                "waypoints": [new_location_id],
                "leg_elapsed_minutes": 0.0,
                "dwell_remaining_minutes": 0.0,
                "in_transit": False,
                "depart_next_turn": False,
                "active_appointment_id": live_ongoing_id,
                "route_suspended_by_appointment_id": live_ongoing_id,
            }
        )
    if plan.status == "arrived" and not plan.loop and not force_resume:
        return plan.model_copy(
            update={
                "waypoints": [new_location_id],
                "leg_elapsed_minutes": 0.0,
                "dwell_remaining_minutes": 0.0,
                "in_transit": False,
                "depart_next_turn": False,
            }
        )

    targets = list(plan.target_location_ids)
    if not targets:
        return None
    eff_loop = bool(plan.loop and len(dict.fromkeys(targets)) >= 2)
    idx = plan.target_index if 0 <= plan.target_index < len(targets) else 0
    should_dwell_here = bool(
        force_resume
        and idx < len(plan.route_stops)
        and plan.route_stops[idx].location_id == new_location_id
        and plan.route_stops[idx].linger_minutes > 0
    )
    return _build_routed_plan_fields(
        current_location_id=new_location_id,
        target_location_ids=targets,
        route_stops=list(plan.route_stops),
        routine_entries=list(plan.routine_entries),
        appointments=list(plan.appointments),
        target_index=idx,
        loop=eff_loop,
        dwell_minutes=plan.dwell_minutes,
        unit_speed_modifier=plan.unit_speed_modifier,
        known_secret_links=list(plan.known_secret_links),
        bypass_blocked_links=list(plan.bypass_blocked_links),
        edges=edges,
        valid_location_ids=valid_location_ids,
        player_location_id=player_location_id,
        mode="manual",
        dwell_at_current_stop=should_dwell_here,
    )
