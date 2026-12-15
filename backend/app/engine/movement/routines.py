"""Mode 2 daily clock routine schedule evaluation and occurrence rolling."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import math
from typing import Literal

from app.engine.movement.appointments import (
    AppointmentCueData,
    evaluate_appointment_schedule_state,
)
from app.engine.movement.routing import (
    UPCOMING_ROUTINE_WINDOW_MINUTES,
    _select_best_traversable_edge,
    compute_leg_duration_minutes,
)
from app.engine.movement.threshold import compute_path_or_threshold_approach
from app.engine.world_clock import format_world_timestamp, parse_world_timestamp
from app.schemas.party import (
    MovementLinkOverride,
    MovementPlan,
    RoutineEntry,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    _sort_and_validate_routine_entries,
    format_routine_hhmm,
    parse_routine_hhmm,
)
from app.schemas.world import LocationEdge


@dataclass
class RoutineCueState:
    """Evaluated live Mode 2 clock-routine deadline and delay/upcoming cue telemetry."""

    cue_kind: Literal["none", "upcoming", "overdue"]
    target_index: int
    scheduled_arrival_at: str | None
    scheduled_departure_at: str | None
    intended_departure_time: str | None
    target_location_id: str | None
    target_time: str | None
    label: str | None
    late_by_minutes: int
    approaching_minutes: int | None
    is_at_target_room: bool
    is_secret_target: bool
    blocked_reason: str | None = None
    is_appointment: bool = False
    appointment_id: str | None = None


def _sort_dedup_routine_entries(entries: Sequence[RoutineEntry]) -> list[RoutineEntry]:
    validated = [
        raw if isinstance(raw, RoutineEntry) else RoutineEntry.model_validate(raw)
        for raw in entries
    ]
    return _sort_and_validate_routine_entries(validated)


def _entry_time(entry: RoutineEntry) -> time:
    hour, minute = parse_routine_hhmm(entry.target_time)
    return time(hour=hour, minute=minute)


def _entry_matches_date(entry: RoutineEntry, target_date: date) -> bool:
    if entry.days_of_week is None:
        return True
    return target_date.weekday() in entry.days_of_week


def _find_earliest_occurrence_strictly_after(
    entries: Sequence[RoutineEntry],
    now_dt: datetime,
) -> tuple[int, datetime]:
    today = now_dt.date()
    for day_offset in range(8):
        cand_date = today + timedelta(days=day_offset)
        for idx, entry in enumerate(entries):
            if not _entry_matches_date(entry, cand_date):
                continue
            cand = datetime.combine(cand_date, _entry_time(entry))
            if cand > now_dt:
                return idx, cand
    tomorrow = today + timedelta(days=1)
    return 0, datetime.combine(tomorrow, _entry_time(entries[0]))


def _find_latest_occurrence_at_or_before(
    entries: Sequence[RoutineEntry],
    now_dt: datetime,
) -> tuple[int, datetime] | None:
    """Return the most recent matching routine occurrence at or before now_dt (scanning back 7 days)."""
    today = now_dt.date()
    for day_offset in range(8):
        cand_date = today - timedelta(days=day_offset)
        for idx in range(len(entries) - 1, -1, -1):
            entry = entries[idx]
            if not _entry_matches_date(entry, cand_date):
                continue
            cand = datetime.combine(cand_date, _entry_time(entry))
            if cand <= now_dt:
                return idx, cand
    return None


def _next_occurrence_after(
    entries: Sequence[RoutineEntry],
    current_idx: int,
    current_arrival_dt: datetime,
) -> tuple[int, datetime]:
    cur_date = current_arrival_dt.date()
    for idx in range(current_idx + 1, len(entries)):
        entry = entries[idx]
        if not _entry_matches_date(entry, cur_date):
            continue
        cand = datetime.combine(cur_date, _entry_time(entry))
        if cand > current_arrival_dt:
            return idx, cand
    for day_offset in range(1, 8):
        cand_date = cur_date + timedelta(days=day_offset)
        for idx, entry in enumerate(entries):
            if _entry_matches_date(entry, cand_date):
                return idx, datetime.combine(cand_date, _entry_time(entry))
    tomorrow = cur_date + timedelta(days=1)
    return 0, datetime.combine(tomorrow, _entry_time(entries[0]))


def _resolve_anchor_occurrence(
    entries: Sequence[RoutineEntry],
    target_index: int,
    now_dt: datetime,
    raw_scheduled_arrival_at: str | None,
) -> tuple[int, datetime]:
    eff_idx = target_index if 0 <= target_index < len(entries) else 0
    parsed = parse_world_timestamp(raw_scheduled_arrival_at)
    if parsed is not None:
        exp_t = _entry_time(entries[eff_idx])
        if (
            parsed.hour == exp_t.hour
            and parsed.minute == exp_t.minute
            and _entry_matches_date(entries[eff_idx], parsed.date())
        ):
            if all(e.days_of_week is None for e in entries):
                # Daily-only schedule: fast-shift within 24h of now_dt.
                if now_dt > parsed + timedelta(days=1):
                    days_behind = int((now_dt - parsed).total_seconds() // 86400)
                    if days_behind > 0:
                        parsed = parsed + timedelta(days=days_behind)
            else:
                # Weekday-scoped schedule: fast-shift strictly in 7-day multiples to preserve weekday parity.
                if now_dt > parsed + timedelta(days=7):
                    weeks_behind = int((now_dt - parsed).total_seconds() // (7 * 86400))
                    if weeks_behind > 0:
                        parsed = parsed + timedelta(days=weeks_behind * 7)
            return eff_idx, parsed
    return _find_earliest_occurrence_strictly_after(entries, now_dt)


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


def _evaluate_stop_departure(
    *,
    current_location_id: str,
    entry: RoutineEntry,
    arrival_dt: datetime,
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
    goal = entry.location_id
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
    path_res = compute_path_or_threshold_approach(
        current_location_id,
        goal,
        edges,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        unit_speed_modifier=unit_speed_modifier,
    )
    if path_res is None:
        return None, False, [current_location_id], "No passable route to destination."
    path, travel_mins, _ = path_res
    dep_dt = arrival_dt - timedelta(seconds=round(travel_mins * 60.0))
    return dep_dt, True, path, None


def _roll_to_active_routine_occurrence(
    *,
    entries: Sequence[RoutineEntry],
    initial_index: int,
    initial_arrival_dt: datetime,
    now_dt: datetime,
    current_location_id: str,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str] | None,
    known_secret_links: Sequence[MovementLinkOverride],
    bypass_blocked_links: Sequence[MovementLinkOverride],
    unit_speed_modifier: float,
) -> tuple[int, datetime]:
    """Advance past fulfilled stops (when at stop) or superseded stops (when next departure passed)."""
    idx = initial_index
    arr_dt = initial_arrival_dt
    for _ in range(len(entries) * 8 + 8):
        cur_entry = entries[idx]
        if current_location_id == cur_entry.location_id:
            if now_dt >= arr_dt:
                idx, arr_dt = _next_occurrence_after(entries, idx, arr_dt)
                continue
            break
        cur_dep_dt, cur_ok, _, _ = _evaluate_stop_departure(
            current_location_id=current_location_id,
            entry=cur_entry,
            arrival_dt=arr_dt,
            edges=edges,
            valid_location_ids=valid_location_ids,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
            unit_speed_modifier=unit_speed_modifier,
        )
        if cur_ok and cur_dep_dt is not None and now_dt < cur_dep_dt:
            break
        nxt_idx, nxt_arr_dt = _next_occurrence_after(entries, idx, arr_dt)
        nxt_dep_dt, nxt_ok, _, _ = _evaluate_stop_departure(
            current_location_id=current_location_id,
            entry=entries[nxt_idx],
            arrival_dt=nxt_arr_dt,
            edges=edges,
            valid_location_ids=valid_location_ids,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
            unit_speed_modifier=unit_speed_modifier,
        )
        if nxt_ok and nxt_dep_dt is not None and now_dt >= nxt_dep_dt:
            idx, arr_dt = nxt_idx, nxt_arr_dt
            continue
        break
    return idx, arr_dt


def _is_secret_routine_location(
    location_id: str,
    non_secret_reachable_ids: set[str] | None,
) -> bool:
    return bool(
        location_id == SECRET_ROUTINE_LOCATION_SENTINEL
        or (non_secret_reachable_ids is not None and location_id not in non_secret_reachable_ids)
    )


def _find_upcoming_next_room_cue(
    plan: MovementPlan,
    *,
    entries: Sequence[RoutineEntry],
    idx: int,
    arr_dt: datetime,
    sched_arr_str: str,
    sched_dep_str: str,
    now_dt: datetime,
    current_location_id: str,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str] | None,
    non_secret_reachable_ids: set[str] | None,
) -> RoutineCueState | None:
    if len(entries) < 2:
        return None
    scan_idx, scan_arr_dt = idx, arr_dt
    for _ in range(len(entries)):
        scan_idx, scan_arr_dt = _next_occurrence_after(entries, scan_idx, scan_arr_dt)
        scan_entry = entries[scan_idx]
        if scan_entry.location_id == current_location_id:
            continue
        nxt_dep_dt, nxt_ok, _, _ = _evaluate_stop_departure(
            current_location_id=current_location_id,
            entry=scan_entry,
            arrival_dt=scan_arr_dt,
            edges=edges,
            valid_location_ids=valid_location_ids,
            known_secret_links=plan.known_secret_links,
            bypass_blocked_links=plan.bypass_blocked_links,
            unit_speed_modifier=plan.unit_speed_modifier,
        )
        if nxt_ok and nxt_dep_dt is not None:
            nxt_delta_secs = (nxt_dep_dt - now_dt).total_seconds()
            if 0 <= nxt_delta_secs <= UPCOMING_ROUTINE_WINDOW_MINUTES * 60:
                nxt_is_secret = _is_secret_routine_location(
                    scan_entry.location_id, non_secret_reachable_ids
                )
                nxt_approaching = (
                    0
                    if nxt_delta_secs <= 0
                    else max(1, int(math.ceil(nxt_delta_secs / 60.0)))
                )
                return RoutineCueState(
                    cue_kind="upcoming",
                    target_index=idx,
                    scheduled_arrival_at=sched_arr_str,
                    scheduled_departure_at=sched_dep_str,
                    intended_departure_time=format_routine_hhmm(nxt_dep_dt.hour, nxt_dep_dt.minute),
                    target_location_id=None if nxt_is_secret else scan_entry.location_id,
                    target_time=scan_entry.target_time,
                    label=None if nxt_is_secret else scan_entry.label,
                    late_by_minutes=0,
                    approaching_minutes=nxt_approaching,
                    is_at_target_room=False,
                    is_secret_target=nxt_is_secret,
                )
        break
    return None


def _build_routine_cue_from_departure(
    *,
    idx: int,
    entry: RoutineEntry,
    sched_arr_str: str,
    sched_dep_str: str,
    dep_dt: datetime,
    now_dt: datetime,
    is_secret: bool,
) -> RoutineCueState:
    dep_hhmm = format_routine_hhmm(dep_dt.hour, dep_dt.minute)
    safe_loc_id = None if is_secret else entry.location_id
    safe_label = None if is_secret else entry.label
    if now_dt > dep_dt:
        late_secs = (now_dt - dep_dt).total_seconds()
        return RoutineCueState(
            cue_kind="overdue",
            target_index=idx,
            scheduled_arrival_at=sched_arr_str,
            scheduled_departure_at=sched_dep_str,
            intended_departure_time=dep_hhmm,
            target_location_id=safe_loc_id,
            target_time=entry.target_time,
            label=safe_label,
            late_by_minutes=max(1, int(late_secs // 60)),
            approaching_minutes=None,
            is_at_target_room=False,
            is_secret_target=is_secret,
        )

    delta_secs = (dep_dt - now_dt).total_seconds()
    if 0 <= delta_secs <= UPCOMING_ROUTINE_WINDOW_MINUTES * 60:
        approaching_mins = 0 if delta_secs <= 0 else max(1, int(math.ceil(delta_secs / 60.0)))
        return RoutineCueState(
            cue_kind="upcoming",
            target_index=idx,
            scheduled_arrival_at=sched_arr_str,
            scheduled_departure_at=sched_dep_str,
            intended_departure_time=dep_hhmm,
            target_location_id=safe_loc_id,
            target_time=entry.target_time,
            label=safe_label,
            late_by_minutes=0,
            approaching_minutes=approaching_mins,
            is_at_target_room=False,
            is_secret_target=is_secret,
        )

    return RoutineCueState(
        cue_kind="none",
        target_index=idx,
        scheduled_arrival_at=sched_arr_str,
        scheduled_departure_at=sched_dep_str,
        intended_departure_time=dep_hhmm,
        target_location_id=safe_loc_id,
        target_time=entry.target_time,
        label=safe_label,
        late_by_minutes=0,
        approaching_minutes=None,
        is_at_target_room=False,
        is_secret_target=is_secret,
    )


def _cue_from_appointment_data(appt_cue: AppointmentCueData) -> RoutineCueState:
    return RoutineCueState(
        cue_kind=appt_cue.cue_kind,
        target_index=0,
        scheduled_arrival_at=appt_cue.scheduled_arrival_at,
        scheduled_departure_at=appt_cue.scheduled_departure_at,
        intended_departure_time=appt_cue.intended_departure_time,
        target_location_id=appt_cue.target_location_id,
        target_time=appt_cue.target_time,
        label=appt_cue.label,
        late_by_minutes=appt_cue.late_by_minutes,
        approaching_minutes=appt_cue.approaching_minutes,
        is_at_target_room=appt_cue.is_at_target_room,
        is_secret_target=appt_cue.is_secret_target,
        blocked_reason=appt_cue.blocked_reason,
        is_appointment=True,
        appointment_id=appt_cue.appointment_id,
    )


def _empty_routine_cue(*, blocked_reason: str | None = None) -> RoutineCueState:
    return RoutineCueState(
        cue_kind="none",
        target_index=0,
        scheduled_arrival_at=None,
        scheduled_departure_at=None,
        intended_departure_time=None,
        target_location_id=None,
        target_time=None,
        label=None,
        late_by_minutes=0,
        approaching_minutes=None,
        is_at_target_room=False,
        is_secret_target=False,
        blocked_reason=blocked_reason,
    )


def evaluate_routine_schedule_state(
    plan: MovementPlan,
    *,
    current_location_id: str,
    world_timestamp: str | None,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str] | None = None,
    non_secret_reachable_ids: set[str] | None = None,
) -> RoutineCueState:
    """Deterministically evaluate live Mode 2 deadline, upcoming reminder, or schedule pressure."""
    if plan.mode != "routine" or (not plan.routine_entries and not plan.appointments):
        return _empty_routine_cue()

    now_dt = parse_world_timestamp(world_timestamp)
    if now_dt is None:
        if not plan.routine_entries:
            return _empty_routine_cue(blocked_reason="World clock does not support timed routines.")
        safe_idx = max(0, min(plan.target_index, len(plan.routine_entries) - 1))
        raw_entry = plan.routine_entries[safe_idx]
        raw_is_secret = _is_secret_routine_location(
            raw_entry.location_id, non_secret_reachable_ids
        )
        return RoutineCueState(
            cue_kind="none",
            target_index=safe_idx,
            scheduled_arrival_at=plan.scheduled_arrival_at,
            scheduled_departure_at=plan.scheduled_departure_at,
            intended_departure_time=plan.intended_departure_time,
            target_location_id=None if raw_is_secret else raw_entry.location_id,
            target_time=raw_entry.target_time,
            label=None if raw_is_secret else raw_entry.label,
            late_by_minutes=0,
            approaching_minutes=None,
            is_at_target_room=False,
            is_secret_target=raw_is_secret,
            blocked_reason="World clock does not support timed routines.",
        )

    appt_cue = evaluate_appointment_schedule_state(
        plan,
        current_location_id=current_location_id,
        now_dt=now_dt,
        edges=edges,
        valid_location_ids=valid_location_ids,
        non_secret_reachable_ids=non_secret_reachable_ids,
    )
    if appt_cue is not None and (appt_cue.suppress_routine_cues or not plan.routine_entries):
        return _cue_from_appointment_data(appt_cue)
    if not plan.routine_entries:
        return _empty_routine_cue()

    entries = plan.routine_entries
    idx, arr_dt = _resolve_anchor_occurrence(
        entries, plan.target_index, now_dt, plan.scheduled_arrival_at
    )
    if not plan.in_transit:
        idx, arr_dt = _roll_to_active_routine_occurrence(
            entries=entries,
            initial_index=idx,
            initial_arrival_dt=arr_dt,
            now_dt=now_dt,
            current_location_id=current_location_id,
            edges=edges,
            valid_location_ids=valid_location_ids,
            known_secret_links=plan.known_secret_links,
            bypass_blocked_links=plan.bypass_blocked_links,
            unit_speed_modifier=plan.unit_speed_modifier,
        )

    entry = entries[idx]
    is_secret = _is_secret_routine_location(entry.location_id, non_secret_reachable_ids)
    dep_dt, ok, _, err = _evaluate_stop_departure(
        current_location_id=current_location_id,
        entry=entry,
        arrival_dt=arr_dt,
        edges=edges,
        valid_location_ids=valid_location_ids,
        known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links,
        unit_speed_modifier=plan.unit_speed_modifier,
        in_transit=plan.in_transit,
        waypoints=plan.waypoints,
        leg_elapsed_minutes=plan.leg_elapsed_minutes,
        fallback_departure_at=plan.scheduled_departure_at,
    )
    if not ok or dep_dt is None:
        return RoutineCueState(
            cue_kind="none",
            target_index=idx,
            scheduled_arrival_at=format_world_timestamp(arr_dt),
            scheduled_departure_at=None,
            intended_departure_time=None,
            target_location_id=None if is_secret else entry.location_id,
            target_time=entry.target_time,
            label=None if is_secret else entry.label,
            late_by_minutes=0,
            approaching_minutes=None,
            is_at_target_room=False,
            is_secret_target=is_secret,
            blocked_reason="Target destination is unavailable." if is_secret else err,
        )

    sched_arr_str = format_world_timestamp(arr_dt)
    sched_dep_str = format_world_timestamp(dep_dt)
    if current_location_id == entry.location_id and not plan.in_transit:
        upcoming_cue = _find_upcoming_next_room_cue(
            plan,
            entries=entries,
            idx=idx,
            arr_dt=arr_dt,
            sched_arr_str=sched_arr_str,
            sched_dep_str=sched_dep_str,
            now_dt=now_dt,
            current_location_id=current_location_id,
            edges=edges,
            valid_location_ids=valid_location_ids,
            non_secret_reachable_ids=non_secret_reachable_ids,
        )
        if upcoming_cue is not None:
            return upcoming_cue
        return RoutineCueState(
            cue_kind="none",
            target_index=idx,
            scheduled_arrival_at=sched_arr_str,
            scheduled_departure_at=sched_dep_str,
            intended_departure_time=format_routine_hhmm(dep_dt.hour, dep_dt.minute),
            target_location_id=None if is_secret else entry.location_id,
            target_time=entry.target_time,
            label=None if is_secret else entry.label,
            late_by_minutes=0,
            approaching_minutes=None,
            is_at_target_room=True,
            is_secret_target=is_secret,
        )

    return _build_routine_cue_from_departure(
        idx=idx,
        entry=entry,
        sched_arr_str=sched_arr_str,
        sched_dep_str=sched_dep_str,
        dep_dt=dep_dt,
        now_dt=now_dt,
        is_secret=is_secret,
    )
