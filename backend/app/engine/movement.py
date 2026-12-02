"""Deterministic off-screen shortest-path routing, multi-turn movement stepping, and spoiler masking."""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta
import heapq
import math
from typing import Literal

from app.engine.world_clock import format_world_timestamp, parse_world_timestamp
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import (
    MovementEvent,
    MovementLinkOverride,
    MovementPlan,
    MovementPlanMode,
    MovementPlanStatus,
    PartyRecord,
    RoutineEntry,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    USER_PARTY_MEMBER_ID,
    format_routine_hhmm,
    parse_routine_hhmm,
)
from app.schemas.world import (
    LocationEdge,
    LocationNode,
    WALKING_METERS_PER_MINUTE,
    is_edge_revealed,
    normalize_edge_speed_modifier,
)

MIN_EFFECTIVE_LEG_MINUTES = 0.01
MAX_TICK_STEPS = 512
UPCOMING_ROUTINE_WINDOW_MINUTES = 30

parse_routine_world_timestamp = parse_world_timestamp


def is_world_clock_parseable(timestamp_str: str | None) -> bool:
    """Return True if timestamp_str uses the canonical YYYY-MM-DD HH:MM clock required for Mode 2 routines."""
    return parse_world_timestamp(timestamp_str) is not None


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


def _sort_dedup_routine_entries(entries: Sequence[RoutineEntry]) -> list[RoutineEntry]:
    if not entries:
        raise ValueError("Daily routines require at least one scheduled stop.")
    seen_times: set[str] = set()
    keyed: list[tuple[tuple[int, int], RoutineEntry]] = []
    for raw in entries:
        entry = raw if isinstance(raw, RoutineEntry) else RoutineEntry.model_validate(raw)
        hm = parse_routine_hhmm(entry.target_time)
        if entry.target_time in seen_times:
            raise ValueError(
                f"Duplicate routine time '{entry.target_time}'; each stop must have a unique HH:MM."
            )
        seen_times.add(entry.target_time)
        keyed.append((hm, entry))
    keyed.sort(key=lambda item: item[0])
    return [item[1] for item in keyed]


def _entry_time(entry: RoutineEntry) -> time:
    hour, minute = parse_routine_hhmm(entry.target_time)
    return time(hour=hour, minute=minute)


def _find_earliest_occurrence_strictly_after(
    entries: Sequence[RoutineEntry],
    now_dt: datetime,
) -> tuple[int, datetime]:
    today = now_dt.date()
    for idx, entry in enumerate(entries):
        cand = datetime.combine(today, _entry_time(entry))
        if cand > now_dt:
            return idx, cand
    tomorrow = today + timedelta(days=1)
    return 0, datetime.combine(tomorrow, _entry_time(entries[0]))


