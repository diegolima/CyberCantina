"""Off-screen threshold approach routing, waiting-visitor projection, and binary-search /wait clamping."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.engine.movement.routing import (
    _override_matches,
    compute_shortest_path,
    is_edge_traversable,
)
from app.engine.world_clock import advance_world_timestamp, parse_world_timestamp
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import (
    MovementLinkOverride,
    MovementPlan,
    PartyRecord,
    is_plan_paused_in_party,
)
from app.schemas.world import LocationEdge, LocationNode

THRESHOLD_STATUS_REASON_PREFIX = "Waiting outside "


@dataclass(frozen=True)
class ThresholdVisitorInfo:
    """Summary of an NPC or NPC party currently waiting outside the player's locked room."""

    unit_kind: str
    unit_id: str
    unit_name: str
    character_ids: tuple[str, ...]
    staging_location_id: str
    staging_location_name: str
    target_location_id: str
    target_location_name: str
    purpose: str | None = None


@dataclass(frozen=True)
class WaitClampPreview:
    """Earliest arrival or threshold-knock interruption discovered during a /wait preview."""

    clamped_minutes: int
    clamped_timestamp: str | None
    notes: tuple[str, ...]
    event_kinds: tuple[str, ...]


def format_waiting_threshold_reason(goal_name: str) -> str:
    """Return canonical human-readable status_reason for a unit waiting outside a locked door."""
    return f"{THRESHOLD_STATUS_REASON_PREFIX}{goal_name} (door locked)."


def is_unit_waiting_at_threshold_for(
    plan: MovementPlan | None,
    target_location_id: str | None,
) -> bool:
    """Return True if plan is actively waiting at threshold for target_location_id."""
    if plan is None or not target_location_id:
        return False
    return (
        plan.status == "waiting_at_threshold"
        and plan.blocked_target_location_id == target_location_id
    )


def find_threshold_approach_path(
    start_location_id: str,
    goal_location_id: str,
    edges: Sequence[LocationEdge],
    *,
    known_secret_links: Sequence[MovementLinkOverride] = (),
    bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    unit_speed_modifier: float = 1.0,
) -> tuple[str, list[str], float] | None:
    """Find shortest passable path to an adjacent staging node outside a blocked final edge."""
    if not start_location_id or not goal_location_id or start_location_id == goal_location_id:
        return None

    candidate_staging_ids: list[str] = []
    seen_staging: set[str] = set()
    for edge in edges:
        if edge.to_location_id != goal_location_id:
            continue
        u = edge.from_location_id
        if not u or u == goal_location_id or u in seen_staging:
            continue
        # Never approach or leak undiscovered secret edges.
        if edge.is_secret and not _override_matches(u, goal_location_id, known_secret_links):
            continue
        if is_edge_traversable(
            edge,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
        ):
            continue
        seen_staging.add(u)
        candidate_staging_ids.append(u)

    best: tuple[float, int, str, list[str]] | None = None
    for staging_id in candidate_staging_ids:
        path_res = compute_shortest_path(
            start_location_id,
            staging_id,
            edges,
            known_secret_links=known_secret_links,
            bypass_blocked_links=bypass_blocked_links,
            unit_speed_modifier=unit_speed_modifier,
        )
        if path_res is None:
            continue
        path, travel_mins = path_res
        key = (travel_mins, len(path), staging_id)
        if best is None or key < (best[0], best[1], best[2]):
            best = (travel_mins, len(path), staging_id, path)

    if best is None:
        return None
    return best[2], best[3], best[0]


def compute_path_or_threshold_approach(
    start_location_id: str,
    goal_location_id: str,
    edges: Sequence[LocationEdge],
    *,
    known_secret_links: Sequence[MovementLinkOverride] = (),
    bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    unit_speed_modifier: float = 1.0,
) -> tuple[list[str], float, str | None] | None:
    """Return `(waypoints, minutes, staging_loc_id_if_blocked)` using normal path or final-edge threshold."""
    path_res = compute_shortest_path(
        start_location_id,
        goal_location_id,
        edges,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        unit_speed_modifier=unit_speed_modifier,
    )
    if path_res is not None:
        return path_res[0], path_res[1], None
    approach = find_threshold_approach_path(
        start_location_id,
        goal_location_id,
        edges,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        unit_speed_modifier=unit_speed_modifier,
    )
    if approach is None:
        return None
    staging_id, waypoints, travel_mins = approach
    return waypoints, travel_mins, staging_id


