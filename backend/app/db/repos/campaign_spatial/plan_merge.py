"""Pure helper functions for merging and validating layered MovementPlan updates."""

from __future__ import annotations

from app.db.repos.base import ForbiddenMovementPlanError
from app.engine.movement import is_world_clock_parseable
from app.schemas.party import (
    AppointmentEntry,
    MovementLinkOverride,
    MovementPlan,
    MovementPlanMode,
    RouteStop,
    RoutineEntry,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    _collapse_consecutive_route_stops,
    _sort_and_validate_appointments,
)
from app.schemas.world import WorldRecord


def merge_movement_plan_inputs(
    *,
    existing_plan: MovementPlan | None,
    clear_route: bool,
    clear_routine: bool,
    clear_appointments: bool,
    mode: MovementPlanMode | None,
    target_location_ids: list[str] | None,
    route_stops: list[RouteStop] | None,
    routine_entries: list[RoutineEntry] | None,
    appointments: list[AppointmentEntry] | None,
    loop: bool | None,
    dwell_minutes: int | None,
    unit_speed_modifier: float | None,
    known_secret_links: list[MovementLinkOverride] | None,
    bypass_blocked_links: list[MovementLinkOverride] | None,
    depart_next_turn: bool | None = None,
) -> tuple[
    list[RouteStop],
    list[RoutineEntry],
    list[AppointmentEntry],
    bool,
    int,
    float,
    list[MovementLinkOverride],
    list[MovementLinkOverride],
    bool,
    bool,
]:
    """Merge incoming partial/full MovementPlan mutation inputs onto any existing plan."""
    _unused_mode = mode
    eff_dwell = dwell_minutes if dwell_minutes is not None else (existing_plan.dwell_minutes if existing_plan else 0)
    eff_speed = unit_speed_modifier if unit_speed_modifier is not None else (existing_plan.unit_speed_modifier if existing_plan else 1.0)
    eff_loop = loop if loop is not None else (existing_plan.loop if existing_plan else False)
    k_links = list(known_secret_links) if known_secret_links is not None else (list(existing_plan.known_secret_links) if existing_plan else [])
    b_links = list(bypass_blocked_links) if bypass_blocked_links is not None else (list(existing_plan.bypass_blocked_links) if existing_plan else [])

    if clear_route:
        eff_stops: list[RouteStop] = []
    elif route_stops is not None:
        parsed_stops = [
            s if isinstance(s, RouteStop) else RouteStop.model_validate(s)
            for s in route_stops
        ]
        eff_stops = _collapse_consecutive_route_stops(parsed_stops)
    elif target_location_ids is not None:
        collapsed: list[str] = []
        for raw in target_location_ids:
            cid = str(raw or "").strip()
            if cid and (not collapsed or collapsed[-1] != cid):
                collapsed.append(cid)
        eff_stops = [
            RouteStop(location_id=tid, linger_minutes=eff_dwell)
            for tid in collapsed
        ]
    else:
        eff_stops = list(existing_plan.route_stops) if existing_plan else []

    if clear_routine:
        eff_routine: list[RoutineEntry] = []
    elif routine_entries is not None:
        eff_routine = [
            e if isinstance(e, RoutineEntry) else RoutineEntry.model_validate(e)
            for e in routine_entries
        ]
    else:
        eff_routine = list(existing_plan.routine_entries) if existing_plan else []

    if clear_appointments:
        eff_appointments: list[AppointmentEntry] = []
    elif appointments is not None:
        eff_appointments = [
            a if isinstance(a, AppointmentEntry) else AppointmentEntry.model_validate(a)
            for a in appointments
        ]
    else:
        eff_appointments = list(existing_plan.appointments) if existing_plan else []

    if clear_route:
        eff_depart_next_turn = False
    elif depart_next_turn is not None:
        eff_depart_next_turn = bool(depart_next_turn)
    elif existing_plan is not None and route_stops is None and target_location_ids is None:
        eff_depart_next_turn = bool(existing_plan.depart_next_turn)
    else:
        eff_depart_next_turn = False

    explicit_empty_clear = bool(
        clear_route
        or clear_routine
        or clear_appointments
        or (route_stops is not None and len(route_stops) == 0)
        or (routine_entries is not None and len(routine_entries) == 0)
        or (appointments is not None and len(appointments) == 0)
    )
    return (
        eff_stops,
        eff_routine,
        eff_appointments,
        eff_loop,
        eff_dwell,
        eff_speed,
        k_links,
        b_links,
        explicit_empty_clear,
        eff_depart_next_turn,
    )


def validate_appointments_and_preserve_secrets(
    *,
    world: WorldRecord,
    valid_ids: set[str],
    reachable: set[str] | None,
    unlock_lore: bool,
    world_ts: str | None,
    existing_plan: MovementPlan | None,
    incoming_appointments: list[AppointmentEntry] | None,
    eff_appointments: list[AppointmentEntry],
) -> list[AppointmentEntry]:
    """Validate incoming appointments, preserve hidden secret appointments in Player Mode, and sort."""
    if not unlock_lore and reachable is not None:
        if incoming_appointments is not None:
            for raw_appt in incoming_appointments:
                appt = raw_appt if isinstance(raw_appt, AppointmentEntry) else AppointmentEntry.model_validate(raw_appt)
                if appt.location_id == SECRET_ROUTINE_LOCATION_SENTINEL or appt.location_id not in reachable:
                    raise ForbiddenMovementPlanError(
                        f"Target location '{appt.location_id}' is gated behind an undiscovered secret passage."
                    )
        if existing_plan is not None and existing_plan.appointments:
            hidden_existing = [
                a for a in existing_plan.appointments if a.location_id not in reachable
            ]
            if hidden_existing:
                eff_ids = {a.id for a in eff_appointments}
                eff_appointments = [
                    *eff_appointments,
                    *(a for a in hidden_existing if a.id not in eff_ids),
                ]
    if not eff_appointments:
        return []
    if not is_world_clock_parseable(world_ts):
        raise ValueError(
            "Dated appointments require a canonical YYYY-MM-DD HH:MM world clock."
        )
    for appt in eff_appointments:
        if appt.location_id not in valid_ids:
            raise ValueError(
                f"Unknown location '{appt.location_id}' for world '{world.id}'."
            )
    return _sort_and_validate_appointments(eff_appointments)
