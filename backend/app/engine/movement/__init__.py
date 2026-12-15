"""Deterministic off-screen shortest-path routing, multi-turn movement stepping, and spoiler masking."""

from __future__ import annotations

from app.engine.movement.advancement import advance_movement_plan
from app.engine.world_clock import has_spelled_clock_time
from app.engine.movement.appointment_lifecycle import (
    AppointmentOutcome,
    finalize_requested_appointment_ends,
    has_live_ongoing_appointment,
)
from app.engine.movement.appointments import (
    AppointmentCueData,
    evaluate_appointment_departure,
    evaluate_appointment_schedule_state,
)
from app.engine.movement.masking import (
    format_recent_arrivals_cue,
    mask_movement_events_for_player,
    mask_movement_plan_for_player,
)
from app.engine.movement.orchestration import (
    OffscreenAdvanceResult,
    advance_all_offscreen_movements,
    advance_all_offscreen_movements_with_appointments,
    execute_excused_departure_step,
    execute_route_departure_step,
    get_in_transit_character_ids,
)
from app.engine.movement.plan_builder import (
    build_movement_plan,
    reroute_movement_plan_after_relocation,
)
from app.engine.movement.routine_advancement import advance_routine_movement_plan
from app.engine.movement.routines import (
    RoutineCueState,
    evaluate_routine_schedule_state,
)
from app.engine.movement.routing import (
    MAX_TICK_STEPS,
    MIN_EFFECTIVE_LEG_MINUTES,
    UPCOMING_ROUTINE_WINDOW_MINUTES,
    compute_edge_routing_weight,
    compute_leg_duration_minutes,
    compute_non_secret_reachable_location_ids,
    compute_shortest_path,
    is_edge_traversable,
    is_world_clock_parseable,
    parse_routine_world_timestamp,
)
from app.engine.movement.threshold import (
    ThresholdVisitorInfo,
    WaitClampPreview,
    collect_waiting_threshold_visitors,
    compute_path_or_threshold_approach,
    find_threshold_approach_path,
    format_waiting_threshold_reason,
    is_unit_waiting_at_threshold_for,
    preview_wait_interruption,
    resolve_threshold_arrival_at_node,
)

__all__ = [
    "AppointmentCueData",
    "AppointmentOutcome",
    "MAX_TICK_STEPS",
    "MIN_EFFECTIVE_LEG_MINUTES",
    "OffscreenAdvanceResult",
    "RoutineCueState",
    "ThresholdVisitorInfo",
    "UPCOMING_ROUTINE_WINDOW_MINUTES",
    "WaitClampPreview",
    "advance_all_offscreen_movements",
    "advance_all_offscreen_movements_with_appointments",
    "advance_movement_plan",
    "advance_routine_movement_plan",
    "build_movement_plan",
    "collect_waiting_threshold_visitors",
    "compute_edge_routing_weight",
    "compute_leg_duration_minutes",
    "compute_non_secret_reachable_location_ids",
    "compute_path_or_threshold_approach",
    "compute_shortest_path",
    "evaluate_appointment_departure",
    "evaluate_appointment_schedule_state",
    "evaluate_routine_schedule_state",
    "execute_excused_departure_step",
    "execute_route_departure_step",
    "finalize_requested_appointment_ends",
    "find_threshold_approach_path",
    "format_recent_arrivals_cue",
    "format_waiting_threshold_reason",
    "get_in_transit_character_ids",
    "has_live_ongoing_appointment",
    "has_spelled_clock_time",
    "is_edge_traversable",
    "is_unit_waiting_at_threshold_for",
    "is_world_clock_parseable",
    "mask_movement_events_for_player",
    "mask_movement_plan_for_player",
    "parse_routine_world_timestamp",
    "preview_wait_interruption",
    "reroute_movement_plan_after_relocation",
    "resolve_threshold_arrival_at_node",
]
