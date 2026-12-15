"""Leaf graph routing primitives, traversability rules, and unit representations."""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
import heapq
import math
from typing import Literal

from app.engine.world_clock import parse_world_timestamp
from app.schemas.party import MovementLinkOverride, MovementPlan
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


def _compute_cycle_duration_without_player(
    plan: MovementPlan,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    new_player_location_id: str | None,
) -> float | None:
    """Compute total duration of a looping Mode 1 patrol cycle when player is absent."""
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
        linger = (
            plan.route_stops[idx].linger_minutes
            if idx < len(plan.route_stops)
            else plan.dwell_minutes
        )
        total_cycle += leg_minutes + float(linger)
    return total_cycle if total_cycle > 0 else None
