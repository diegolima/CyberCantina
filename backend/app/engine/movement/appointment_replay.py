"""Pass-2 trace assembly, bounded RELEASE replay, and post-Pass-2 on-scene unpausing."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Literal

from app.engine.movement.advancement import advance_movement_plan
from app.engine.movement.appointment_lifecycle import (
    ReleaseRequest,
    has_live_ongoing_appointment,
)
from app.engine.movement.appointment_trace import (
    TraceSegment,
    TraceSink,
    build_constant_trace,
)
from app.engine.spatial_access import resolve_unit_traversable_edges
from app.engine.world_clock import format_world_timestamp
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    PartyRecord,
    is_plan_paused_in_party,
)
from app.schemas.world import LocationEdge


def build_untouched_unit_traces(
    *,
    trace_sinks: Mapping[tuple[Literal["party", "solo"], str], TraceSink],
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot],
    start_char_locations: Mapping[str, str] | None,
    prev_dt: datetime,
    new_dt: datetime,
) -> dict[tuple[Literal["party", "solo"], str], Sequence[TraceSegment]]:
    """Convert recorded TraceSinks plus untouched start-location spans into unit trace maps."""
    unit_traces: dict[tuple[Literal["party", "solo"], str], Sequence[TraceSegment]] = {}
    start_locs_map = start_char_locations or {}
    parties_start_locs = {p.id: p.location_id for p in parties}
    for key, sink in trace_sinks.items():
        if sink.segments:
            unit_traces[key] = sink.segments
        elif key[0] == "party":
            unit_traces[key] = build_constant_trace(
                parties_start_locs.get(key[1]), prev_dt, new_dt, travel_group=f"party:{key[1]}"
            )
        else:
            cid = key[1]
            snap = character_states.get(cid)
            s_loc = start_locs_map.get(cid, snap.current_location_id if snap else None)
            unit_traces[key] = build_constant_trace(s_loc, prev_dt, new_dt, travel_group=f"solo:{cid}")
    return unit_traces


def replay_released_units(
    *,
    requests: Sequence[ReleaseRequest],
    parties: list[PartyRecord],
    char_plans: dict[str, MovementPlan | None],
    character_states: Mapping[str, CharacterStateSnapshot],
    character_names: Mapping[str, str],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    new_player_location_id: str | None,
    new_dt: datetime,
    new_world_timestamp: str | None,
    moved_char_locations: dict[str, str],
    all_events: list[MovementEvent],
    edge_block_overrides: Mapping[str, bool] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> None:
    """Replay Pass 1 (at most once per unit) from release_dt -> new_dt for early-ended appointments."""
    seen: set[tuple[Literal["party", "solo"], str]] = set()
    parties_idx = {p.id: i for i, p in enumerate(parties)}
    for req in requests:
        key = (req.unit_kind, req.unit_id)
        if key in seen or req.release_dt >= new_dt:
            continue
        seen.add(key)
        if new_player_location_id and req.release_location_id == new_player_location_id:
            continue
        rem_mins = max(0.0, (new_dt - req.release_dt).total_seconds() / 60.0)
        rel_ts = format_world_timestamp(req.release_dt)
        if req.unit_kind == "party":
            idx = parties_idx.get(req.unit_id)
            if idx is None:
                continue
            p = parties[idx]
            if p.movement_plan is None or is_plan_paused_in_party(p.movement_plan):
                continue
            seed = p.movement_plan.model_copy(
                update={
                    "status": "dwelling",
                    "status_reason": None,
                    "in_transit": False,
                    "leg_elapsed_minutes": 0.0,
                    "waypoints": [req.release_location_id],
                }
            )
            unit_edges = resolve_unit_traversable_edges(
                edges,
                edge_block_overrides=edge_block_overrides,
                member_states=[
                    character_states[m]
                    for m in p.member_ids
                    if not is_controlled_actor(
                        m,
                        active_pov_actor_id=player_actor_id,
                        persona_character_id=persona_character_id,
                    )
                    and m in character_states
                ],
            )
            loc, rep_plan, evs = advance_movement_plan(
                unit_kind="party",
                unit_id=p.id,
                unit_name=p.name or "NPC Group",
                party_id=p.id,
                character_id=None,
                current_location_id=req.release_location_id,
                plan=seed,
                edges=unit_edges,
                valid_location_ids=valid_location_ids,
                location_names=location_names,
                elapsed_minutes=rem_mins,
                start_player_location_id=None,
                new_player_location_id=new_player_location_id,
                prev_world_timestamp=rel_ts,
                new_world_timestamp=new_world_timestamp,
                defer_lifecycle_to_pass2=True,
            )
            parties[idx] = p.model_copy(update={"location_id": loc, "movement_plan": rep_plan})
            for mid in p.member_ids:
                if not is_controlled_actor(
                    mid,
                    active_pov_actor_id=player_actor_id,
                    persona_character_id=persona_character_id,
                ):
                    moved_char_locations[mid] = loc
            all_events.extend(evs)
            continue

        snap = character_states.get(req.unit_id)
        cur_plan = char_plans.get(req.unit_id)
        if snap is None or cur_plan is None or is_plan_paused_in_party(cur_plan):
            continue
        seed = cur_plan.model_copy(
            update={
                "status": "dwelling",
                "status_reason": None,
                "in_transit": False,
                "leg_elapsed_minutes": 0.0,
                "waypoints": [req.release_location_id],
            }
        )
        unit_edges = resolve_unit_traversable_edges(
            edges,
            edge_block_overrides=edge_block_overrides,
            member_states=[snap],
        )
        loc, rep_plan, evs = advance_movement_plan(
            unit_kind="solo",
            unit_id=req.unit_id,
            unit_name=character_names.get(req.unit_id, req.unit_id),
            party_id=None,
            character_id=req.unit_id,
            current_location_id=req.release_location_id,
            plan=seed,
            edges=unit_edges,
            valid_location_ids=valid_location_ids,
            location_names=location_names,
            elapsed_minutes=rem_mins,
            start_player_location_id=None,
            new_player_location_id=new_player_location_id,
            prev_world_timestamp=rel_ts,
            new_world_timestamp=new_world_timestamp,
            defer_lifecycle_to_pass2=True,
        )
        char_plans[req.unit_id] = rep_plan
        if loc != snap.current_location_id:
            moved_char_locations[req.unit_id] = loc
        all_events.extend(evs)


def apply_post_pass2_unpause(
    *,
    parties: list[PartyRecord],
    char_plans: dict[str, MovementPlan | None],
    character_states: Mapping[str, CharacterStateSnapshot],
    moved_char_locations: Mapping[str, str],
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    new_player_location_id: str | None,
    new_world_timestamp: str | None,
    unpause_fn: Callable[..., MovementPlan | None],
    edge_block_overrides: Mapping[str, bool] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> None:
    """Unpause paused_on_scene units after Pass 2 unless an appointment is ongoing*."""
    for idx, p in enumerate(parties):
        if (
            party_contains_controlled_actor(
                p.member_ids,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
            or p.movement_plan is None
        ):
            continue
        if has_live_ongoing_appointment(p.movement_plan):
            continue
        unit_edges = resolve_unit_traversable_edges(
            edges,
            edge_block_overrides=edge_block_overrides,
            member_states=[
                character_states[m]
                for m in p.member_ids
                if not is_controlled_actor(
                    m,
                    active_pov_actor_id=player_actor_id,
                    persona_character_id=persona_character_id,
                )
                and m in character_states
            ],
        )
        unpaused = unpause_fn(
            p.movement_plan,
            p.location_id,
            edges=unit_edges,
            valid_location_ids=valid_location_ids,
            new_player_location_id=new_player_location_id,
            new_world_timestamp=new_world_timestamp,
        )
        if unpaused != p.movement_plan:
            parties[idx] = p.model_copy(update={"movement_plan": unpaused})

    for cid, snap in character_states.items():
        cur_plan = char_plans.get(cid)
        if cur_plan is None or is_plan_paused_in_party(cur_plan) or has_live_ongoing_appointment(cur_plan):
            continue
        loc = moved_char_locations.get(cid, snap.current_location_id)
        unit_edges = resolve_unit_traversable_edges(
            edges,
            edge_block_overrides=edge_block_overrides,
            member_states=[snap],
        )
        char_plans[cid] = unpause_fn(
            cur_plan,
            loc,
            edges=unit_edges,
            valid_location_ids=valid_location_ids,
            new_player_location_id=new_player_location_id,
            new_world_timestamp=new_world_timestamp,
        )
