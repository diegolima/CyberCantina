"""Static fast-travel subgraph filtering and shortest-path Dijkstra planning."""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import heapq

from app.engine.movement import (
    compute_edge_routing_weight,
    get_in_transit_character_ids,
)
from app.engine.spatial_access import (
    collect_player_party_escort_access,
    resolve_actor_edge_access,
)
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import PartyRecord
from app.schemas.persona import PersonaTurnStateSnapshot
from app.schemas.turn import WorldStateSnapshot
from app.schemas.world import (
    LocationEdge,
    LocationNode,
    WorldRecord,
    derive_travel_minutes,
    is_edge_revealed,
    resolve_revealed_edge_pairs,
)

MAX_FAST_TRAVEL_HOPS = 32


class FastTravelValidationError(ValueError):
    """Curated user-safe validation error raised when multi-hop travel cannot start."""

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


@dataclass(frozen=True)
class FastTravelRoutePlan:
    """Planned shortest-time static fast-travel route from origin to destination."""

    edges: tuple[LocationEdge, ...]
    destinations: tuple[LocationNode, ...]
    total_weight_minutes: float
    total_minutes: int
    hops: int


def _build_static_fast_travel_adjacency(
    *,
    world: WorldRecord,
    world_snapshot: WorldStateSnapshot,
    player_state: PersonaTurnStateSnapshot,
    char_states: Mapping[str, CharacterStateSnapshot],
    origin_location_id: str,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
    gm_unlocked_spatial: bool = False,
) -> tuple[dict[str, LocationNode], set[str], dict[str, list[LocationEdge]]]:
    loc_by_id = {loc.id: loc for loc in world.locations}
    eff_actor_id = (player_actor_id or "").strip() or (persona_character_id or "").strip()
    pov_snap = char_states.get(eff_actor_id) if eff_actor_id else None
    pov_disc = pov_snap.discovered_state if (pov_snap is not None and not gm_unlocked_spatial) else None
    visited_ids = set(pov_disc.visited_location_ids if pov_disc is not None else (world_snapshot.visited_location_ids or ()))
    revealed_ids = set(pov_disc.revealed_edge_ids if pov_disc is not None else (world_snapshot.revealed_edge_ids or ()))
    revealed_pairs = resolve_revealed_edge_pairs(world.edges, revealed_ids)
    actor_items = (
        [*(pov_snap.equipped or ()), *(pov_snap.inventory or ())]
        if pov_snap is not None and (pov_snap.equipped or pov_snap.inventory)
        else [*(player_state.equipped or ()), *(player_state.inventory or ())]
    )
    actor_bypass = (
        list(pov_snap.bypass_blocked_links)
        if pov_snap is not None and pov_snap.bypass_blocked_links
        else list(player_state.player_bypass_blocked_links)
    )
    escort_items, escort_bypass = collect_player_party_escort_access(
        world_snapshot.parties,
        char_states,
        active_location_id=origin_location_id,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )

    adj: dict[str, list[LocationEdge]] = {}
    for edge in world.edges:
        u = edge.from_location_id
        v = edge.to_location_id
        if u not in loc_by_id or v not in loc_by_id:
            continue
        if u not in visited_ids or v not in visited_ids:
            continue
        # Enforced even when GM Mode (unlock_lore=True) is active.
        if edge.is_secret and not is_edge_revealed(
            edge.id, u, v, revealed_ids, revealed_pairs
        ):
            continue
        resolution = resolve_actor_edge_access(
            u,
            v,
            base_is_blocked=edge.is_blocked,
            edge_block_overrides=world_snapshot.edge_block_overrides,
            actor_items=actor_items,
            actor_bypass_links=actor_bypass,
            escort_items=escort_items,
            escort_bypass_links=escort_bypass,
        )
        if not resolution.traversable or resolution.status == "blocked":
            continue
        adj.setdefault(u, []).append(edge)

    for edges in adj.values():
        edges.sort(key=lambda e: e.id)
    return loc_by_id, visited_ids, adj


def _is_reachable_unbounded(
    *,
    origin_id: str,
    target_id: str,
    adj: Mapping[str, Sequence[LocationEdge]],
) -> bool:
    visited = {origin_id}
    queue = deque([origin_id])
    while queue:
        u = queue.popleft()
        for edge in adj.get(u, ()):
            v = edge.to_location_id
            if v == target_id:
                return True
            if v not in visited:
                visited.add(v)
                queue.append(v)
    return False


