"""Mode 1 manual/patrol single-unit advancement and Mode 2 dispatch wrapper."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.engine.movement.routine_advancement import advance_routine_movement_plan
from app.engine.movement.routing import (
    MAX_TICK_STEPS,
    _select_best_traversable_edge,
    compute_leg_duration_minutes,
    compute_shortest_path,
)
from app.schemas.party import MovementEvent, MovementPlan, MovementPlanStatus
from app.schemas.world import LocationEdge

DirectEventKind = Literal[
    "moved",
    "in_transit",
    "arrived_destination",
    "arrived_at_player_location",
    "rerouted",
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
    events: list[MovementEvent] = field(default_factory=list)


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


def _compute_cycle_duration_without_player(
    plan: MovementPlan,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    new_player_location_id: str | None,
) -> float | None:
    targets = plan.target_location_ids
    unique_count = len(dict.fromkeys(targets))
    if not plan.loop or unique_count < 2:
        return None

    total_cycle = 0.0
    n = len(targets)
    for idx in range(n):
        src = targets[idx]
        dst = targets[(idx + 1) % n]
        if src not in valid_location_ids or dst not in valid_location_ids:
            return None
        if new_player_location_id and (src == new_player_location_id or dst == new_player_location_id):
            return None
        path_res = compute_shortest_path(
            src,
            dst,
            edges,
            known_secret_links=plan.known_secret_links,
            bypass_blocked_links=plan.bypass_blocked_links,
            unit_speed_modifier=plan.unit_speed_modifier,
        )
        if path_res is None:
            return None
        path, leg_minutes = path_res
        if new_player_location_id and new_player_location_id in path:
            return None
        total_cycle += leg_minutes + float(plan.dwell_minutes)
    return total_cycle if total_cycle > 0 else None


def _step_direct_dwell(
    state: _DirectTickState,
    plan: MovementPlan,
    goal: str,
    edges: Sequence[LocationEdge],
) -> Literal["continue", "break"]:
    consume = min(state.remaining, state.dwell_remaining)
    state.dwell_remaining = max(0.0, state.dwell_remaining - consume)
    state.remaining = max(0.0, state.remaining - consume)
    if state.dwell_remaining > 1e-9:
        return "continue"
    state.dwell_remaining = 0.0
    if not state.eff_loop and state.target_index >= len(state.targets) - 1 and state.loc == goal:
        state.status = "arrived"
        state.waypoints = [state.loc]
        return "break"
    state.status = "moving"
    path_res = compute_shortest_path(
        state.loc,
        state.targets[state.target_index],
        edges,
        known_secret_links=plan.known_secret_links,
        bypass_blocked_links=plan.bypass_blocked_links,
        unit_speed_modifier=plan.unit_speed_modifier,
    )
    if path_res is None:
        state.status = "blocked"
        state.status_reason = "No passable route to destination."
        state.waypoints = [state.loc]
        _emit_direct_event(
            state,
            "blocked",
            from_loc=state.loc,
            to_loc=state.targets[state.target_index],
            note=f"{state.unit_name} blocked: no passable route.",
        )
        return "break"
    state.waypoints = path_res[0]
    return "continue"


def _resolve_active_direct_edge(
    state: _DirectTickState,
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
        # Mid-transit link was deleted/blocked -> roll back cleanly to waypoints[0]
        state.in_transit = False
        state.leg_elapsed = 0.0
        if new_player_location_id and state.loc == new_player_location_id:
            state.status = "paused_on_scene"
            state.dwell_remaining = 0.0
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
        state.status = "blocked"
        state.status_reason = "No passable route to destination."
        state.waypoints = [state.loc]
        state.in_transit = False
        state.leg_elapsed = 0.0
        _emit_direct_event(
            state,
            "blocked",
            from_loc=state.loc,
            to_loc=goal,
            note=f"{state.unit_name} blocked: no passable route.",
        )
        return "break", None
    if was_in_transit:
        _emit_direct_event(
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


def _complete_direct_leg(
    state: _DirectTickState,
    plan: MovementPlan,
    u: str,
    v: str,
    goal: str,
    needed: float,
    location_names: Mapping[str, str],
    new_player_location_id: str | None,
) -> bool:
    """Complete edge u -> v for Mode 1 unit; return True to keep stepping."""
    state.remaining = max(0.0, state.remaining - needed)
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
        return False

    if state.loc == goal:
        dest_name = location_names.get(state.loc, state.loc)
        if not state.eff_loop and state.target_index >= len(state.targets) - 1:
            state.status = "arrived"
            state.waypoints = [state.loc]
            state.dwell_remaining = 0.0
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
        if plan.dwell_minutes > 0:
            state.status = "dwelling"
            state.dwell_remaining = float(plan.dwell_minutes)
        else:
            state.status = "moving"
        return True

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

    if state.status == "dwelling" or state.dwell_remaining > 1e-9:
        return _step_direct_dwell(state, plan, goal, edges) == "continue"

    if state.loc == goal and not state.in_transit:
        if not state.eff_loop and state.target_index >= len(state.targets) - 1:
            state.status = "arrived"
            state.waypoints = [state.loc]
            state.in_transit = False
            state.leg_elapsed = 0.0
            state.dwell_remaining = 0.0
            return False
        next_idx = (state.target_index + 1) % len(state.targets) if state.eff_loop else state.target_index + 1
        state.target_index = next_idx
        state.waypoints = [state.loc]
        if plan.dwell_minutes > 0:
            state.status = "dwelling"
            state.dwell_remaining = float(plan.dwell_minutes)
        else:
            state.status = "moving"
        return True

    action, active_edge = _resolve_active_direct_edge(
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

    if state.remaining + 1e-9 < needed:
        state.leg_elapsed += state.remaining
        state.remaining = 0.0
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
        state, plan, u, v, goal, needed, location_names, new_player_location_id
    )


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
) -> tuple[str, MovementPlan, list[MovementEvent]]:
    """Advance one unit's MovementPlan deterministically by elapsed_minutes (Mode 1 or Mode 2)."""
    if plan.mode == "routine":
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
        )
    if elapsed_minutes <= 0:
        return current_location_id, plan, []
    if plan.status in ("arrived", "blocked", "paused_in_player_party"):
        return current_location_id, plan, []

    if (
        not plan.in_transit
        and start_player_location_id
        and current_location_id == start_player_location_id
    ):
        if plan.status != "paused_on_scene":
            return (
                current_location_id,
                plan.model_copy(update={"status": "paused_on_scene"}),
                [],
            )
        return current_location_id, plan, []

    targets = list(plan.target_location_ids)
    eff_loop = bool(plan.loop and len(dict.fromkeys(targets)) >= 2)
    status = plan.status
    status_reason = plan.status_reason
    target_index = plan.target_index if 0 <= plan.target_index < len(targets) else 0
    dwell_remaining = float(plan.dwell_remaining_minutes)
    in_transit = bool(plan.in_transit)

    if status == "paused_on_scene":
        if not in_transit and new_player_location_id and current_location_id == new_player_location_id:
            return current_location_id, plan, []
        status = "dwelling" if dwell_remaining > 1e-9 else "moving"
        status_reason = None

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
        eff_loop=eff_loop,
        loc=current_location_id,
        initial_loc=current_location_id,
        status=status,
        status_reason=status_reason,
        target_index=target_index,
        waypoints=list(plan.waypoints),
        leg_elapsed=float(plan.leg_elapsed_minutes),
        dwell_remaining=dwell_remaining,
        in_transit=in_transit,
        remaining=float(elapsed_minutes),
    )

    steps = 0
    while state.remaining > 1e-9 and steps < MAX_TICK_STEPS:
        steps += 1
        if not _step_direct_tick(
            state, plan, edges, valid_location_ids, location_names, new_player_location_id, cycle_duration
        ):
            break

    if state.loc != state.initial_loc and not any(
        ev.kind in ("arrived_at_player_location", "arrived_destination", "moved")
        for ev in state.events
    ):
        loc_name = location_names.get(state.loc, state.loc)
        state.events.insert(
            0,
            MovementEvent(
                unit_kind=unit_kind,
                unit_id=unit_id,
                unit_name=unit_name,
                party_id=party_id,
                character_id=character_id,
                kind="moved",
                from_location_id=state.initial_loc,
                to_location_id=state.loc,
                note=f"{unit_name} moved to {loc_name}.",
            ),
        )

    next_plan = MovementPlan(
        mode=plan.mode,
        target_location_ids=targets,
        loop=eff_loop,
        dwell_minutes=plan.dwell_minutes,
        unit_speed_modifier=plan.unit_speed_modifier,
        known_secret_links=list(plan.known_secret_links),
        bypass_blocked_links=list(plan.bypass_blocked_links),
        status=state.status,
        status_reason=state.status_reason,
        target_index=state.target_index,
        waypoints=state.waypoints or [state.loc],
        leg_elapsed_minutes=round(max(0.0, state.leg_elapsed), 4),
        dwell_remaining_minutes=round(max(0.0, state.dwell_remaining), 4),
        in_transit=state.in_transit,
    )
    return state.loc, next_plan, state.events