def _next_occurrence_after(
    entries: Sequence[RoutineEntry],
    current_idx: int,
    current_arrival_dt: datetime,
) -> tuple[int, datetime]:
    if current_idx + 1 < len(entries):
        nxt_idx = current_idx + 1
        return nxt_idx, datetime.combine(current_arrival_dt.date(), _entry_time(entries[nxt_idx]))
    tomorrow = current_arrival_dt.date() + timedelta(days=1)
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
        if parsed.hour == exp_t.hour and parsed.minute == exp_t.minute:
            # Fast-shift multi-day lags within 24h of now_dt so rollover runs in O(len(entries)).
            if now_dt > parsed + timedelta(days=1):
                days_behind = int((now_dt - parsed).total_seconds() // 86400)
                if days_behind > 0:
                    parsed = parsed + timedelta(days=days_behind)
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
    for _ in range(len(entries) * 2 + 4):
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
    if plan.mode != "routine" or not plan.routine_entries:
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
        )

    now_dt = parse_world_timestamp(world_timestamp)
    if now_dt is None:
        safe_idx = max(0, min(plan.target_index, len(plan.routine_entries) - 1))
        raw_entry = plan.routine_entries[safe_idx]
        raw_is_secret = bool(
            raw_entry.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
            or (
                non_secret_reachable_ids is not None
                and raw_entry.location_id not in non_secret_reachable_ids
            )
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
    is_secret = bool(
        entry.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
        or (non_secret_reachable_ids is not None and entry.location_id not in non_secret_reachable_ids)
    )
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
    dep_hhmm = format_routine_hhmm(dep_dt.hour, dep_dt.minute)
    if current_location_id == entry.location_id and not plan.in_transit:
        if len(entries) >= 2:
            scan_idx, scan_arr_dt = idx, arr_dt
            for _ in range(len(entries) - 1):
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
                        nxt_is_secret = bool(
                            scan_entry.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
                            or (
                                non_secret_reachable_ids is not None
                                and scan_entry.location_id not in non_secret_reachable_ids
                            )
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
                            intended_departure_time=format_routine_hhmm(
                                nxt_dep_dt.hour, nxt_dep_dt.minute
                            ),
                            target_location_id=None if nxt_is_secret else scan_entry.location_id,
                            target_time=scan_entry.target_time,
                            label=None if nxt_is_secret else scan_entry.label,
                            late_by_minutes=0,
                            approaching_minutes=nxt_approaching,
                            is_at_target_room=False,
                            is_secret_target=nxt_is_secret,
                        )
                break
        return RoutineCueState(
            cue_kind="none",
            target_index=idx,
            scheduled_arrival_at=sched_arr_str,
            scheduled_departure_at=sched_dep_str,
            intended_departure_time=dep_hhmm,
            target_location_id=None if is_secret else entry.location_id,
            target_time=entry.target_time,
            label=None if is_secret else entry.label,
            late_by_minutes=0,
            approaching_minutes=None,
            is_at_target_room=True,
            is_secret_target=is_secret,
        )

    safe_loc_id = None if is_secret else entry.location_id
    safe_label = None if is_secret else entry.label
    if now_dt > dep_dt:
        late_secs = (now_dt - dep_dt).total_seconds()
        late_mins = max(1, int(late_secs // 60))
        return RoutineCueState(
            cue_kind="overdue",
            target_index=idx,
            scheduled_arrival_at=sched_arr_str,
            scheduled_departure_at=sched_dep_str,
            intended_departure_time=dep_hhmm,
            target_location_id=safe_loc_id,
            target_time=entry.target_time,
            label=safe_label,
            late_by_minutes=late_mins,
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


@dataclass
class _MovementUnit:
    """Transient uniform representation over NPC parties and solo off-screen NPCs."""

    unit_kind: Literal["party", "solo"]
    unit_id: str
    unit_name: str
    party_id: str | None
    character_id: str | None
    current_location_id: str
    plan: MovementPlan


def _collapse_consecutive_targets(target_location_ids: Sequence[str]) -> list[str]:
    collapsed: list[str] = []
    for raw in target_location_ids:
        cid = str(raw or "").strip()
        if not cid:
            continue
        if not collapsed or collapsed[-1] != cid:
            collapsed.append(cid)
    return collapsed


def _override_matches(
    from_location_id: str,
    to_location_id: str,
    overrides: Sequence[MovementLinkOverride],
) -> bool:
    for ov in overrides:
        if ov.from_location_id == from_location_id and ov.to_location_id == to_location_id:
            return True
        if (
            ov.bidirectional
            and ov.from_location_id == to_location_id
            and ov.to_location_id == from_location_id
        ):
            return True
    return False


def is_edge_traversable(
    edge: LocationEdge,
    *,
    known_secret_links: Sequence[MovementLinkOverride] = (),
    bypass_blocked_links: Sequence[MovementLinkOverride] = (),
) -> bool:
    """Return True if directed edge is passable under unit-specific overrides."""
    if edge.is_blocked and not _override_matches(
        edge.from_location_id, edge.to_location_id, bypass_blocked_links
    ):
        return False
    if edge.is_secret and not _override_matches(
        edge.from_location_id, edge.to_location_id, known_secret_links
    ):
        return False
    return True


def compute_leg_duration_minutes(
    edge: LocationEdge,
    unit_speed_modifier: float = 1.0,
) -> float:
    """Compute physical traversal duration (minutes) along a single directed edge."""
    dist_raw = float(edge.distance_meters)
    if not math.isfinite(dist_raw):
        dist_raw = float(WALKING_METERS_PER_MINUTE)
    dist = max(1.0, dist_raw)
    edge_speed = normalize_edge_speed_modifier(edge.speed_modifier)
    speed_raw = float(unit_speed_modifier)
    if not math.isfinite(speed_raw):
        raise ValueError("unit_speed_modifier must be finite.")
    unit_speed = max(0.25, min(10.0, speed_raw))
    return max(
        MIN_EFFECTIVE_LEG_MINUTES,
        dist / (WALKING_METERS_PER_MINUTE * edge_speed * unit_speed),
    )


def compute_edge_routing_weight(
    edge: LocationEdge,
    unit_speed_modifier: float = 1.0,
) -> float:
    """Compute weighted Dijkstra edge cost factoring edge obstacles."""
    dur = compute_leg_duration_minutes(edge, unit_speed_modifier)
    obs_count = min(len(edge.obstacles or ()), 6)
    return dur * (1.0 + 0.15 * obs_count)


def _select_best_traversable_edge(
    u: str,
    v: str,
    edges: Sequence[LocationEdge],
    *,
    known_secret_links: Sequence[MovementLinkOverride] = (),
    bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    unit_speed_modifier: float = 1.0,
) -> LocationEdge | None:
    best: LocationEdge | None = None
    best_key: tuple[float, float, str] | None = None
    for edge in edges:
        if edge.from_location_id != u or edge.to_location_id != v:
            continue
        if not is_edge_traversable(
            edge,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
        ):
            continue
        key = (
            compute_edge_routing_weight(edge, unit_speed_modifier),
            compute_leg_duration_minutes(edge, unit_speed_modifier),
            edge.id,
        )
        if best_key is None or key < best_key:
            best_key = key
            best = edge
    return best


def compute_non_secret_reachable_location_ids(
    locations: Sequence[LocationNode],
    edges: Sequence[LocationEdge],
    *,
    start_location_id: str | None,
    revealed_edge_ids: Sequence[str] | set[str] = (),
    revealed_edge_pairs: Sequence[tuple[str, str]] | set[tuple[str, str]] = (),
    visited_location_ids: Sequence[str] | set[str] = (),
    current_location_id: str | None = None,
) -> set[str]:
    """Return location IDs non-secret-reachable from the world start (plus visited/current room)."""
    valid_ids = {loc.id for loc in locations}
    r_ids = set(revealed_edge_ids)
    r_pairs = set(revealed_edge_pairs)
    adj: dict[str, list[str]] = {}
    for edge in edges:
        u = edge.from_location_id
        v = edge.to_location_id
        if u not in valid_ids or v not in valid_ids:
            continue
        if (not edge.is_secret) or is_edge_revealed(edge.id, u, v, r_ids, r_pairs):
            adj.setdefault(u, []).append(v)

    reachable: set[str] = set()
    if start_location_id and start_location_id in valid_ids:
        queue: deque[str] = deque([start_location_id])
        reachable.add(start_location_id)
        while queue:
            cur = queue.popleft()
            for nxt in adj.get(cur, ()):
                if nxt not in reachable:
                    reachable.add(nxt)
                    queue.append(nxt)

    for loc_id in visited_location_ids:
        if loc_id in valid_ids:
            reachable.add(loc_id)
    if current_location_id and current_location_id in valid_ids:
        reachable.add(current_location_id)
    return reachable


def compute_shortest_path(
    start_location_id: str,
    goal_location_id: str,
    edges: Sequence[LocationEdge],
    *,
    known_secret_links: Sequence[MovementLinkOverride] = (),
    bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    unit_speed_modifier: float = 1.0,
) -> tuple[list[str], float] | None:
    """Run directed Dijkstra over traversable edges and return (waypoints, physical_minutes)."""
    if not start_location_id or not goal_location_id:
        return None
    if start_location_id == goal_location_id:
        return ([start_location_id], 0.0)

    best_by_pair: dict[tuple[str, str], tuple[float, float, str]] = {}
    for edge in edges:
        if not is_edge_traversable(
            edge,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
        ):
            continue
        u = edge.from_location_id
        v = edge.to_location_id
        w = compute_edge_routing_weight(edge, unit_speed_modifier)
        dur = compute_leg_duration_minutes(edge, unit_speed_modifier)
        cand = (w, dur, edge.id)
        pair = (u, v)
        if pair not in best_by_pair or cand < best_by_pair[pair]:
            best_by_pair[pair] = cand

    adj: dict[str, list[tuple[str, float, float]]] = {}
    for (u, v), (w, dur, _eid) in best_by_pair.items():
        adj.setdefault(u, []).append((v, w, dur))

    dist_weight: dict[str, float] = {start_location_id: 0.0}
    dist_dur: dict[str, float] = {start_location_id: 0.0}
    prev_node: dict[str, str] = {}
    heap: list[tuple[float, float, str]] = [(0.0, 0.0, start_location_id)]
    visited: set[str] = set()

    while heap:
        cur_w, cur_d, cur = heapq.heappop(heap)
        if cur in visited:
            continue
        visited.add(cur)
        if cur == goal_location_id:
            path = [cur]
            while path[-1] in prev_node:
                path.append(prev_node[path[-1]])
            path.reverse()
            return (path, cur_d)
        for nxt, edge_w, edge_dur in adj.get(cur, ()):
            if nxt in visited:
                continue
            cand_w = cur_w + edge_w
            cand_d = cur_d + edge_dur
            if nxt not in dist_weight or cand_w < dist_weight[nxt] - 1e-12:
                dist_weight[nxt] = cand_w
                dist_dur[nxt] = cand_d
                prev_node[nxt] = cur
                heapq.heappush(heap, (cand_w, cand_d, nxt))

    return None


def _build_routed_plan_fields(
    *,
    current_location_id: str,
    target_location_ids: list[str],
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
) -> MovementPlan:
    eff_idx = target_index % len(target_location_ids)
    goal = target_location_ids[eff_idx]
    if valid_location_ids is not None and goal not in valid_location_ids:
        return MovementPlan(
            mode=mode,
            target_location_ids=target_location_ids,
            loop=loop,
            dwell_minutes=dwell_minutes,
            unit_speed_modifier=unit_speed_modifier,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
            status="blocked",
            status_reason=f"Target location '{goal}' no longer exists.",
            target_index=eff_idx,
            waypoints=[current_location_id],
            leg_elapsed_minutes=0.0,
            dwell_remaining_minutes=0.0,
            in_transit=False,
        )

    if current_location_id == goal and not loop and eff_idx >= len(target_location_ids) - 1:
        return MovementPlan(
            mode=mode,
            target_location_ids=target_location_ids,
            loop=False,
            dwell_minutes=dwell_minutes,
            unit_speed_modifier=unit_speed_modifier,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
            status="arrived",
            status_reason=None,
            target_index=eff_idx,
            waypoints=[current_location_id],
            leg_elapsed_minutes=0.0,
            dwell_remaining_minutes=0.0,
            in_transit=False,
        )

    if current_location_id == goal and len(target_location_ids) >= 2:
        advanced = False
        for _ in range(len(target_location_ids)):
            if not loop and eff_idx >= len(target_location_ids) - 1:
                return MovementPlan(
                    mode=mode,
                    target_location_ids=target_location_ids,
                    loop=False,
                    dwell_minutes=dwell_minutes,
                    unit_speed_modifier=unit_speed_modifier,
                    known_secret_links=known_secret_links,
                    bypass_blocked_links=bypass_blocked_links,
                    status="arrived",
                    status_reason=None,
                    target_index=eff_idx,
                    waypoints=[current_location_id],
                    leg_elapsed_minutes=0.0,
                    dwell_remaining_minutes=0.0,
                    in_transit=False,
                )
            eff_idx = (eff_idx + 1) % len(target_location_ids) if loop else min(eff_idx + 1, len(target_location_ids) - 1)
            goal = target_location_ids[eff_idx]
            if goal != current_location_id:
                advanced = True
                break
        if not advanced:
            return MovementPlan(
                mode=mode,
                target_location_ids=target_location_ids,
                loop=False,
                dwell_minutes=dwell_minutes,
                unit_speed_modifier=unit_speed_modifier,
                known_secret_links=known_secret_links,
                bypass_blocked_links=bypass_blocked_links,
                status="arrived",
                status_reason=None,
                target_index=eff_idx,
                waypoints=[current_location_id],
                leg_elapsed_minutes=0.0,
                dwell_remaining_minutes=0.0,
                in_transit=False,
            )
        if valid_location_ids is not None and goal not in valid_location_ids:
            return MovementPlan(
                mode=mode,
                target_location_ids=target_location_ids,
                loop=loop,
                dwell_minutes=dwell_minutes,
                unit_speed_modifier=unit_speed_modifier,
                known_secret_links=known_secret_links,
                bypass_blocked_links=bypass_blocked_links,
                status="blocked",
                status_reason=f"Target location '{goal}' no longer exists.",
                target_index=eff_idx,
                waypoints=[current_location_id],
                leg_elapsed_minutes=0.0,
                dwell_remaining_minutes=0.0,
                in_transit=False,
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
        return MovementPlan(
            mode=mode,
            target_location_ids=target_location_ids,
            loop=loop,
            dwell_minutes=dwell_minutes,
            unit_speed_modifier=unit_speed_modifier,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
            status="blocked",
            status_reason="No passable route to destination.",
            target_index=eff_idx,
            waypoints=[current_location_id],
            leg_elapsed_minutes=0.0,
            dwell_remaining_minutes=0.0,
            in_transit=False,
        )

    waypoints, _ = path_res
    on_scene = bool(player_location_id and current_location_id == player_location_id)
    return MovementPlan(
        mode=mode,
        target_location_ids=target_location_ids,
        loop=loop,
        dwell_minutes=dwell_minutes,
        unit_speed_modifier=unit_speed_modifier,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        status="paused_on_scene" if on_scene else "moving",
        status_reason=None,
        target_index=eff_idx,
        waypoints=waypoints,
        leg_elapsed_minutes=0.0,
        dwell_remaining_minutes=0.0,
        in_transit=False,
    )


def _dedupe_link_overrides(
    overrides: Sequence[MovementLinkOverride],
) -> list[MovementLinkOverride]:
    seen: set[tuple[str, str, bool]] = set()
    out: list[MovementLinkOverride] = []
    for ov in overrides:
        if ov.from_location_id == ov.to_location_id:
            continue
        key = (ov.from_location_id, ov.to_location_id, bool(ov.bidirectional))
        if key not in seen:
            seen.add(key)
            out.append(ov)
    return out


def _build_routine_plan_fields(
    *,
    current_location_id: str,
    routine_entries: list[RoutineEntry],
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
    entries = _sort_dedup_routine_entries(routine_entries)
    now_dt = parse_world_timestamp(world_timestamp)
    if now_dt is None:
        raise ValueError("Clock-driven routines require a canonical YYYY-MM-DD HH:MM world clock.")

    if use_strict_forward_anchor or not existing_scheduled_arrival_at:
        eff_idx, arr_dt = _find_earliest_occurrence_strictly_after(entries, now_dt)
        seed_arr_str = format_world_timestamp(arr_dt)
    else:
        eff_idx, arr_dt = _resolve_anchor_occurrence(
            entries, target_index, now_dt, existing_scheduled_arrival_at
        )
        seed_arr_str = format_world_timestamp(arr_dt)

    seed_plan = MovementPlan(
        mode="routine",
        routine_entries=entries,
        unit_speed_modifier=unit_speed_modifier,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        status="dwelling",
        target_index=eff_idx,
        waypoints=[current_location_id],
        scheduled_arrival_at=seed_arr_str,
    )
    cue = evaluate_routine_schedule_state(
        seed_plan,
        current_location_id=current_location_id,
        world_timestamp=world_timestamp,
        edges=edges,
        valid_location_ids=valid_location_ids,
    )
    eff_entry = entries[cue.target_index]
    if cue.blocked_reason:
        return MovementPlan(
            mode="routine",
            routine_entries=entries,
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
    world_timestamp: str | None = None,
) -> MovementPlan:
    """Construct an initialized MovementPlan (Mode 1 waypoints or Mode 2 daily clock routine)."""
    speed_raw = float(unit_speed_modifier)
    if not math.isfinite(speed_raw):
        raise ValueError("unit_speed_modifier must be finite.")
    eff_speed = max(0.25, min(10.0, speed_raw))
    eff_dwell = max(0, min(10080, int(dwell_minutes)))
    k_links = _dedupe_link_overrides(known_secret_links)
    b_links = _dedupe_link_overrides(bypass_blocked_links)

    if mode == "routine":
        entries = _sort_dedup_routine_entries(routine_entries)
        return _build_routine_plan_fields(
            current_location_id=current_location_id,
            routine_entries=entries,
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

    targets = _collapse_consecutive_targets(target_location_ids)
    if not targets:
        raise ValueError("target_location_ids must include at least one location ID.")
    unique_count = len(dict.fromkeys(targets))
    eff_loop = bool(loop and unique_count >= 2)

    start_idx = 0
    if len(targets) >= 2 and targets[0] == current_location_id:
        for i, tid in enumerate(targets):
            if tid != current_location_id:
                start_idx = i
                break

    return _build_routed_plan_fields(
        current_location_id=current_location_id,
        target_location_ids=targets,
        target_index=start_idx,
        loop=eff_loop,
        dwell_minutes=eff_dwell,
        unit_speed_modifier=eff_speed,
        known_secret_links=k_links,
        bypass_blocked_links=b_links,
        edges=edges,
        valid_location_ids=valid_location_ids,
        player_location_id=player_location_id,
        mode=mode,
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
    if plan.status == "paused_in_player_party" and not force_resume:
        return plan.model_copy(
            update={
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
    if plan.mode == "routine":
        if not plan.routine_entries:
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
    if plan.status == "arrived" and not plan.loop and not force_resume:
        return plan.model_copy(
            update={
                "waypoints": [new_location_id],
                "leg_elapsed_minutes": 0.0,
                "dwell_remaining_minutes": 0.0,
                "in_transit": False,
            }
        )

    targets = list(plan.target_location_ids)
    eff_loop = bool(plan.loop and len(dict.fromkeys(targets)) >= 2)
    idx = plan.target_index if 0 <= plan.target_index < len(targets) else 0
    return _build_routed_plan_fields(
        current_location_id=new_location_id,
        target_location_ids=targets,
        target_index=idx,
        loop=eff_loop,
        dwell_minutes=plan.dwell_minutes,
        unit_speed_modifier=plan.unit_speed_modifier,
        known_secret_links=list(plan.known_secret_links),
        bypass_blocked_links=list(plan.bypass_blocked_links),
        edges=edges,
        valid_location_ids=valid_location_ids,
        player_location_id=player_location_id,
        mode=plan.mode,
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
    if plan.status == "paused_in_player_party":
        return current_location_id, plan, []
    entries = list(plan.routine_entries)
    if not entries:
        return current_location_id, plan, []

    new_dt = parse_world_timestamp(new_world_timestamp)
    if new_dt is None:
        paused_plan = plan.model_copy(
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
        return current_location_id, paused_plan, []

    prev_dt = parse_world_timestamp(prev_world_timestamp)
    if prev_dt is not None and new_dt < prev_dt:
        return current_location_id, plan, []
    if prev_dt is None:
        prev_dt = new_dt - timedelta(minutes=max(0.0, float(elapsed_minutes)))

    def _sync_hold_plan(cur_loc: str, base_plan: MovementPlan, ref_ts: str) -> MovementPlan:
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
    if not allow_initial_co_located_departure and (
        co_located_hold or is_on_scene_start or is_on_scene_hold
    ):
        return current_location_id, _sync_hold_plan(current_location_id, plan, new_world_timestamp or format_world_timestamp(new_dt)), []

    if elapsed_minutes <= 0 and new_dt <= prev_dt:
        if (
            not plan.in_transit
            and new_player_location_id
            and current_location_id == new_player_location_id
            and plan.status != "blocked"
        ):
            return (
                current_location_id,
                _sync_hold_plan(
                    current_location_id,
                    plan,
                    new_world_timestamp or format_world_timestamp(new_dt),
                ),
                [],
            )
        return current_location_id, plan, []

    if plan.status == "blocked" and (
        entries[plan.target_index if 0 <= plan.target_index < len(entries) else 0].location_id
        not in valid_location_ids
    ):
        return current_location_id, plan, []

    eff_end_dt = new_dt if new_dt > prev_dt else prev_dt + timedelta(minutes=max(0.0, float(elapsed_minutes)))
    cur_clock = prev_dt
    loc = current_location_id
    initial_loc = current_location_id
    target_index, arr_dt = _resolve_anchor_occurrence(
        entries, plan.target_index, cur_clock, plan.scheduled_arrival_at
    )
    waypoints = list(plan.waypoints) or [loc]
    leg_elapsed = float(plan.leg_elapsed_minutes)
    in_transit = bool(plan.in_transit)
    status = plan.status
    status_reason = plan.status_reason
    stored_dep_at = plan.scheduled_departure_at

    # Resuming after player left (or catching up from paused_on_scene / idle state)
    if status == "paused_on_scene" or not in_transit:
        target_index, arr_dt = _roll_to_active_routine_occurrence(
            entries=entries,
            initial_index=target_index,
            initial_arrival_dt=arr_dt,
            now_dt=cur_clock,
            current_location_id=loc,
            edges=edges,
            valid_location_ids=valid_location_ids,
            known_secret_links=plan.known_secret_links,
            bypass_blocked_links=plan.bypass_blocked_links,
            unit_speed_modifier=plan.unit_speed_modifier,
        )
        if status == "paused_on_scene":
            status = "dwelling"
            status_reason = None

    did_multiday_fast_forward = False
    events: list[MovementEvent] = []

    def _emit_ev(
        kind: Literal[
            "moved",
            "in_transit",
            "arrived_destination",
            "arrived_at_player_location",
            "rerouted",
            "blocked",
        ],
        *,
        from_loc: str,
        to_loc: str,
        next_wp: str | None = None,
        ratio: float | None = None,
        note: str = "",
    ) -> None:
        events.append(
            MovementEvent(
                unit_kind=unit_kind,
                unit_id=unit_id,
                unit_name=unit_name,
                party_id=party_id,
                character_id=character_id,
                kind=kind,
                from_location_id=from_loc,
                to_location_id=to_loc,
                next_waypoint_id=next_wp,
                progress_ratio=ratio,
                note=note,
            )
        )

    steps = 0
    while cur_clock < eff_end_dt and steps < MAX_TICK_STEPS:
        steps += 1
        if not did_multiday_fast_forward and not in_transit:
            span_minutes = (eff_end_dt - cur_clock).total_seconds() / 60.0
            if span_minutes >= 2880.0:
                did_multiday_fast_forward = True
                if not _routine_cycle_touches_player(
                    plan,
                    loc,
                    edges,
                    valid_location_ids,
                    new_player_location_id,
                    active_target_index=target_index,
                ):
                    excess_days = max(0, int(span_minutes // 1440.0) - 1)
                    if excess_days > 0:
                        cur_clock = cur_clock + timedelta(days=excess_days)
                        arr_dt = arr_dt + timedelta(days=excess_days)
        goal = entries[target_index].location_id
        if goal not in valid_location_ids:
            was_blocked = status == "blocked"
            status = "blocked"
            status_reason = f"Target location '{goal}' no longer exists."
            in_transit = False
            leg_elapsed = 0.0
            waypoints = [loc]
            if not was_blocked:
                _emit_ev(
                    "blocked",
                    from_loc=loc,
                    to_loc=goal,
                    note=f"{unit_name} stopped: {status_reason}",
                )
            break

        # Case 1: Already at active target room
        if loc == goal and not in_transit:
            if cur_clock < arr_dt:
                if eff_end_dt < arr_dt:
                    cur_clock = eff_end_dt
                    status = "dwelling"
                    status_reason = None
                    waypoints = [loc]
                    break
                cur_clock = arr_dt
            target_index, arr_dt = _next_occurrence_after(entries, target_index, arr_dt)
            status = "dwelling"
            status_reason = None
            waypoints = [loc]
            continue

        # Case 2: Not in transit -> check departure deadline against cur_clock
        if not in_transit:
            dep_dt, ok, route_wps, err = _evaluate_stop_departure(
                current_location_id=loc,
                entry=entries[target_index],
                arrival_dt=arr_dt,
                edges=edges,
                valid_location_ids=valid_location_ids,
                known_secret_links=plan.known_secret_links,
                bypass_blocked_links=plan.bypass_blocked_links,
                unit_speed_modifier=plan.unit_speed_modifier,
            )
            if not ok or dep_dt is None:
                was_blocked = status == "blocked"
                status = "blocked"
                status_reason = err or "No passable route to destination."
                waypoints = [loc]
                if not was_blocked:
                    _emit_ev(
                        "blocked",
                        from_loc=loc,
                        to_loc=goal,
                        note=f"{unit_name} blocked: no passable route.",
                    )
                break
            if cur_clock < dep_dt:
                if eff_end_dt <= dep_dt:
                    cur_clock = eff_end_dt
                    status = "dwelling"
                    status_reason = None
                    waypoints = [loc]
                    break
                cur_clock = dep_dt
            waypoints = route_wps
            stored_dep_at = format_world_timestamp(dep_dt)
            status = "moving"
            status_reason = None

        # Case 3: Ensure eligible edge along waypoints[0] -> waypoints[1]
        active_edge: LocationEdge | None = None
        if len(waypoints) >= 2 and waypoints[0] == loc:
            active_edge = _select_best_traversable_edge(
                waypoints[0],
                waypoints[1],
                edges,
                known_secret_links=plan.known_secret_links,
                bypass_blocked_links=plan.bypass_blocked_links,
                unit_speed_modifier=plan.unit_speed_modifier,
            )

        if active_edge is None or (not in_transit and waypoints[-1] != goal):
            was_in_transit = in_transit
            if was_in_transit:
                in_transit = False
                leg_elapsed = 0.0
                if new_player_location_id and loc == new_player_location_id:
                    status = "paused_on_scene"
                    waypoints = [loc]
                    break
            path_res = compute_shortest_path(
                loc,
                goal,
                edges,
                known_secret_links=plan.known_secret_links,
                bypass_blocked_links=plan.bypass_blocked_links,
                unit_speed_modifier=plan.unit_speed_modifier,
            )
            if path_res is None:
                was_blocked = status == "blocked"
                status = "blocked"
                status_reason = "No passable route to destination."
                waypoints = [loc]
                in_transit = False
                leg_elapsed = 0.0
                if not was_blocked:
                    _emit_ev(
                        "blocked",
                        from_loc=loc,
                        to_loc=goal,
                        note=f"{unit_name} blocked: no passable route.",
                    )
                break
            if was_in_transit:
                _emit_ev(
                    "rerouted",
                    from_loc=loc,
                    to_loc=goal,
                    note=f"{unit_name} rerouted around a disrupted path.",
                )
            waypoints = path_res[0]
            if len(waypoints) < 2:
                continue
            active_edge = _select_best_traversable_edge(
                waypoints[0],
                waypoints[1],
                edges,
                known_secret_links=plan.known_secret_links,
                bypass_blocked_links=plan.bypass_blocked_links,
                unit_speed_modifier=plan.unit_speed_modifier,
            )
            if active_edge is None:
                status = "blocked"
                status_reason = "No passable route to destination."
                waypoints = [loc]
                break

        u = waypoints[0]
        v = waypoints[1]
        leg_duration = compute_leg_duration_minutes(active_edge, plan.unit_speed_modifier)
        needed = max(0.0, leg_duration - leg_elapsed)
        avail_minutes = max(0.0, (eff_end_dt - cur_clock).total_seconds() / 60.0)

        if avail_minutes + 1e-9 < needed:
            leg_elapsed += avail_minutes
            cur_clock = eff_end_dt
            in_transit = True
            status = "moving"
            status_reason = None
            ratio = min(1.0, max(0.0, leg_elapsed / leg_duration))
            v_name = location_names.get(v, v)
            _emit_ev(
                "in_transit",
                from_loc=u,
                to_loc=v,
                next_wp=v,
                ratio=round(ratio, 4),
                note=f"{unit_name} is in transit toward {v_name}.",
            )
            break

        # Complete leg u -> v
        cur_clock = cur_clock + timedelta(seconds=needed * 60.0)
        leg_elapsed = 0.0
        in_transit = False
        loc = v
        waypoints = waypoints[1:] if len(waypoints) > 1 else [loc]
        status_reason = None

        if new_player_location_id and loc == new_player_location_id:
            status = "paused_on_scene"
            if loc == goal and cur_clock >= arr_dt:
                target_index, arr_dt = _next_occurrence_after(entries, target_index, arr_dt)
            room_name = location_names.get(loc, loc)
            _emit_ev(
                "arrived_at_player_location",
                from_loc=u,
                to_loc=loc,
                note=f"{unit_name} arrived at {room_name}.",
            )
            break

        if loc == goal:
            if cur_clock < arr_dt:
                if eff_end_dt < arr_dt:
                    cur_clock = eff_end_dt
                    status = "dwelling"
                    status_reason = None
                    waypoints = [loc]
                    break
                cur_clock = arr_dt
            target_index, arr_dt = _next_occurrence_after(entries, target_index, arr_dt)
            waypoints = [loc]
            status = "dwelling"
            status_reason = None
            continue

        status = "moving"

    if loc != initial_loc and not any(
        ev.kind in ("arrived_at_player_location", "arrived_destination", "moved")
        for ev in events
    ):
        loc_name = location_names.get(loc, loc)
        events.insert(
            0,
            MovementEvent(
                unit_kind=unit_kind,
                unit_id=unit_id,
                unit_name=unit_name,
                party_id=party_id,
                character_id=character_id,
                kind="moved",
                from_location_id=initial_loc,
                to_location_id=loc,
                note=f"{unit_name} moved to {loc_name}.",
            ),
        )

    eff_ts_str = format_world_timestamp(eff_end_dt)
    sched_arr_str = format_world_timestamp(arr_dt)
    if status == "blocked":
        final_plan = plan.model_copy(
            update={
                "status": "blocked",
                "status_reason": status_reason,
                "target_index": target_index,
                "waypoints": waypoints or [loc],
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
        return loc, final_plan, events

    if status == "paused_on_scene" or (
        not in_transit and new_player_location_id and loc == new_player_location_id
    ):
        hold_seed = plan.model_copy(
            update={
                "status": "paused_on_scene",
                "target_index": target_index,
                "waypoints": [loc],
                "leg_elapsed_minutes": 0.0,
                "dwell_remaining_minutes": 0.0,
                "in_transit": False,
                "scheduled_arrival_at": sched_arr_str,
                "scheduled_departure_at": stored_dep_at,
            }
        )
        return loc, _sync_hold_plan(loc, hold_seed, eff_ts_str), events

    if in_transit:
        sched_dep_str = stored_dep_at
    else:
        dep_dt, ok, _, _ = _evaluate_stop_departure(
            current_location_id=loc,
            entry=entries[target_index],
            arrival_dt=arr_dt,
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
        status=status,
        status_reason=status_reason,
        target_index=target_index,
        waypoints=waypoints or [loc],
        leg_elapsed_minutes=round(max(0.0, leg_elapsed), 4),
        dwell_remaining_minutes=0.0,
        in_transit=in_transit,
        scheduled_arrival_at=sched_arr_str,
        scheduled_departure_at=sched_dep_str,
        delayed_target_location_id=None,
        delayed_target_time=None,
        delayed_label=None,
        intended_departure_time=None,
        late_by_minutes=0,
    )
    return loc, next_plan, events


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
) -> tuple[str, MovementPlan, list[MovementEvent]]:
    """Deterministically execute smart catch-up and step off-scene when an overdue Mode 2 unit excuses itself."""
    if plan.mode != "routine" or not plan.routine_entries or plan.status == "paused_in_player_party":
        return current_location_id, plan, []
    anchor_ts = prev_world_timestamp or new_world_timestamp
    if parse_world_timestamp(anchor_ts) is None:
        return current_location_id, plan, []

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
        edges=edges,
        valid_location_ids=valid_location_ids,
    )
    initial_first_hop: str | None = None
    if anchor_cue.target_location_id and anchor_cue.target_location_id != current_location_id:
        initial_path_res = compute_shortest_path(
            current_location_id,
            anchor_cue.target_location_id,
            edges,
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
        edges=edges,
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
    filtered_sub = [
        ev for ev in sub_events if ev.kind not in ("in_transit", "moved")
    ]
    return stepped_loc, stepped_plan, [departure_ev, *filtered_sub]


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
    waypoints = list(plan.waypoints)
    leg_elapsed = float(plan.leg_elapsed_minutes)
    dwell_remaining = float(plan.dwell_remaining_minutes)
    in_transit = bool(plan.in_transit)
    loc = current_location_id
    initial_loc = current_location_id

    if status == "paused_on_scene":
        if not in_transit and new_player_location_id and loc == new_player_location_id:
            return loc, plan, []
        status = "dwelling" if dwell_remaining > 1e-9 else "moving"
        status_reason = None

    events: list[MovementEvent] = []
    remaining = float(elapsed_minutes)
    steps = 0
    did_cycle_fast_forward = False
    cycle_duration = _compute_cycle_duration_without_player(
        plan, edges, valid_location_ids, new_player_location_id
    )

    def _emit_ev(
        kind: Literal[
            "moved",
            "in_transit",
            "arrived_destination",
            "arrived_at_player_location",
            "rerouted",
            "blocked",
        ],
        *,
        from_loc: str,
        to_loc: str,
        next_wp: str | None = None,
        ratio: float | None = None,
        note: str = "",
    ) -> None:
        events.append(
            MovementEvent(
                unit_kind=unit_kind,
                unit_id=unit_id,
                unit_name=unit_name,
                party_id=party_id,
                character_id=character_id,
                kind=kind,
                from_location_id=from_loc,
                to_location_id=to_loc,
                next_waypoint_id=next_wp,
                progress_ratio=ratio,
                note=note,
            )
        )

    while remaining > 1e-9 and steps < MAX_TICK_STEPS:
        steps += 1
        goal = targets[target_index]
        if goal not in valid_location_ids:
            status = "blocked"
            status_reason = f"Target location '{goal}' no longer exists."
            in_transit = False
            leg_elapsed = 0.0
            dwell_remaining = 0.0
            waypoints = [loc]
            _emit_ev(
                "blocked",
                from_loc=loc,
                to_loc=goal,
                note=f"{unit_name} stopped: {status_reason}",
            )
            break

        # Cycle modulo fast-forward whenever anchored cleanly on a cycle boundary
        if (
            not did_cycle_fast_forward
            and cycle_duration is not None
            and not in_transit
            and dwell_remaining <= 1e-9
            and eff_loop
        ):
            prev_idx = (target_index - 1) % len(targets)
            if loc == targets[prev_idx] and remaining >= cycle_duration:
                remaining %= cycle_duration
                waypoints = [loc]
                did_cycle_fast_forward = True
                if remaining <= 1e-9:
                    break

        if status == "dwelling" or dwell_remaining > 1e-9:
            consume = min(remaining, dwell_remaining)
            dwell_remaining = max(0.0, dwell_remaining - consume)
            remaining = max(0.0, remaining - consume)
            if dwell_remaining <= 1e-9:
                dwell_remaining = 0.0
                if not eff_loop and target_index >= len(targets) - 1 and loc == goal:
                    status = "arrived"
                    waypoints = [loc]
                    break
                status = "moving"
                path_res = compute_shortest_path(
                    loc,
                    targets[target_index],
                    edges,
                    known_secret_links=plan.known_secret_links,
                    bypass_blocked_links=plan.bypass_blocked_links,
                    unit_speed_modifier=plan.unit_speed_modifier,
                )
                if path_res is None:
                    status = "blocked"
                    status_reason = "No passable route to destination."
                    waypoints = [loc]
                    _emit_ev(
                        "blocked",
                        from_loc=loc,
                        to_loc=targets[target_index],
                        note=f"{unit_name} blocked: no passable route.",
                    )
                    break
                waypoints = path_res[0]
            continue

        if loc == goal and not in_transit:
            if not eff_loop and target_index >= len(targets) - 1:
                status = "arrived"
                waypoints = [loc]
                in_transit = False
                leg_elapsed = 0.0
                dwell_remaining = 0.0
                break
            next_idx = (target_index + 1) % len(targets) if eff_loop else target_index + 1
            target_index = next_idx
            waypoints = [loc]
            if plan.dwell_minutes > 0:
                status = "dwelling"
                dwell_remaining = float(plan.dwell_minutes)
            else:
                status = "moving"
            continue

        # Ensure an eligible active leg waypoints[0] -> waypoints[1]
        active_edge: LocationEdge | None = None
        if len(waypoints) >= 2 and waypoints[0] == loc:
            active_edge = _select_best_traversable_edge(
                waypoints[0],
                waypoints[1],
                edges,
                known_secret_links=plan.known_secret_links,
                bypass_blocked_links=plan.bypass_blocked_links,
                unit_speed_modifier=plan.unit_speed_modifier,
            )

        if active_edge is None or (not in_transit and waypoints[-1] != goal):
            was_in_transit = in_transit
            if was_in_transit:
                # Mid-transit link was deleted/blocked -> roll back cleanly to waypoints[0]
                in_transit = False
                leg_elapsed = 0.0
                if new_player_location_id and loc == new_player_location_id:
                    status = "paused_on_scene"
                    dwell_remaining = 0.0
                    waypoints = [loc]
                    break
            path_res = compute_shortest_path(
                loc,
                goal,
                edges,
                known_secret_links=plan.known_secret_links,
                bypass_blocked_links=plan.bypass_blocked_links,
                unit_speed_modifier=plan.unit_speed_modifier,
            )
            if path_res is None:
                status = "blocked"
                status_reason = "No passable route to destination."
                waypoints = [loc]
                in_transit = False
                leg_elapsed = 0.0
                _emit_ev(
                    "blocked",
                    from_loc=loc,
                    to_loc=goal,
                    note=f"{unit_name} blocked: no passable route.",
                )
                break
            if was_in_transit:
                _emit_ev(
                    "rerouted",
                    from_loc=loc,
                    to_loc=goal,
                    note=f"{unit_name} rerouted around a disrupted path.",
                )
            waypoints = path_res[0]
            if len(waypoints) < 2:
                continue
            active_edge = _select_best_traversable_edge(
                waypoints[0],
                waypoints[1],
                edges,
                known_secret_links=plan.known_secret_links,
                bypass_blocked_links=plan.bypass_blocked_links,
                unit_speed_modifier=plan.unit_speed_modifier,
            )
            if active_edge is None:
                status = "blocked"
                status_reason = "No passable route to destination."
                waypoints = [loc]
                break

        u = waypoints[0]
        v = waypoints[1]
        leg_duration = compute_leg_duration_minutes(active_edge, plan.unit_speed_modifier)
        needed = max(0.0, leg_duration - leg_elapsed)

        if remaining + 1e-9 < needed:
            leg_elapsed += remaining
            remaining = 0.0
            in_transit = True
            status = "moving"
            status_reason = None
            ratio = min(1.0, max(0.0, leg_elapsed / leg_duration))
            v_name = location_names.get(v, v)
            _emit_ev(
                "in_transit",
                from_loc=u,
                to_loc=v,
                next_wp=v,
                ratio=round(ratio, 4),
                note=f"{unit_name} is in transit toward {v_name}.",
            )
            break

        # Complete leg u -> v
        remaining = max(0.0, remaining - needed)
        leg_elapsed = 0.0
        in_transit = False
        loc = v
        waypoints = waypoints[1:] if len(waypoints) > 1 else [loc]
        status_reason = None

        if new_player_location_id and loc == new_player_location_id:
            status = "paused_on_scene"
            dwell_remaining = 0.0
            if loc == goal and not (not eff_loop and target_index >= len(targets) - 1):
                target_index = (target_index + 1) % len(targets) if eff_loop else target_index + 1
            room_name = location_names.get(loc, loc)
            _emit_ev(
                "arrived_at_player_location",
                from_loc=u,
                to_loc=loc,
                note=f"{unit_name} arrived at {room_name}.",
            )
            break

        if loc == goal:
            dest_name = location_names.get(loc, loc)
            if not eff_loop and target_index >= len(targets) - 1:
                status = "arrived"
                waypoints = [loc]
                dwell_remaining = 0.0
                _emit_ev(
                    "arrived_destination",
                    from_loc=u,
                    to_loc=loc,
                    note=f"{unit_name} arrived at {dest_name}.",
                )
                break
            target_index = (target_index + 1) % len(targets) if eff_loop else target_index + 1
            waypoints = [loc]
            if plan.dwell_minutes > 0:
                status = "dwelling"
                dwell_remaining = float(plan.dwell_minutes)
            else:
                status = "moving"
            continue

        status = "moving"

    if loc != initial_loc and not any(
        ev.kind in ("arrived_at_player_location", "arrived_destination", "moved")
        for ev in events
    ):
        loc_name = location_names.get(loc, loc)
        events.insert(
            0,
            MovementEvent(
                unit_kind=unit_kind,
                unit_id=unit_id,
                unit_name=unit_name,
                party_id=party_id,
                character_id=character_id,
                kind="moved",
                from_location_id=initial_loc,
                to_location_id=loc,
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
        status=status,
        status_reason=status_reason,
        target_index=target_index,
        waypoints=waypoints or [loc],
        leg_elapsed_minutes=round(max(0.0, leg_elapsed), 4),
        dwell_remaining_minutes=round(max(0.0, dwell_remaining), 4),
        in_transit=in_transit,
    )
    return loc, next_plan, events


def get_in_transit_character_ids(
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot] | None = None,
) -> set[str]:
    """Return IDs of all characters currently mid-edge (`in_transit=True`)."""
    in_transit_ids: set[str] = set()
    for p in parties:
        if p.movement_plan is not None and p.movement_plan.in_transit:
            for mid in p.member_ids:
                if mid != USER_PARTY_MEMBER_ID:
                    in_transit_ids.add(mid)
    for cid, st in (character_states or {}).items():
        if st.movement_plan is not None and st.movement_plan.in_transit:
            in_transit_ids.add(cid)
    return in_transit_ids


def advance_all_offscreen_movements(
    *,
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot],
    character_names: Mapping[str, str],
    edges: Sequence[LocationEdge],
    locations: Sequence[LocationNode],
    start_player_location_id: str | None,
    new_player_location_id: str | None,
    elapsed_minutes: float,
    skip_party_ids: Sequence[str] | set[str] = (),
    skip_character_ids: Sequence[str] | set[str] = (),
    prev_world_timestamp: str | None = None,
    new_world_timestamp: str | None = None,
    delay_check_party_ids: Sequence[str] | set[str] = (),
    delay_check_character_ids: Sequence[str] | set[str] = (),
) -> tuple[
    list[PartyRecord],
    dict[str, MovementPlan | None],
    dict[str, str],
    list[MovementEvent],
]:
    """Advance all off-screen NPC parties and solo NPCs in a unified pass (plus Mode 2 co-located holds)."""
    valid_location_ids = {loc.id for loc in locations}
    location_names = {loc.id: loc.name for loc in locations}
    skip_p_set = set(skip_party_ids)
    skip_c_set = set(skip_character_ids)
    delay_p_set = set(delay_check_party_ids)
    delay_c_set = set(delay_check_character_ids)

    npc_party_member_ids: set[str] = set()
    player_party_member_ids: set[str] = set()
    for p in parties:
        if USER_PARTY_MEMBER_ID in p.member_ids:
            player_party_member_ids.update(m for m in p.member_ids if m != USER_PARTY_MEMBER_ID)
        else:
            npc_party_member_ids.update(p.member_ids)

    updated_parties: list[PartyRecord] = []
    updated_char_plans: dict[str, MovementPlan | None] = {}
    moved_char_locations: dict[str, str] = {}
    all_events: list[MovementEvent] = []

    for p in parties:
        if USER_PARTY_MEMBER_ID in p.member_ids or p.movement_plan is None:
            updated_parties.append(p)
            continue
        is_skipped = p.id in skip_p_set
        is_delay_hold = (
            p.movement_plan.mode == "routine"
            and (
                p.id in delay_p_set
                or (
                    is_skipped
                    and not p.movement_plan.in_transit
                    and new_player_location_id is not None
                    and p.location_id == new_player_location_id
                )
            )
        )
        if is_skipped and not is_delay_hold:
            if (
                p.movement_plan.mode == "routine"
                and p.movement_plan.status == "paused_on_scene"
                and new_player_location_id is not None
                and p.location_id != new_player_location_id
            ):
                cleared_p_plan = reroute_movement_plan_after_relocation(
                    p.movement_plan,
                    p.location_id,
                    edges,
                    valid_location_ids=valid_location_ids,
                    player_location_id=new_player_location_id,
                    world_timestamp=new_world_timestamp,
                )
                updated_parties.append(p.model_copy(update={"movement_plan": cleared_p_plan}))
            else:
                updated_parties.append(p)
            continue
        party_label = p.name or "NPC Group"
        unit = _MovementUnit(
            unit_kind="party",
            unit_id=p.id,
            unit_name=party_label,
            party_id=p.id,
            character_id=None,
            current_location_id=p.location_id,
            plan=p.movement_plan,
        )
        new_loc, new_plan, evs = advance_movement_plan(
            unit_kind=unit.unit_kind,
            unit_id=unit.unit_id,
            unit_name=unit.unit_name,
            party_id=unit.party_id,
            character_id=unit.character_id,
            current_location_id=unit.current_location_id,
            plan=unit.plan,
            edges=edges,
            valid_location_ids=valid_location_ids,
            location_names=location_names,
            elapsed_minutes=elapsed_minutes,
            start_player_location_id=start_player_location_id,
            new_player_location_id=new_player_location_id,
            prev_world_timestamp=prev_world_timestamp,
            new_world_timestamp=new_world_timestamp,
            co_located_hold=is_delay_hold,
        )
        updated_parties.append(
            p.model_copy(
                update={
                    "location_id": new_loc,
                    "movement_plan": new_plan,
                }
            )
        )
        all_events.extend(evs)
        if new_loc != p.location_id:
            for mid in p.member_ids:
                moved_char_locations[mid] = new_loc
        else:
            for mid in p.member_ids:
                prev_st = character_states.get(mid)
                if prev_st is not None and prev_st.current_location_id != new_loc:
                    moved_char_locations[mid] = new_loc

    # Clear stray solo plans ONLY for members currently belonging to an NPC party.
    for mid in npc_party_member_ids:
        prev_st = character_states.get(mid)
        if prev_st is not None and prev_st.movement_plan is not None:
            updated_char_plans[mid] = None

    for cid, snap in character_states.items():
        if cid in npc_party_member_ids or cid in player_party_member_ids:
            continue
        if snap.movement_plan is None:
            continue
        is_skipped = cid in skip_c_set
        is_delay_hold = (
            snap.movement_plan.mode == "routine"
            and (
                cid in delay_c_set
                or (
                    is_skipped
                    and not snap.movement_plan.in_transit
                    and new_player_location_id is not None
                    and snap.current_location_id == new_player_location_id
                )
            )
        )
        if is_skipped and not is_delay_hold:
            if (
                snap.movement_plan.mode == "routine"
                and snap.movement_plan.status == "paused_on_scene"
                and new_player_location_id is not None
                and snap.current_location_id != new_player_location_id
            ):
                updated_char_plans[cid] = reroute_movement_plan_after_relocation(
                    snap.movement_plan,
                    snap.current_location_id,
                    edges,
                    valid_location_ids=valid_location_ids,
                    player_location_id=new_player_location_id,
                    world_timestamp=new_world_timestamp,
                )
            continue
        char_label = character_names.get(cid, cid)
        unit = _MovementUnit(
            unit_kind="solo",
            unit_id=cid,
            unit_name=char_label,
            party_id=None,
            character_id=cid,
            current_location_id=snap.current_location_id,
            plan=snap.movement_plan,
        )
        new_loc, new_plan, evs = advance_movement_plan(
            unit_kind=unit.unit_kind,
            unit_id=unit.unit_id,
            unit_name=unit.unit_name,
            party_id=unit.party_id,
            character_id=unit.character_id,
            current_location_id=unit.current_location_id,
            plan=unit.plan,
            edges=edges,
            valid_location_ids=valid_location_ids,
            location_names=location_names,
            elapsed_minutes=elapsed_minutes,
            start_player_location_id=start_player_location_id,
            new_player_location_id=new_player_location_id,
            prev_world_timestamp=prev_world_timestamp,
            new_world_timestamp=new_world_timestamp,
            co_located_hold=is_delay_hold,
        )
        if new_plan != snap.movement_plan:
            updated_char_plans[cid] = new_plan
        if new_loc != snap.current_location_id:
            moved_char_locations[cid] = new_loc
        all_events.extend(evs)

    return updated_parties, updated_char_plans, moved_char_locations, all_events


def _is_leg_undiscovered_secret(
    from_location_id: str,
    to_location_id: str,
    edges: Sequence[LocationEdge],
    revealed_ids: set[str],
    revealed_pairs: set[tuple[str, str]],
) -> bool:
    matching = [
        e for e in edges if e.from_location_id == from_location_id and e.to_location_id == to_location_id
    ]
    if not matching:
        return False
    for e in matching:
        if (not e.is_secret) or is_edge_revealed(e.id, from_location_id, to_location_id, revealed_ids, revealed_pairs):
            return False
    return True


def mask_movement_plan_for_player(
    plan: MovementPlan | None,
    *,
    edges: Sequence[LocationEdge],
    revealed_edge_ids: Sequence[str] | set[str],
    revealed_edge_pairs: Sequence[tuple[str, str]] | set[tuple[str, str]] = (),
    non_secret_reachable_ids: set[str] | None = None,
) -> MovementPlan | None:
    """Strip GM-only secret link hints, targets, and unreachable secret waypoints for Player Mode."""
    if plan is None:
        return None
    r_ids = set(revealed_edge_ids)
    r_pairs = set(revealed_edge_pairs)
    truncated: list[str] = []
    if plan.waypoints and (
        non_secret_reachable_ids is None or plan.waypoints[0] in non_secret_reachable_ids
    ):
        truncated.append(plan.waypoints[0])
        for i in range(len(plan.waypoints) - 1):
            u = plan.waypoints[i]
            v = plan.waypoints[i + 1]
            if _is_leg_undiscovered_secret(u, v, edges, r_ids, r_pairs):
                break
            if non_secret_reachable_ids is not None and v not in non_secret_reachable_ids:
                break
            truncated.append(v)

    update_fields: dict[str, object] = {
        "known_secret_links": [],
        "waypoints": truncated,
    }
    if non_secret_reachable_ids is not None:
        filtered_bypass = [
            ov
            for ov in plan.bypass_blocked_links
            if ov.from_location_id in non_secret_reachable_ids
            and ov.to_location_id in non_secret_reachable_ids
        ]
        if plan.mode == "routine":
            has_secret_entry = any(
                entry.location_id not in non_secret_reachable_ids for entry in plan.routine_entries
            )
            masked_entries = [
                entry.model_copy(
                    update={
                        "location_id": SECRET_ROUTINE_LOCATION_SENTINEL,
                        "label": None,
                    }
                )
                if entry.location_id not in non_secret_reachable_ids
                else entry
                for entry in plan.routine_entries
            ]
            delayed_is_secret = bool(
                plan.delayed_target_location_id
                and plan.delayed_target_location_id not in non_secret_reachable_ids
            )
            masked_reason = plan.status_reason
            if masked_reason and (has_secret_entry or "Target location '" in masked_reason):
                masked_reason = "Route currently blocked."
            update_fields["routine_entries"] = masked_entries
            update_fields["target_index"] = (
                min(plan.target_index, len(masked_entries) - 1) if masked_entries else 0
            )
            update_fields["bypass_blocked_links"] = filtered_bypass
            update_fields["status_reason"] = masked_reason
            if delayed_is_secret:
                update_fields["delayed_target_location_id"] = None
                update_fields["delayed_label"] = None
        else:
            filtered_targets = [
                tid for tid in plan.target_location_ids if tid in non_secret_reachable_ids
            ]
            masked_reason = plan.status_reason
            if masked_reason and (
                any(tid not in non_secret_reachable_ids for tid in plan.target_location_ids)
                or "Target location '" in masked_reason
            ):
                masked_reason = "Route currently blocked."
            update_fields["target_location_ids"] = filtered_targets
            update_fields["target_index"] = (
                min(plan.target_index, len(filtered_targets) - 1) if filtered_targets else 0
            )
            update_fields["bypass_blocked_links"] = filtered_bypass
            update_fields["status_reason"] = masked_reason

    return plan.model_copy(update=update_fields)


def mask_movement_events_for_player(
    events: Sequence[MovementEvent],
    *,
    edges: Sequence[LocationEdge],
    revealed_edge_ids: Sequence[str] | set[str],
    revealed_edge_pairs: Sequence[tuple[str, str]] | set[tuple[str, str]] = (),
    non_secret_reachable_ids: set[str] | None = None,
) -> list[MovementEvent]:
    """Mask undiscovered secret destination/origin details in movement telemetry for Player Mode."""
    r_ids = set(revealed_edge_ids)
    r_pairs = set(revealed_edge_pairs)
    masked: list[MovementEvent] = []
    for ev in events:
        secret_leg = _is_leg_undiscovered_secret(
            ev.from_location_id,
            ev.to_location_id,
            edges,
            r_ids,
            r_pairs,
        )
        secret_next = bool(
            ev.next_waypoint_id
            and _is_leg_undiscovered_secret(
                ev.from_location_id,
                ev.next_waypoint_id,
                edges,
                r_ids,
                r_pairs,
            )
        )
        from_hidden = bool(
            non_secret_reachable_ids is not None
            and ev.from_location_id
            and ev.from_location_id not in non_secret_reachable_ids
        )
        to_hidden = bool(
            non_secret_reachable_ids is not None
            and ev.to_location_id
            and ev.to_location_id not in non_secret_reachable_ids
        )
        next_hidden = bool(
            non_secret_reachable_ids is not None
            and ev.next_waypoint_id
            and ev.next_waypoint_id not in non_secret_reachable_ids
        )
        if not (secret_leg or secret_next or from_hidden or to_hidden or next_hidden):
            masked.append(ev)
            continue
        if ev.kind == "arrived_at_player_location":
            masked.append(
                ev.model_copy(
                    update={
                        "from_location_id": ev.to_location_id,
                        "next_waypoint_id": None,
                    }
                )
            )
        else:
            safe_anchor = "" if from_hidden else ev.from_location_id
            if ev.kind == "in_transit":
                masked_note = f"{ev.unit_name} is in transit."
            elif ev.kind == "excused_departure":
                masked_note = f"{ev.unit_name} excused themselves and left."
            elif ev.kind == "auto_extracted_routine":
                masked_note = f"{ev.unit_name} adopted a scheduled routine."
            else:
                masked_note = f"{ev.unit_name} is moving off-screen."
            masked.append(
                ev.model_copy(
                    update={
                        "from_location_id": safe_anchor,
                        "to_location_id": safe_anchor,
                        "next_waypoint_id": None,
                        "note": masked_note,
                    }
                )
            )
    return masked


def format_recent_arrivals_cue(
    events: Sequence[MovementEvent],
    *,
    location_names: Mapping[str, str],
    active_location_id: str,
) -> str:
    """Format a concise 1-turn arrival cue block for Phase 3 Cognition and Zone 4."""
    arrivals = [
        ev
        for ev in events
        if ev.kind == "arrived_at_player_location" and ev.to_location_id == active_location_id
    ]
    if not arrivals:
        return ""
    lines: list[str] = ["<recent_arrivals>"]
    room_name = location_names.get(active_location_id, active_location_id)
    for ev in arrivals:
        origin_name = (
            location_names.get(ev.from_location_id, ev.from_location_id)
            if ev.from_location_id and ev.from_location_id != active_location_id
            else "nearby"
        )
        if ev.unit_kind == "party":
            lines.append(
                f"- Group '{ev.unit_name}' just arrived at {room_name} (from {origin_name})."
            )
        else:
            lines.append(
                f"- {ev.unit_name} just arrived at {room_name} (from {origin_name})."
            )
    lines.append("</recent_arrivals>")
    return "\n".join(lines)