def resolve_threshold_arrival_at_node(
    loc: str,
    goal: str,
    edges: Sequence[LocationEdge],
    *,
    known_secret_links: Sequence[MovementLinkOverride] = (),
    bypass_blocked_links: Sequence[MovementLinkOverride] = (),
    unit_speed_modifier: float = 1.0,
    location_names: Mapping[str, str] | None = None,
) -> tuple[bool, str | None]:
    """Return `(True, status_reason)` when `loc` is an adjacent blocked staging node for `goal`."""
    if not loc or not goal or loc == goal:
        return False, None
    if compute_shortest_path(
        loc,
        goal,
        edges,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        unit_speed_modifier=unit_speed_modifier,
    ) is not None:
        return False, None
    approach = find_threshold_approach_path(
        loc,
        goal,
        edges,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        unit_speed_modifier=unit_speed_modifier,
    )
    if approach is not None and approach[0] == loc:
        goal_name = (location_names or {}).get(goal, goal)
        return True, format_waiting_threshold_reason(goal_name)
    return False, None


def _describe_threshold_purpose(
    plan: MovementPlan,
    location_names: Mapping[str, str],
    target_location_id: str,
) -> str | None:
    if plan.appointments:
        for appt in plan.appointments:
            if appt.location_id == target_location_id and appt.end_requested_at is None:
                lbl = f" ({appt.label})" if appt.label else ""
                return f"scheduled appointment at {appt.scheduled_arrival_at}{lbl}"
    if plan.routine_entries and 0 <= plan.target_index < len(plan.routine_entries):
        entry = plan.routine_entries[plan.target_index]
        if entry.location_id == target_location_id and entry.label:
            return f"routine: {entry.label}"
    target_name = location_names.get(target_location_id, target_location_id)
    return f"seeking entry to {target_name}"


