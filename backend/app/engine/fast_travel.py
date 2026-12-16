"""Pure fast-track exit eligibility evaluation and deterministic in-memory simulation."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from app.engine.affective_engine import (
    ensure_snapshot_care_state,
    materialize_snapshot_with_care,
    project_care_to_minute,
)
from app.engine.appointment_outcome_effects import (
    append_missed_appointment_event_shards,
    compute_appointment_outcome_effects,
)
from app.engine.bundled_activation import (
    evaluate_bundled_character_activations,
    is_bundled_character_promoted,
)
from app.engine.fast_travel_routing import (
    FastTravelValidationError,
    find_player_party_and_companions as _find_player_party_and_companions,
    has_ongoing_appointment_at_location as _has_ongoing_appointment_at_location,
)
from app.engine.mentions import DecomposedUserMessage
from app.engine.movement import (
    AppointmentOutcome,
    advance_all_offscreen_movements_with_appointments,
    compute_non_secret_reachable_location_ids,
    finalize_requested_appointment_ends,
    get_in_transit_character_ids,
    is_world_clock_parseable,
)
from app.engine.parties import find_member_party
from app.engine.spatial_access import (
    EdgeAccessResolution,
    collect_player_party_escort_access,
    resolve_actor_edge_access,
)
from app.engine.world_clock import advance_world_timestamp
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, MemoryShard
from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    PartyEventDelta,
    PartyRecord,
    pause_plan_in_party,
)
from app.schemas.persona import PersonaRecord, PersonaTurnStateSnapshot
from app.schemas.physical import PhysicalStance, resolve_post_turn_physical_state
from app.schemas.turn import (
    FastTravelSummary,
    PostTurnStateDelta,
    PreTurnAnalysis,
    TurnNodeRecord,
    TurnSubmitRequest,
    WorldStateSnapshot,
)
from app.schemas.world import (
    LocationEdge,
    LocationNode,
    WorldRecord,
    derive_travel_minutes,
    is_edge_revealed,
    resolve_revealed_edge_pairs,
)

FastTravelAccessLiteral = Literal[
    "open",
    "branch_unlocked",
    "accessible_item",
    "accessible_clearance",
    "accessible_escort",
]


@dataclass(frozen=True)
class FastTravelSimulationPlan:
    """Complete zero-LLM fast-track turn payload ready for atomic DB persistence."""

    edge: LocationEdge
    destination: LocationNode
    elapsed_minutes: int
    prev_world_timestamp: str
    new_world_timestamp: str
    new_campaign_elapsed: int
    pre_turn: PreTurnAnalysis
    post_turn: PostTurnStateDelta
    world_snapshot: WorldStateSnapshot
    updated_character_states: list[CharacterStateSnapshot]
    updated_persona_turn_state: PersonaTurnStateSnapshot | None
    appointment_history_rows: list[dict[str, Any]]
    updated_raw_shards_by_char: dict[str, list[MemoryShard]] = field(default_factory=dict)
    modified_memory_char_ids: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class FastTravelAttemptResult:
    """Outcome of fast-track eligibility & simulation (falls back cleanly when `eligible=False`)."""

    eligible: bool
    fallback_reason: str | None = None
    plan: FastTravelSimulationPlan | None = None


@dataclass
class _SimContext:
    turn_id: str
    next_depth: int
    world: WorldRecord
    world_snapshot: WorldStateSnapshot
    active_location: LocationNode
    edge: LocationEdge
    dest: LocationNode
    resolution: EdgeAccessResolution
    elapsed_minutes: int
    prev_ts: str
    new_ts: str
    prior_elapsed: int
    new_campaign_elapsed: int
    player_party: PartyRecord | None
    companion_ids: list[str]
    companion_set: set[str]
    participants_by_id: dict[str, CharacterRecord]
    char_name_map: dict[str, str]
    parties: list[PartyRecord]
    sim_parties: list[PartyRecord]
    sim_states: dict[str, CharacterStateSnapshot]
    touched_cids: set[str]
    persona_snapshot: PersonaRecord | None
    player_state: PersonaTurnStateSnapshot
    updated_player_state: PersonaTurnStateSnapshot | None
    next_p_stance: PhysicalStance
    next_p_ctx: str
    gm_unlocked_spatial: bool
    player_actor_id: str | None = None
    persona_character_id: str | None = None
    is_persona_pov: bool = True
    player_label: str | None = None
    movement_events: list[MovementEvent] = field(default_factory=list)
    outcomes: list[AppointmentOutcome] = field(default_factory=list)

    def has_player(self, member_ids: Sequence[str]) -> bool:
        return party_contains_controlled_actor(member_ids, active_pov_actor_id=self.player_actor_id, persona_character_id=self.persona_character_id)

    def is_player(self, actor_id: str) -> bool:
        return is_controlled_actor(actor_id, active_pov_actor_id=self.player_actor_id, persona_character_id=self.persona_character_id)


def _collect_request_purity_violations(
    req: TurnSubmitRequest,
    *,
    effective_prose_guidance: str | None = None,
    has_whispers: bool | None = None,
    is_search_action: bool | None = None,
    is_narrator: bool | None = None,
    has_party_action: bool | None = None,
) -> str | None:
    if is_narrator or req.narrative_mode != "standard":
        return "Fast travel is not available in narrator modes."
    if req.override_location_id:
        return "Fast travel cannot be combined with a map location override."
    if has_whispers or req.whispers:
        return "Fast travel cannot include character whispers."
    if req.character_choices:
        return "Fast travel cannot include staged Director choices."
    if has_party_action or req.party_action is not None:
        return "Fast travel cannot be combined with party commands."
    if is_search_action or req.search_action:
        return "Fast travel cannot be combined with /search."
    if req.dice_mode == "forced":
        return "Fast travel cannot use forced dice rolls."
    if (
        effective_prose_guidance
        or (req.prose_guidance and req.prose_guidance.strip())
        or (req.narrator_directive and req.narrator_directive.strip())
    ):
        return "Fast travel cannot be combined with narrator guidance or directives."
    return None


def validate_multi_hop_fast_travel_request(
    req: TurnSubmitRequest,
    *,
    effective_prose_guidance: str | None = None,
    has_whispers: bool | None = None,
    is_search_action: bool | None = None,
    is_narrator: bool | None = None,
    has_party_action: bool | None = None,
) -> str:
    """Validate a multi-hop fast-travel request, raising FastTravelValidationError on conflicts."""
    target_id = (req.fast_travel_target_location_id or "").strip()
    if not target_id:
        raise FastTravelValidationError("Choose a destination location before traveling.")
    if req.fast_travel_edge_id and req.fast_travel_edge_id.strip():
        raise FastTravelValidationError(
            "Specify either a connected exit edge or a fast-travel destination, not both."
        )
    violation = _collect_request_purity_violations(
        req,
        effective_prose_guidance=effective_prose_guidance,
        has_whispers=has_whispers,
        is_search_action=is_search_action,
        is_narrator=is_narrator,
        has_party_action=has_party_action,
    )
    if violation is not None:
        raise FastTravelValidationError(violation)
    return target_id


def check_origin_fast_travel_readiness(
    *,
    location_id: str,
    parent_turn: TurnNodeRecord,
    participants: Sequence[CharacterRecord],
    world_snapshot: WorldStateSnapshot,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> Literal["ongoing_appointment", "origin_occupied"] | None:
    """Return block reason when origin room blocks fast travel, or None when clear."""
    base_states = dict(parent_turn.character_states or {})
    participants_by_id = {c.id: c for c in participants}
    parties = [p.model_copy() for p in (world_snapshot.parties or ())]
    eff_player_id = (player_actor_id or "").strip() or (
        getattr(parent_turn, "pov_actor_id", None) or ""
    ).strip() or None
    eff_persona_id = (persona_character_id or "").strip() or eff_player_id
    eff_ctrl_persona_id = (
        eff_persona_id
        if (not eff_player_id or (eff_persona_id is not None and eff_player_id == eff_persona_id))
        else None
    )
    player_party, companion_ids = _find_player_party_and_companions(
        parties, base_states, location_id=location_id,
        player_actor_id=eff_player_id, persona_character_id=eff_ctrl_persona_id,
    )
    companion_set = set(companion_ids)
    if _has_ongoing_appointment_at_location(
        location_id=location_id, parties=parties, char_states=base_states,
        player_party_id=player_party.id if player_party else None, companion_ids=companion_set,
        player_actor_id=eff_player_id, persona_character_id=eff_ctrl_persona_id,
    ):
        return "ongoing_appointment"
    if _room_has_awake_non_party_cast(
        location_id=location_id, participants_by_id=participants_by_id, parties=parties,
        char_states=base_states, companion_ids=companion_set, parent_turn=parent_turn,
        player_actor_id=eff_player_id, persona_character_id=eff_ctrl_persona_id,
    ):
        return "origin_occupied"
    return None


def is_fast_travel_request_eligible(
    req: TurnSubmitRequest,
    *,
    effective_prose_guidance: str | None = None,
    has_whispers: bool | None = None,
    is_search_action: bool | None = None,
    is_narrator: bool | None = None,
    has_party_action: bool | None = None,
) -> bool:
    """Return True iff the request payload has no narration/override/mechanics flags blocking fast-track."""
    if not (req.fast_travel_edge_id and req.fast_travel_edge_id.strip()):
        return False
    if req.fast_travel_target_location_id and req.fast_travel_target_location_id.strip():
        return False
    return (
        _collect_request_purity_violations(
            req,
            effective_prose_guidance=effective_prose_guidance,
            has_whispers=has_whispers,
            is_search_action=is_search_action,
            is_narrator=is_narrator,
            has_party_action=has_party_action,
        )
        is None
    )


def resolve_fast_travel_edge_and_access(
    *,
    edge_id: str,
    active_location: LocationNode,
    world: WorldRecord,
    world_snapshot: WorldStateSnapshot,
    player_state: PersonaTurnStateSnapshot,
    char_states: Mapping[str, CharacterStateSnapshot],
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
    gm_unlocked_spatial: bool = False,
) -> tuple[LocationEdge, LocationNode, EdgeAccessResolution] | tuple[None, None, str]:
    """Validate directed edge, secret reveal, visited destination, and spatial access."""
    edge = next(
        (e for e in world.edges if e.id == edge_id and e.from_location_id == active_location.id),
        None,
    )
    if edge is None:
        return None, None, "edge_not_found"

    eff_actor_id = (player_actor_id or "").strip() or (persona_character_id or "").strip()
    pov_snap = char_states.get(eff_actor_id) if eff_actor_id else None
    pov_disc = pov_snap.discovered_state if (pov_snap is not None and not gm_unlocked_spatial) else None
    revealed_ids = set(pov_disc.revealed_edge_ids if pov_disc is not None else (world_snapshot.revealed_edge_ids or ()))
    visited_ids = set(pov_disc.visited_location_ids if pov_disc is not None else (world_snapshot.visited_location_ids or ()))
    revealed_pairs = resolve_revealed_edge_pairs(world.edges, revealed_ids)
    if edge.is_secret and not is_edge_revealed(
        edge.id, edge.from_location_id, edge.to_location_id, revealed_ids, revealed_pairs
    ):
        return None, None, "secret_unrevealed"

    if edge.to_location_id not in visited_ids:
        return None, None, "destination_unvisited"

    dest = next((loc for loc in world.locations if loc.id == edge.to_location_id), None)
    if dest is None:
        return None, None, "destination_missing"

    escort_items, escort_bypass = collect_player_party_escort_access(
        world_snapshot.parties, char_states, active_location_id=active_location.id,
        player_actor_id=player_actor_id, persona_character_id=persona_character_id,
    )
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
    resolution = resolve_actor_edge_access(
        active_location.id,
        dest.id,
        base_is_blocked=edge.is_blocked,
        edge_block_overrides=world_snapshot.edge_block_overrides,
        actor_items=actor_items,
        actor_bypass_links=actor_bypass,
        escort_items=escort_items,
        escort_bypass_links=escort_bypass,
    )
    if not resolution.traversable or resolution.status == "blocked":
        return None, None, "edge_blocked"
    return edge, dest, resolution


def _project_and_relocate_companions(
    *,
    participants_by_id: Mapping[str, CharacterRecord],
    base_states: Mapping[str, CharacterStateSnapshot],
    companion_ids: list[str],
    dest_id: str,
    prior_elapsed: int,
    new_campaign_elapsed: int,
    elapsed_minutes: int,
) -> dict[str, CharacterStateSnapshot]:
    sim_states: dict[str, CharacterStateSnapshot] = {
        cid: st.model_copy() for cid, st in base_states.items()
    }
    comp_set = set(companion_ids)
    for cid in companion_ids:
        st = sim_states.get(cid)
        if st is None:
            continue
        next_st, next_ctx, _ = resolve_post_turn_physical_state(
            st.physical_stance, st.physical_context, st.physical_stance, st.physical_context,
            location_changed=True, time_elapsed_minutes=elapsed_minutes,
        )
        updated = st.model_copy(
            update={
                "current_location_id": dest_id,
                "physical_stance": next_st,
                "physical_context": next_ctx,
                "join_meta": st.join_meta.without_pending_arrival_cue() if st.join_meta else None,
            }
        )
        ch = participants_by_id.get(cid)
        if ch is not None:
            care = ensure_snapshot_care_state(updated, ch.baseline_psyche, elapsed_minutes=prior_elapsed)
            proj = project_care_to_minute(
                care, target_elapsed_minutes=new_campaign_elapsed, psyche=ch.baseline_psyche
            )
            updated = materialize_snapshot_with_care(updated, proj)
        sim_states[cid] = updated

    for cid, st in list(sim_states.items()):
        if cid in comp_set or st.care_state is None:
            continue
        ch = participants_by_id.get(cid)
        if ch is not None and st.care_state.state_elapsed_minutes < new_campaign_elapsed:
            proj = project_care_to_minute(
                st.care_state, target_elapsed_minutes=new_campaign_elapsed, psyche=ch.baseline_psyche
            )
            sim_states[cid] = materialize_snapshot_with_care(st, proj)
    return sim_states


def _sync_tick_character_states(
    sc: _SimContext,
    moved_char_locations: Mapping[str, str],
    tick_char_plans: Mapping[str, MovementPlan | None],
) -> set[str]:
    touched: set[str] = set()
    for cid in set(moved_char_locations.keys()) | set(tick_char_plans.keys()):
        st = sc.sim_states.get(cid)
        if st is None:
            continue
        next_loc = moved_char_locations.get(cid, st.current_location_id)
        next_plan = tick_char_plans.get(cid, st.movement_plan)
        next_st, next_ctx, _ = resolve_post_turn_physical_state(
            st.physical_stance, st.physical_context, st.physical_stance, st.physical_context,
            location_changed=(next_loc != st.current_location_id),
            time_elapsed_minutes=sc.elapsed_minutes,
        )
        updated = st.model_copy(
            update={
                "current_location_id": next_loc,
                "movement_plan": next_plan,
                "physical_stance": next_st,
                "physical_context": next_ctx,
                "join_meta": st.join_meta.without_pending_arrival_cue() if st.join_meta else None,
            }
        )
        ch = sc.participants_by_id.get(cid)
        if ch is not None:
            care = ensure_snapshot_care_state(updated, ch.baseline_psyche, elapsed_minutes=sc.prior_elapsed)
            proj = project_care_to_minute(
                care, target_elapsed_minutes=sc.new_campaign_elapsed, psyche=ch.baseline_psyche
            )
            updated = materialize_snapshot_with_care(updated, proj)
        sc.sim_states[cid] = updated
        touched.add(cid)
    return touched


def _finalize_fast_travel_ends(sc: _SimContext) -> set[str]:
    touched: set[str] = set()
    if not is_world_clock_parseable(sc.new_ts):
        return touched
    has_end_req = any(
        p.movement_plan is not None
        and any(a.end_requested_at is not None for a in p.movement_plan.appointments)
        for p in sc.sim_parties
        if not sc.has_player(p.member_ids)
    ) or any(
        st.movement_plan is not None
        and any(a.end_requested_at is not None for a in st.movement_plan.appointments)
        for st in sc.sim_states.values()
    )
    if not has_end_req:
        return touched
    end_res = finalize_requested_appointment_ends(
        parties=sc.sim_parties,
        char_plans={cid: st.movement_plan for cid, st in sc.sim_states.items()},
        char_locations={cid: st.current_location_id for cid, st in sc.sim_states.items()},
        character_names=sc.char_name_map,
        player_location_id=sc.dest.id,
        player_follower_char_ids=sc.companion_set,
        active_character_ids=set(sc.sim_states.keys()),
        valid_location_ids={loc.id for loc in sc.world.locations},
        location_names={loc.id: loc.name for loc in sc.world.locations},
        world_timestamp=sc.new_ts,
        player_actor_id=sc.player_actor_id,
        persona_character_id=sc.persona_character_id,
    )
    sc.sim_parties = list(end_res.parties)
    for cid, next_plan in end_res.char_plans.items():
        cur_st = sc.sim_states.get(cid)
        if cur_st is not None and next_plan != cur_st.movement_plan:
            sc.sim_states[cid] = cur_st.model_copy(update={"movement_plan": next_plan})
            touched.add(cid)
    sc.movement_events.extend(end_res.events)
    sc.outcomes.extend(end_res.outcomes)
    return touched


def _build_fast_travel_plan(
    sc: _SimContext,
    *,
    load_raw_shards_fn: Callable[[str], Sequence[MemoryShard]] | None,
    load_char_fn: Callable[[str], CharacterRecord | None] | None,
) -> FastTravelAttemptResult:
    revealed_ids = set(sc.world_snapshot.revealed_edge_ids or ())
    revealed_pairs = resolve_revealed_edge_pairs(sc.world.edges, revealed_ids)
    start_loc_id = next(
        (loc.id for loc in sc.world.locations if loc.is_starting_location),
        sc.world.locations[0].id if sc.world.locations else sc.dest.id,
    )
    non_secret_ids = compute_non_secret_reachable_location_ids(
        sc.world.locations, sc.world.edges, start_location_id=start_loc_id,
        revealed_edge_ids=revealed_ids, revealed_edge_pairs=revealed_pairs,
        visited_location_ids=sc.world_snapshot.visited_location_ids or (),
        current_location_id=sc.dest.id,
    )
    loc_name_map = {loc.id: loc.name for loc in sc.world.locations}
    parties_by_id = {p.id: p for p in (*sc.parties, *sc.sim_parties)}
    effects = compute_appointment_outcome_effects(
        sc.outcomes,
        turn_id=sc.turn_id,
        turn_depth_index=sc.next_depth,
        prior_elapsed=sc.prior_elapsed,
        new_campaign_elapsed=sc.new_campaign_elapsed,
        parties_by_id=parties_by_id,
        chars_by_id=sc.participants_by_id,
        char_name_map=sc.char_name_map,
        base_states_by_char=sc.sim_states,
        loc_name_map=loc_name_map,
        non_secret_reachable_ids=non_secret_ids,
        gm_unlocked_spatial=sc.gm_unlocked_spatial,
        player_label=(
            sc.player_label
            or (sc.char_name_map.get(sc.player_actor_id) if sc.player_actor_id else None)
            or (sc.persona_snapshot.name if sc.is_persona_pov and sc.persona_snapshot else None)
            or "the player"
        ),
        player_party_ids={sc.player_party.id} if sc.player_party is not None else set(),
        player_companion_ids=sc.companion_set,
        load_raw_shards_fn=load_raw_shards_fn, load_char_fn=load_char_fn,
        player_actor_id=sc.player_actor_id, persona_character_id=sc.persona_character_id,
    )
    for cid, upd_snap in effects.updated_states_by_char.items():
        sc.sim_states[cid] = upd_snap
        sc.touched_cids.add(cid)

    stood_up_skip = {
        (o.unit_kind, o.unit_id, o.appointment.location_id)
        for o in sc.outcomes if o.subtype == "missed_stood_up"
    }
    append_missed_appointment_event_shards(
        sc.movement_events,
        turn_id=sc.turn_id, turn_depth_index=sc.next_depth,
        parties_by_id=parties_by_id, loc_name_map=loc_name_map,
        non_secret_reachable_ids=non_secret_ids, gm_unlocked_spatial=sc.gm_unlocked_spatial,
        stood_up_skip_keys=stood_up_skip, raw_shards_by_char=effects.raw_shards_by_char,
        modified_char_ids=effects.modified_memory_char_ids, load_raw_shards_fn=load_raw_shards_fn,
        player_actor_id=sc.player_actor_id, persona_character_id=sc.persona_character_id,
    )
    for cid in sc.touched_cids:
        cur_snap = sc.sim_states.get(cid)
        if cur_snap is None:
            continue
        c_party = find_member_party(sc.sim_parties, cid)
        plan = cur_snap.movement_plan
        if c_party is not None and plan is not None:
            p_status: Literal["paused_in_player_party", "paused_in_npc_party"] = (
                "paused_in_player_party" if sc.has_player(c_party.member_ids) else "paused_in_npc_party"
            )
            plan = pause_plan_in_party(plan, p_status)
        sc.sim_states[cid] = cur_snap.model_copy(update={"turn_id": sc.turn_id, "movement_plan": plan})

    access_literal: FastTravelAccessLiteral = (
        sc.resolution.status if sc.resolution.status != "blocked" else "open"
    )
    ft_summary = FastTravelSummary(
        from_location_id=sc.active_location.id, from_location_name=sc.active_location.name,
        to_location_id=sc.dest.id, to_location_name=sc.dest.name,
        edge_id=sc.edge.id, direction_label=sc.edge.direction_label,
        compass_direction=sc.edge.compass_direction, elapsed_minutes=sc.elapsed_minutes,
        prev_world_timestamp=sc.prev_ts, new_world_timestamp=sc.new_ts,
        access_status=access_literal, via_item_name=sc.resolution.via_item_name,
        companion_ids=sc.companion_ids,
        companion_names=[sc.char_name_map.get(cid, cid) for cid in sc.companion_ids],
        missed_appointment_notes=effects.player_missed_notes,
    )
    pre_turn = PreTurnAnalysis(
        user_sentiment="neutral, transitional",
        subtext_interpretation=f"Fast-track movement to {sc.dest.name}",
        mentioned_entities=[sc.active_location.name, sc.dest.name],
        spatial_intent="move_known",
        target_location_hint=sc.dest.name,
        active_speaker_id="__fast_travel__",
        speaker_order=[],
        dice_mode="disabled",
    )
    post_turn = PostTurnStateDelta(
        elapsed_minutes=sc.elapsed_minutes, new_world_timestamp=sc.new_ts,
        transition_type="move_existing", target_location_id=sc.dest.id,
        party_event_delta=PartyEventDelta(movement_events=sc.movement_events) if sc.movement_events else None,
        player_physical_stance=sc.next_p_stance, player_physical_context=sc.next_p_ctx,
        previous_player_physical_stance=sc.player_state.physical_stance,
        previous_player_physical_context=sc.player_state.physical_context,
        fast_travel=ft_summary,
    )
    next_world_snap = sc.world_snapshot.model_copy(
        update={
            "turn_id": sc.turn_id, "world_timestamp": sc.new_ts,
            "active_location_id": sc.dest.id, "scene_flags": [f"At {sc.dest.name}"],
            "campaign_elapsed_minutes": sc.new_campaign_elapsed, "parties": sc.sim_parties,
            "met_character_ids": list(sc.world_snapshot.met_character_ids or ()),
        }
    )
    return FastTravelAttemptResult(
        eligible=True,
        plan=FastTravelSimulationPlan(
            edge=sc.edge, destination=sc.dest, elapsed_minutes=sc.elapsed_minutes,
            prev_world_timestamp=sc.prev_ts, new_world_timestamp=sc.new_ts,
            new_campaign_elapsed=sc.new_campaign_elapsed,
            pre_turn=pre_turn, post_turn=post_turn, world_snapshot=next_world_snap,
            updated_character_states=[
                sc.sim_states[cid] for cid in sorted(sc.touched_cids) if cid in sc.sim_states
            ],
            updated_persona_turn_state=sc.updated_player_state,
            appointment_history_rows=effects.history_rows,
            updated_raw_shards_by_char=effects.raw_shards_by_char,
            modified_memory_char_ids=effects.modified_memory_char_ids,
        ),
    )


def simulate_fast_travel_turn(
    *,
    req: TurnSubmitRequest,
    effective_prose_guidance: str | None,
    turn_id: str,
    next_depth: int,
    parent_turn: TurnNodeRecord,
    world: WorldRecord,
    active_location: LocationNode,
    participants: Sequence[CharacterRecord],
    persona_snapshot: PersonaRecord | None,
    player_state: PersonaTurnStateSnapshot,
    gm_unlocked_spatial: bool,
    has_whispers: bool | None = None,
    is_search_action: bool | None = None,
    is_narrator: bool | None = None,
    has_party_action: bool | None = None,
    load_raw_shards_fn: Callable[[str], Sequence[MemoryShard]] | None = None,
    load_char_fn: Callable[[str], CharacterRecord | None] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
    player_label: str | None = None,
) -> FastTravelAttemptResult:
    """Evaluate fast-track eligibility and simulate full deterministic state purely in memory."""
    if not is_fast_travel_request_eligible(
        req,
        effective_prose_guidance=effective_prose_guidance,
        has_whispers=has_whispers,
        is_search_action=is_search_action,
        is_narrator=is_narrator,
        has_party_action=has_party_action,
    ):
        return FastTravelAttemptResult(eligible=False, fallback_reason="request_ineligible")

    world_snapshot = parent_turn.world_snapshot
    base_states = dict(parent_turn.character_states or {})
    participants_by_id = {c.id: c for c in participants}
    parties = [p.model_copy() for p in (world_snapshot.parties or ())]
    eff_player_id = (player_actor_id or "").strip() or (
        getattr(parent_turn, "pov_actor_id", None) or ""
    ).strip() or None
    eff_persona_id = (persona_character_id or "").strip() or eff_player_id
    is_persona_pov = not eff_player_id or (
        eff_persona_id is not None and eff_player_id == eff_persona_id
    )
    eff_ctrl_persona_id = eff_persona_id if is_persona_pov else None

    resolved = resolve_fast_travel_edge_and_access(
        edge_id=(req.fast_travel_edge_id or "").strip(), active_location=active_location, world=world,
        world_snapshot=world_snapshot, player_state=player_state, char_states=base_states,
        player_actor_id=eff_player_id, persona_character_id=eff_ctrl_persona_id, gm_unlocked_spatial=gm_unlocked_spatial,
    )
    if resolved[0] is None or resolved[1] is None or not isinstance(resolved[2], EdgeAccessResolution):
        return FastTravelAttemptResult(eligible=False, fallback_reason=str(resolved[2]))
    edge, dest, resolution = resolved

    player_party, companion_ids = _find_player_party_and_companions(
        parties, base_states, location_id=active_location.id,
        player_actor_id=eff_player_id, persona_character_id=eff_ctrl_persona_id,
    )
    companion_set = set(companion_ids)
    if _has_ongoing_appointment_at_location(
        location_id=active_location.id, parties=parties, char_states=base_states,
        player_party_id=player_party.id if player_party else None, companion_ids=companion_set,
        player_actor_id=eff_player_id, persona_character_id=eff_ctrl_persona_id,
    ):
        return FastTravelAttemptResult(eligible=False, fallback_reason="ongoing_appointment")
    if _room_has_awake_non_party_cast(
        location_id=active_location.id, participants_by_id=participants_by_id, parties=parties,
        char_states=base_states, companion_ids=companion_set, parent_turn=parent_turn,
        player_actor_id=eff_player_id, persona_character_id=eff_ctrl_persona_id,
    ):
        return FastTravelAttemptResult(eligible=False, fallback_reason="origin_occupied")

    elapsed_minutes = derive_travel_minutes(edge.distance_meters, edge.speed_modifier)
    prev_ts = world_snapshot.world_timestamp
    new_ts = advance_world_timestamp(prev_ts, elapsed_minutes)
    prior_elapsed = int(world_snapshot.campaign_elapsed_minutes or 0)
    new_campaign_elapsed = prior_elapsed + elapsed_minutes
    sim_parties = [p.model_copy(update={"location_id": dest.id}) if (player_party and p.id == player_party.id) else p for p in parties]
    sim_states = _project_and_relocate_companions(
        participants_by_id=participants_by_id, base_states=base_states, companion_ids=companion_ids,
        dest_id=dest.id, prior_elapsed=prior_elapsed, new_campaign_elapsed=new_campaign_elapsed, elapsed_minutes=elapsed_minutes,
    )
    next_p_stance, next_p_ctx, _ = resolve_post_turn_physical_state(
        player_state.physical_stance, player_state.physical_context,
        player_state.physical_stance, player_state.physical_context,
        location_changed=True, time_elapsed_minutes=elapsed_minutes,
    )
    touched_cids = set(companion_ids)
    updated_player_state = _apply_pov_fast_travel_state(
        is_persona_pov=is_persona_pov, player_state=player_state, turn_id=turn_id, dest_id=dest.id,
        next_p_stance=next_p_stance, next_p_ctx=next_p_ctx, eff_player_id=eff_player_id,
        base_states=base_states, sim_states=sim_states, touched_cids=touched_cids,
    )
    sc = _SimContext(
        turn_id=turn_id, next_depth=next_depth, world=world, world_snapshot=world_snapshot,
        active_location=active_location, edge=edge, dest=dest, resolution=resolution,
        elapsed_minutes=elapsed_minutes, prev_ts=prev_ts, new_ts=new_ts,
        prior_elapsed=prior_elapsed, new_campaign_elapsed=new_campaign_elapsed,
        player_party=player_party, companion_ids=companion_ids, companion_set=companion_set,
        participants_by_id=participants_by_id, char_name_map={c.id: c.name for c in participants},
        parties=parties, sim_parties=sim_parties, sim_states=sim_states, touched_cids=touched_cids,
        persona_snapshot=persona_snapshot, player_state=player_state, updated_player_state=updated_player_state,
        next_p_stance=next_p_stance, next_p_ctx=next_p_ctx, gm_unlocked_spatial=gm_unlocked_spatial,
        player_actor_id=eff_player_id, persona_character_id=eff_ctrl_persona_id,
        is_persona_pov=is_persona_pov, player_label=player_label,
    )
    adv_res = advance_all_offscreen_movements_with_appointments(
        parties=sc.sim_parties, character_states=sc.sim_states, character_names=sc.char_name_map,
        edges=world.edges, locations=world.locations, start_player_location_id=active_location.id,
        new_player_location_id=dest.id, elapsed_minutes=elapsed_minutes,
        skip_party_ids={player_party.id} if player_party else (), skip_character_ids=companion_set,
        prev_world_timestamp=prev_ts, new_world_timestamp=new_ts,
        start_char_locations={cid: st.current_location_id for cid, st in base_states.items()},
        player_follower_char_ids=companion_set, active_character_ids=set(sc.sim_states.keys()),
        edge_block_overrides=world_snapshot.edge_block_overrides,
        player_actor_id=eff_player_id, persona_character_id=eff_ctrl_persona_id,
    )
    sc.sim_parties = list(adv_res.parties)
    sc.movement_events.extend(adv_res.events)
    sc.outcomes.extend(adv_res.appointment_outcomes)
    sc.touched_cids |= _sync_tick_character_states(sc, adv_res.moved_char_locations, adv_res.char_plans)
    sc.touched_cids |= _finalize_fast_travel_ends(sc)
    if any(ev.kind == "arrived_at_player_location" and ev.to_location_id == dest.id for ev in sc.movement_events):
        return FastTravelAttemptResult(eligible=False, fallback_reason="destination_arrival")
    if _has_ongoing_appointment_at_location(
        location_id=dest.id, parties=sc.sim_parties, char_states=sc.sim_states,
        player_party_id=player_party.id if player_party else None, companion_ids=companion_set,
        player_actor_id=eff_player_id, persona_character_id=eff_ctrl_persona_id,
    ):
        return FastTravelAttemptResult(eligible=False, fallback_reason="destination_appointment")
    if _room_has_awake_non_party_cast(
        location_id=dest.id, participants_by_id=participants_by_id, parties=sc.sim_parties,
        char_states=sc.sim_states, companion_ids=companion_set, parent_turn=None,
        player_actor_id=eff_player_id, persona_character_id=eff_ctrl_persona_id,
    ):
        return FastTravelAttemptResult(eligible=False, fallback_reason="destination_occupied")
    return _build_fast_travel_plan(sc, load_raw_shards_fn=load_raw_shards_fn, load_char_fn=load_char_fn)


def _apply_pov_fast_travel_state(
    *, is_persona_pov: bool, player_state: PersonaTurnStateSnapshot, turn_id: str, dest_id: str,
    next_p_stance: PhysicalStance, next_p_ctx: str, eff_player_id: str | None,
    base_states: Mapping[str, CharacterStateSnapshot], sim_states: dict[str, CharacterStateSnapshot],
    touched_cids: set[str],
) -> PersonaTurnStateSnapshot | None:
    if is_persona_pov:
        return player_state.model_copy(update={"turn_id": turn_id, "physical_stance": next_p_stance, "physical_context": next_p_ctx})
    if eff_player_id and eff_player_id in base_states:
        sim_states[eff_player_id] = base_states[eff_player_id].model_copy(
            update={"turn_id": turn_id, "current_location_id": dest_id, "physical_stance": next_p_stance, "physical_context": next_p_ctx}
        )
        touched_cids.add(eff_player_id)
    return None


def _room_has_awake_non_party_cast(
    *, location_id: str, participants_by_id: Mapping[str, CharacterRecord], parties: Sequence[PartyRecord],
    char_states: Mapping[str, CharacterStateSnapshot], companion_ids: set[str], parent_turn: TurnNodeRecord | None,
    player_actor_id: str | None = None, persona_character_id: str | None = None,
) -> bool:
    in_transit = get_in_transit_character_ids(parties, char_states, player_actor_id=player_actor_id, persona_character_id=persona_character_id)
    for p in parties:
        if party_contains_controlled_actor(p.member_ids, persona_character_id=persona_character_id, active_pov_actor_id=player_actor_id):
            continue
        if p.location_id == location_id and not (p.movement_plan and p.movement_plan.in_transit):
            return True
    room_chars = [
        participants_by_id[cid] for cid, st in char_states.items()
        if cid not in in_transit and not is_controlled_actor(cid, persona_character_id, player_actor_id)
        and st.current_location_id == location_id and cid in participants_by_id
    ]
    non_companions = [c for c in room_chars if c.id not in companion_ids]
    if not non_companions:
        return False
    act = evaluate_bundled_character_activations(
        present_characters=room_chars, decomposed_message=DecomposedUserMessage(raw_message="", public_text=""), parent_turn=parent_turn,
    )
    awake_ids = {c.id for c in act.awake_characters}
    return any(ch.id in awake_ids or is_bundled_character_promoted(ch.id, parties, char_states) for ch in non_companions)
