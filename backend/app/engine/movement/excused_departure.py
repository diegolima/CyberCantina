"""Excused departure step helper for overdue Mode 2 units."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal

from app.engine.movement.routine_advancement import advance_routine_movement_plan
from app.engine.movement.routines import evaluate_routine_schedule_state
from app.engine.movement.routing import (
    MIN_EFFECTIVE_LEG_MINUTES,
    compute_shortest_path,
)
from app.engine.spatial_access import resolve_unit_traversable_edges
from app.engine.world_clock import parse_world_timestamp
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import MovementEvent, MovementPlan, is_plan_paused_in_party
from app.schemas.world import LocationEdge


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
    edge_block_overrides: Mapping[str, bool] | None = None,
    member_states: Sequence[CharacterStateSnapshot] = (),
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

    unit_edges = resolve_unit_traversable_edges(
        edges,
        edge_block_overrides=edge_block_overrides,
        member_states=member_states,
    )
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
        edges=unit_edges,
        valid_location_ids=valid_location_ids,
    )
    initial_first_hop: str | None = None
    if anchor_cue.target_location_id and anchor_cue.target_location_id != current_location_id:
        initial_path_res = compute_shortest_path(
            current_location_id,
            anchor_cue.target_location_id,
            unit_edges,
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
        edges=unit_edges,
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