def collect_waiting_threshold_visitors(
    *,
    parties: Sequence[PartyRecord] | None,
    character_states: Mapping[str, CharacterStateSnapshot] | None,
    character_names: Mapping[str, str],
    location_names: Mapping[str, str],
    active_location_id: str,
    visible_neighbor_ids: set[str] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> list[ThresholdVisitorInfo]:
    """Collect NPCs/parties currently `waiting_at_threshold` outside active_location_id."""
    if not active_location_id:
        return []
    visitors: list[ThresholdVisitorInfo] = []
    party_member_ids: set[str] = set()
    target_name = location_names.get(active_location_id, active_location_id)

    for party in parties or ():
        if party_contains_controlled_actor(
            party.member_ids,
            active_pov_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        ):
            party_member_ids.update(
                m
                for m in party.member_ids
                if not is_controlled_actor(
                    m,
                    active_pov_actor_id=player_actor_id,
                    persona_character_id=persona_character_id,
                )
            )
            continue
        party_member_ids.update(party.member_ids)
        if not is_unit_waiting_at_threshold_for(party.movement_plan, active_location_id):
            continue
        if visible_neighbor_ids is not None and party.location_id not in visible_neighbor_ids:
            continue
        assert party.movement_plan is not None
        visitors.append(
            ThresholdVisitorInfo(
                unit_kind="party",
                unit_id=party.id,
                unit_name=party.name or "NPC Group",
                character_ids=tuple(party.member_ids),
                staging_location_id=party.location_id,
                staging_location_name=location_names.get(party.location_id, party.location_id),
                target_location_id=active_location_id,
                target_location_name=target_name,
                purpose=_describe_threshold_purpose(
                    party.movement_plan, location_names, active_location_id
                ),
            )
        )

    for cid, snap in (character_states or {}).items():
        if cid in party_member_ids:
            continue
        if is_plan_paused_in_party(snap.movement_plan):
            continue
        if not is_unit_waiting_at_threshold_for(snap.movement_plan, active_location_id):
            continue
        if visible_neighbor_ids is not None and snap.current_location_id not in visible_neighbor_ids:
            continue
        assert snap.movement_plan is not None
        visitors.append(
            ThresholdVisitorInfo(
                unit_kind="solo",
                unit_id=cid,
                unit_name=character_names.get(cid, cid),
                character_ids=(cid,),
                staging_location_id=snap.current_location_id,
                staging_location_name=location_names.get(
                    snap.current_location_id, snap.current_location_id
                ),
                target_location_id=active_location_id,
                target_location_name=target_name,
                purpose=_describe_threshold_purpose(
                    snap.movement_plan, location_names, active_location_id
                ),
            )
        )

    return visitors


def _preexisting_waiting_unit_keys(
    *,
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot],
    active_location_id: str,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> set[tuple[str, str]]:
    waiting: set[tuple[str, str]] = set()
    for p in parties:
        if (
            not party_contains_controlled_actor(
                p.member_ids,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
            and is_unit_waiting_at_threshold_for(p.movement_plan, active_location_id)
        ):
            waiting.add(("party", p.id))
    for cid, st in character_states.items():
        if is_unit_waiting_at_threshold_for(st.movement_plan, active_location_id):
            waiting.add(("solo", cid))
    return waiting


def _collect_interruption_events(
    events: Sequence[Any],
    *,
    active_location_id: str,
    preexisting_waiting: set[tuple[str, str]],
    cur_clock: datetime | None,
    new_dt: datetime | None,
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot],
) -> list[Any]:
    """Filter simulated events to genuinely new arrivals/knocks targeting active_location_id."""
    hits: list[Any] = []
    appt_windows_crossed: set[tuple[str, str]] = set()
    if cur_clock is not None and new_dt is not None:
        for uk, uid in preexisting_waiting:
            plan = (
                next((p.movement_plan for p in parties if p.id == uid), None)
                if uk == "party"
                else getattr(character_states.get(uid), "movement_plan", None)
            )
            if plan is None:
                continue
            for appt in plan.appointments:
                if appt.location_id != active_location_id or appt.end_requested_at is not None:
                    continue
                sched = parse_world_timestamp(appt.scheduled_arrival_at)
                if sched is not None and cur_clock < sched <= new_dt:
                    appt_windows_crossed.add((uk, uid))

    for ev in events:
        if ev.to_location_id != active_location_id:
            continue
        if ev.kind == "arrived_at_player_location":
            hits.append(ev)
        elif ev.kind == "knocked_at_threshold":
            ukey = (ev.unit_kind, ev.unit_id)
            if ukey not in preexisting_waiting or ukey in appt_windows_crossed:
                hits.append(ev)
    return hits


def preview_wait_interruption(
    *,
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot],
    character_names: Mapping[str, str],
    edges: Sequence[LocationEdge],
    locations: Sequence[LocationNode],
    active_location_id: str,
    prev_world_timestamp: str | None,
    locked_wait_minutes: int,
    edge_block_overrides: Mapping[str, bool] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> WaitClampPreview | None:
    """Deep-copy dry run with O(log N) binary search for earliest arrival or threshold knock."""
    if locked_wait_minutes < 1 or not active_location_id:
        return None
    if not parties and not any(st.movement_plan is not None for st in character_states.values()):
        return None

    from app.engine.movement.orchestration import advance_all_offscreen_movements_with_appointments

    eff_ctrl_persona = (
        persona_character_id
        if (not player_actor_id or player_actor_id == persona_character_id)
        else None
    )
    base_parties = [p.model_copy(deep=True) for p in parties]
    base_states = {cid: st.model_copy(deep=True) for cid, st in character_states.items()}
    preexisting = _preexisting_waiting_unit_keys(
        parties=base_parties,
        character_states=base_states,
        active_location_id=active_location_id,
        player_actor_id=player_actor_id,
        persona_character_id=eff_ctrl_persona,
    )
    cur_dt = parse_world_timestamp(prev_world_timestamp)

    def _run_span(minutes: int) -> tuple[list[Any], str | None]:
        sim_parties = [p.model_copy(deep=True) for p in base_parties]
        sim_states = {cid: st.model_copy(deep=True) for cid, st in base_states.items()}
        sim_ts = (
            advance_world_timestamp(prev_world_timestamp, minutes)
            if cur_dt is not None and prev_world_timestamp
            else None
        )
        sim_dt = cur_dt + timedelta(minutes=minutes) if cur_dt is not None else None
        res = advance_all_offscreen_movements_with_appointments(
            parties=sim_parties,
            character_states=sim_states,
            character_names=character_names,
            edges=edges,
            locations=locations,
            start_player_location_id=active_location_id,
            new_player_location_id=active_location_id,
            elapsed_minutes=float(minutes),
            prev_world_timestamp=prev_world_timestamp,
            new_world_timestamp=sim_ts,
            edge_block_overrides=edge_block_overrides,
            player_actor_id=player_actor_id,
            persona_character_id=eff_ctrl_persona,
        )
        hits = _collect_interruption_events(
            res.events,
            active_location_id=active_location_id,
            preexisting_waiting=preexisting,
            cur_clock=cur_dt,
            new_dt=sim_dt,
            parties=base_parties,
            character_states=base_states,
        )
        return hits, sim_ts

    full_hits, _ = _run_span(locked_wait_minutes)
    if not full_hits:
        return None

    lo = 1
    hi = locked_wait_minutes
    best_minutes = locked_wait_minutes
    best_hits = full_hits
    best_ts: str | None = (
        advance_world_timestamp(prev_world_timestamp, locked_wait_minutes)
        if cur_dt is not None and prev_world_timestamp
        else None
    )
    while lo <= hi:
        mid = (lo + hi) // 2
        mid_hits, mid_ts = _run_span(mid)
        if mid_hits:
            best_minutes = mid
            best_hits = mid_hits
            best_ts = mid_ts
            hi = mid - 1
        else:
            lo = mid + 1

    notes = tuple(dict.fromkeys(h.note for h in best_hits if h.note))
    kinds = tuple(dict.fromkeys(h.kind for h in best_hits))
    return WaitClampPreview(
        clamped_minutes=max(1, best_minutes),
        clamped_timestamp=best_ts,
        notes=notes,
        event_kinds=kinds,
    )


def resolve_threshold_routed_target_plan(
    *,
    make_plan_fn: Any,
    base: dict[str, object],
    current_location_id: str,
    goal: str,
    eff_idx: int,
    on_scene: bool,
    depart_next_turn: bool,
    edges: Sequence[LocationEdge],
    known_secret_links: list[MovementLinkOverride],
    bypass_blocked_links: list[MovementLinkOverride],
    unit_speed_modifier: float,
    location_names: Mapping[str, str] | None = None,
    initial_linger_minutes: int = 0,
) -> MovementPlan:
    """Resolve initial Mode 1 waypoints, falling back to adjacent staging node on final blocked edge."""
    path_res = compute_path_or_threshold_approach(
        current_location_id,
        goal,
        edges,
        known_secret_links=known_secret_links,
        bypass_blocked_links=bypass_blocked_links,
        unit_speed_modifier=unit_speed_modifier,
    )
    if path_res is None:
        return make_plan_fn(
            **base,
            status="blocked",
            status_reason="No passable route to destination.",
            target_index=eff_idx,
            waypoints=[current_location_id],
        )
    waypoints, _, staging_id = path_res
    if staging_id is not None and staging_id == current_location_id:
        goal_label = (location_names or {}).get(goal, "locked room")
        return make_plan_fn(
            **base,
            status="waiting_at_threshold",
            status_reason=format_waiting_threshold_reason(goal_label),
            blocked_target_location_id=goal,
            dwell_remaining_minutes=float(max(0, initial_linger_minutes)),
            target_index=eff_idx,
            waypoints=[current_location_id],
        )
    eff_depart_next_turn = bool(
        depart_next_turn
        and on_scene
        and len(waypoints) >= 2
        and waypoints[0] == current_location_id
    )
    return make_plan_fn(
        **base,
        status="paused_on_scene" if on_scene else "moving",
        status_reason=None,
        target_index=eff_idx,
        waypoints=waypoints,
        depart_next_turn=eff_depart_next_turn,
    )