def compute_fast_travel_shortest_path(
    *,
    origin_location_id: str,
    target_location_id: str,
    world: WorldRecord,
    world_snapshot: WorldStateSnapshot,
    player_state: PersonaTurnStateSnapshot,
    char_states: Mapping[str, CharacterStateSnapshot],
    max_hops: int = MAX_FAST_TRAVEL_HOPS,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
    gm_unlocked_spatial: bool = False,
) -> FastTravelRoutePlan:
    """Compute shortest-time fast-travel route obeying strict static subgraph rules."""
    target_id = target_location_id.strip()
    loc_by_id, visited_ids, adj = _build_static_fast_travel_adjacency(
        world=world,
        world_snapshot=world_snapshot,
        player_state=player_state,
        char_states=char_states,
        origin_location_id=origin_location_id,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
        gm_unlocked_spatial=gm_unlocked_spatial,
    )
    if target_id not in loc_by_id:
        raise FastTravelValidationError("Destination location not found.")
    if target_id == origin_location_id:
        raise FastTravelValidationError("You are already at that location.")
    if target_id not in visited_ids:
        raise FastTravelValidationError("Destination must be visited before fast travel.")

    # Priority tuple: (quantized_weight_minutes, hop_count, tuple_of_edge_ids, current_loc_id, edge_tuple, raw_weight)
    heap: list[tuple[float, int, tuple[str, ...], str, tuple[LocationEdge, ...], float]] = [
        (0.0, 0, (), origin_location_id, (), 0.0)
    ]
    min_hops_seen: dict[str, int] = {}

    while heap:
        _, hops, edge_ids, u, edges_acc, raw_weight = heapq.heappop(heap)
        if hops >= min_hops_seen.get(u, max_hops + 1):
            continue
        min_hops_seen[u] = hops
        if u == target_id and hops > 0:
            destinations = tuple(loc_by_id[e.to_location_id] for e in edges_acc)
            total_minutes = sum(
                derive_travel_minutes(e.distance_meters, e.speed_modifier) for e in edges_acc
            )
            return FastTravelRoutePlan(
                edges=edges_acc,
                destinations=destinations,
                total_weight_minutes=raw_weight,
                total_minutes=total_minutes,
                hops=hops,
            )
        if hops >= max_hops:
            continue
        for edge in adj.get(u, ()):
            v = edge.to_location_id
            next_hops = hops + 1
            if next_hops >= min_hops_seen.get(v, max_hops + 1):
                continue
            next_weight = raw_weight + compute_edge_routing_weight(edge, 1.0)
            heapq.heappush(
                heap,
                (
                    round(next_weight, 9),
                    next_hops,
                    (*edge_ids, edge.id),
                    v,
                    (*edges_acc, edge),
                    next_weight,
                ),
            )

    if _is_reachable_unbounded(origin_id=origin_location_id, target_id=target_id, adj=adj):
        raise FastTravelValidationError(
            f"Destination exceeds the {max_hops}-hop fast travel limit."
        )
    raise FastTravelValidationError(
        "No unlocked fast-travel route reaches that destination."
    )


def find_player_party_and_companions(
    parties: Sequence[PartyRecord],
    char_states: Mapping[str, CharacterStateSnapshot],
    *,
    location_id: str,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[PartyRecord | None, list[str]]:
    player_party = next(
        (
            p
            for p in parties
            if party_contains_controlled_actor(
                p.member_ids,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
        ),
        None,
    )
    if player_party is None or player_party.location_id != location_id:
        return player_party, []
    in_transit = get_in_transit_character_ids(
        parties,
        char_states,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )
    companions = [
        mid
        for mid in player_party.member_ids
        if not is_controlled_actor(
            mid,
            active_pov_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        )
        and mid not in in_transit
        and (st := char_states.get(mid)) is not None
        and st.current_location_id == location_id
    ]
    return player_party, companions


def has_ongoing_appointment_at_location(
    *,
    location_id: str,
    parties: Sequence[PartyRecord],
    char_states: Mapping[str, CharacterStateSnapshot],
    player_party_id: str | None,
    companion_ids: set[str],
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> bool:
    for p in parties:
        if p.movement_plan is None:
            continue
        is_player_unit = p.id == player_party_id
        for appt in p.movement_plan.appointments:
            if appt.status not in ("ongoing", "ongoing_partial"):
                continue
            if appt.location_id == location_id or is_player_unit:
                return True
            if p.location_id == location_id and any(
                a.kind == "player"
                or (
                    a.kind == "character"
                    and (
                        a.id in companion_ids
                        or is_controlled_actor(
                            a.id,
                            active_pov_actor_id=player_actor_id,
                            persona_character_id=persona_character_id,
                        )
                    )
                )
                or (a.kind == "party" and a.id == player_party_id)
                for a in appt.meeting_with
            ):
                return True
    for cid, st in char_states.items():
        if st.movement_plan is None:
            continue
        for appt in st.movement_plan.appointments:
            if appt.status not in ("ongoing", "ongoing_partial"):
                continue
            if (appt.location_id == location_id and st.current_location_id == location_id) or cid in companion_ids:
                return True
            if st.current_location_id == location_id and any(
                a.kind == "player"
                or (
                    a.kind == "character"
                    and (
                        a.id in companion_ids
                        or is_controlled_actor(
                            a.id,
                            active_pov_actor_id=player_actor_id,
                            persona_character_id=persona_character_id,
                        )
                    )
                )
                for a in appt.meeting_with
            ):
                return True
    return False
