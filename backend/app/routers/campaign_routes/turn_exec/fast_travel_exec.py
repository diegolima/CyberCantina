"""Fast-track exit & multi-hop `/travel` execution stage inside the turn pipeline."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from typing import Any
import uuid

from app.db.repos.fog_of_war import collect_ancestor_container_ids, merge_discovered_states
from app.engine.fast_travel import (
    FastTravelSimulationPlan,
    check_origin_fast_travel_readiness,
    simulate_fast_travel_turn,
    validate_multi_hop_fast_travel_request,
)
from app.engine.fast_travel_routing import (
    FastTravelValidationError,
    compute_fast_travel_shortest_path,
)
from app.engine.movement import get_in_transit_character_ids
from app.routers.campaign_routes.prose_diagnostics_routes import (
    attach_delta_prose_variety_summary,
)
from app.routers.campaign_routes.slim_context import project_turn_delta_for_slim
from app.routers.campaign_routes.turn_exec.context_helpers import build_player_state_fallback
from app.routers.campaign_routes.turn_exec.context_setup import prepare_turn_context
from app.routers.campaign_routes.turn_exec.types import TurnExecutionContext
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.character import CharacterDiscoveredState, CharacterStateSnapshot
from app.schemas.turn import TurnNodeRecord, TurnSubmitRequest
from app.schemas.world import LocationEdge, LocationNode


def _resolve_pov_player_label(ctx: TurnExecutionContext) -> str | None:
    if ctx.pov_actor_record is not None and ctx.pov_actor_record.name.strip():
        return ctx.pov_actor_record.name
    if ctx.persona_snapshot is not None and (
        not ctx.pov_actor_id or ctx.pov_actor_id == ctx.persona_character_id
    ):
        return ctx.persona_snapshot.name
    return None


def _resolve_ft_ctrl_persona(ctx: TurnExecutionContext) -> str | None:
    return (
        ctx.persona_character_id
        if (not ctx.pov_actor_id or ctx.pov_actor_id == ctx.persona_character_id)
        else None
    )


def _refresh_pov_player_state_after_hop(
    ctx: TurnExecutionContext,
    saved_turn: TurnNodeRecord,
    plan: FastTravelSimulationPlan,
) -> None:
    ctx.parent_turn = saved_turn
    ctx.current_player_state = (
        plan.updated_persona_turn_state
        if plan.updated_persona_turn_state is not None
        else build_player_state_fallback(
            ctx.repo,
            turn_id=saved_turn.id,
            parent_turn=saved_turn,
            persona_snapshot=ctx.persona_snapshot,
            pov_actor_id=ctx.pov_actor_id,
            persona_character_id=ctx.persona_character_id,
            pov_actor_record=ctx.pov_actor_record,
        )
    )
    ctx.active_location = plan.destination


def _has_co_located_companions(
    *,
    location_id: str,
    parent_turn: TurnNodeRecord,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> bool:
    parties = parent_turn.world_snapshot.parties or ()
    char_states = parent_turn.character_states or {}
    eff_ctrl_persona = (
        persona_character_id
        if (not player_actor_id or player_actor_id == persona_character_id)
        else None
    )
    player_party = next(
        (
            p
            for p in parties
            if party_contains_controlled_actor(
                p.member_ids,
                persona_character_id=eff_ctrl_persona,
                active_pov_actor_id=player_actor_id,
            )
        ),
        None,
    )
    if player_party is None or player_party.location_id != location_id:
        return False
    in_transit = get_in_transit_character_ids(
        parties,
        char_states,
        player_actor_id=player_actor_id,
        persona_character_id=eff_ctrl_persona,
    )
    return any(
        not is_controlled_actor(mid, eff_ctrl_persona, player_actor_id)
        and mid not in in_transit
        and (st := char_states.get(mid)) is not None
        and st.current_location_id == location_id
        for mid in player_party.member_ids
    )


def _format_hop_message(
    *,
    edge: LocationEdge,
    dest: LocationNode,
    has_companions: bool,
) -> str:
    pronoun = "We" if has_companions else "I"
    return f"{pronoun} head through the {edge.direction_label.lower()} into {dest.name}."


async def _commit_fast_travel_hop(
    ctx: TurnExecutionContext,
    *,
    turn_id: str,
    parent_turn_id: str,
    depth_index: int,
    user_message: str,
    plan: FastTravelSimulationPlan,
) -> TurnNodeRecord:
    locs_by_id = {loc.id: loc for loc in ctx.world.locations}
    conts_by_id = {c.id: c for c in ctx.world.containers}
    origin_id = plan.edge.from_location_id or ctx.active_location.id
    origin_anc = collect_ancestor_container_ids(origin_id, locs_by_id, conts_by_id)
    dest_anc = collect_ancestor_container_ids(plan.destination.id, locs_by_id, conts_by_id)

    extra_by_id: dict[str, CharacterStateSnapshot] = {
        st.character_id: st for st in plan.updated_character_states
    }
    in_transit_after = get_in_transit_character_ids(
        plan.world_snapshot.parties or (),
        {
            **ctx.parent_turn.character_states,
            **extra_by_id,
        },
        player_actor_id=ctx.pov_actor_id,
        persona_character_id=_resolve_ft_ctrl_persona(ctx),
    )
    dest_npc_ids = [
        cid
        for cid, st in {**ctx.parent_turn.character_states, **extra_by_id}.items()
        if cid != ctx.pov_actor_id
        and cid not in in_transit_after
        and st.current_location_id == plan.destination.id
    ]
    dest_disc = CharacterDiscoveredState(
        visited_location_ids=[plan.destination.id],
        visited_container_ids=dest_anc,
        met_character_ids=dest_npc_ids,
    )
    for cid, st in list(extra_by_id.items()):
        if cid == ctx.pov_actor_id:
            continue
        if st.current_location_id == plan.destination.id and cid not in in_transit_after:
            co_ids = [oid for oid in dest_npc_ids if oid != cid]
            if ctx.pov_actor_id:
                co_ids.append(ctx.pov_actor_id)
            extra_by_id[cid] = st.model_copy(
                update={
                    "discovered_state": merge_discovered_states(
                        st.discovered_state,
                        CharacterDiscoveredState(
                            visited_location_ids=[plan.destination.id],
                            visited_container_ids=dest_anc,
                            met_character_ids=co_ids,
                        ),
                    )
                }
            )

    if ctx.pov_actor_id:
        base_pov = extra_by_id.get(ctx.pov_actor_id) or ctx.parent_turn.character_states.get(
            ctx.pov_actor_id
        )
        if base_pov is not None:
            pov_disc = merge_discovered_states(
                ctx.pov_discovered_state or base_pov.discovered_state,
                CharacterDiscoveredState(
                    visited_location_ids=[origin_id, plan.destination.id],
                    visited_container_ids=[*origin_anc, *dest_anc],
                    met_character_ids=dest_disc.met_character_ids,
                ),
            )
            extra_by_id[ctx.pov_actor_id] = base_pov.model_copy(
                update={
                    "turn_id": turn_id,
                    "current_location_id": plan.destination.id,
                    "discovered_state": pov_disc,
                    "join_meta": (
                        base_pov.join_meta.without_pending_arrival_cue()
                        if base_pov.join_meta is not None
                        else None
                    ),
                }
            )
            ctx.pov_discovered_state = pov_disc

    saved_turn = ctx.repo.save_fast_travel_turn(
        turn_id=turn_id,
        campaign_id=ctx.campaign.id,
        parent_turn_id=parent_turn_id,
        depth_index=depth_index,
        user_message=user_message,
        pre_turn=plan.pre_turn,
        post_turn=plan.post_turn,
        world_snapshot=plan.world_snapshot,
        extra_character_states=list(extra_by_id.values()),
        updated_persona_turn_state=plan.updated_persona_turn_state,
        appointment_history_rows=plan.appointment_history_rows,
        pov_actor_id=ctx.pov_actor_id,
    )
    for cid in sorted(plan.modified_memory_char_ids):
        shards = plan.updated_raw_shards_by_char.get(cid)
        if shards is not None:
            await ctx.repo.aupdate_campaign_character_memories(
                ctx.campaign.id,
                cid,
                list(shards),
                owner_id=ctx.owner_id,
            )
    return saved_turn


def _build_terminal_fast_travel_packets(
    ctx: TurnExecutionContext,
    *,
    saved_turn: TurnNodeRecord,
    branch_turns: list[TurnNodeRecord],
) -> tuple[dict[str, Any], dict[str, Any]]:
    state_delta = ctx.repo.get_campaign_turn_delta(
        ctx.campaign.id, owner_id=ctx.owner_id
    )
    state_delta = attach_delta_prose_variety_summary(
        state_delta,
        branch_turns=[*branch_turns, state_delta.turn],
    )
    state_delta = project_turn_delta_for_slim(state_delta)
    masked_saved_turn = ctx.repo.mask_turn_node_for_player(
        ctx.campaign,
        saved_turn,
        branch_turns=[*branch_turns, saved_turn],
    )
    ctx.saved_turn = masked_saved_turn
    ctx.fast_travel_completed = True
    return (
        {"event": "turn_saved", "data": masked_saved_turn.model_dump()},
        {
            "event": "phase5_complete",
            "data": {
                "turn": state_delta.turn.model_dump(),
                "state_delta": state_delta.model_dump(),
            },
        },
    )


async def _prepare_fallthrough_context(
    ctx: TurnExecutionContext,
    *,
    hop_msg: str,
    edge: LocationEdge,
    latest_parent_id: str,
) -> AsyncIterator[dict[str, Any]]:
    ctx.locked_wait_minutes = None
    ctx.locked_wait_target_timestamp = None
    ctx.origin_location_id = None
    ctx.applied_choices = {}
    ctx.effective_prose_guidance = None
    ctx.effective_applied_prose_hints = []
    ctx.effective_narrator_directive = None
    ctx.is_search_action = False
    ctx.search_focus = None
    ctx.effective_party_action = None
    ctx.fast_travel_completed = False
    ctx.req = TurnSubmitRequest(
        user_message=hop_msg,
        parent_turn_id=latest_parent_id,
        dice_mode="auto" if (edge.is_blocked or bool(edge.obstacles)) else "disabled",
    )
    async with contextlib.aclosing(prepare_turn_context(ctx)) as prep_stream:
        async for pkt in prep_stream:
            yield pkt


async def _execute_single_edge_fast_travel(
    ctx: TurnExecutionContext,
) -> AsyncIterator[dict[str, Any]]:
    def _safe_load_char(cid: str):
        try:
            return ctx.repo.get_character(
                cid, campaign_id=ctx.campaign.id, valid_turn_ids=ctx.valid_turn_ids
            )
        except KeyError:
            return None

    turn_id = f"turn_{uuid.uuid4().hex[:10]}"
    res = simulate_fast_travel_turn(
        req=ctx.req,
        effective_prose_guidance=ctx.effective_prose_guidance,
        turn_id=turn_id,
        next_depth=ctx.next_depth,
        parent_turn=ctx.parent_turn,
        world=ctx.world,
        active_location=ctx.active_location,
        participants=ctx.participants,
        persona_snapshot=ctx.persona_snapshot,
        player_state=ctx.current_player_state,
        gm_unlocked_spatial=bool(ctx.campaign.world_settings.unlock_lore),
        has_whispers=bool(ctx.req.whispers or (ctx.decomposed_msg and ctx.decomposed_msg.whispers)),
        is_search_action=bool(ctx.req.search_action or ctx.is_search_action),
        is_narrator=bool(ctx.req.narrative_mode != "standard" or ctx.is_narrator),
        has_party_action=bool(ctx.req.party_action is not None or ctx.effective_party_action is not None),
        load_raw_shards_fn=lambda cid: ctx.repo.get_raw_campaign_character_memories(
            ctx.campaign.id, cid
        ),
        load_char_fn=_safe_load_char,
        player_actor_id=ctx.pov_actor_id,
        persona_character_id=_resolve_ft_ctrl_persona(ctx),
        player_label=_resolve_pov_player_label(ctx),
    )
    if not res.eligible or res.plan is None:
        return

    plan = res.plan
    user_message = (ctx.req.user_message or "").strip() or (
        f"I head through the {plan.edge.direction_label.lower()} into {plan.destination.name}."
    )
    saved_turn = await _commit_fast_travel_hop(
        ctx,
        turn_id=turn_id,
        parent_turn_id=ctx.parent_turn.id,
        depth_index=ctx.next_depth,
        user_message=user_message,
        plan=plan,
    )
    saved_pkt, complete_pkt = _build_terminal_fast_travel_packets(
        ctx,
        saved_turn=saved_turn,
        branch_turns=ctx.branch_turns,
    )
    yield saved_pkt
    yield complete_pkt


async def _execute_multi_hop_fast_travel(
    ctx: TurnExecutionContext,
) -> AsyncIterator[dict[str, Any]]:
    target_loc_id = validate_multi_hop_fast_travel_request(
        ctx.req,
        effective_prose_guidance=ctx.effective_prose_guidance,
        has_whispers=bool(ctx.req.whispers or (ctx.decomposed_msg and ctx.decomposed_msg.whispers)),
        is_search_action=bool(ctx.req.search_action or ctx.is_search_action),
        is_narrator=bool(ctx.req.narrative_mode != "standard" or ctx.is_narrator),
        has_party_action=bool(ctx.req.party_action is not None or ctx.effective_party_action is not None),
    )
    if ctx.current_player_state is None:
        raise FastTravelValidationError("Player state is unavailable for fast travel.")
    block_reason = check_origin_fast_travel_readiness(
        location_id=ctx.active_location.id,
        parent_turn=ctx.parent_turn,
        participants=ctx.participants,
        world_snapshot=ctx.parent_turn.world_snapshot,
        player_actor_id=ctx.pov_actor_id,
        persona_character_id=_resolve_ft_ctrl_persona(ctx),
    )
    if block_reason == "ongoing_appointment":
        raise FastTravelValidationError(
            "Cannot fast travel while an appointment is ongoing here."
        )
    if block_reason == "origin_occupied":
        raise FastTravelValidationError(
            "Cannot fast travel while characters or parties are active in this location."
        )

    route = compute_fast_travel_shortest_path(
        origin_location_id=ctx.active_location.id,
        target_location_id=target_loc_id,
        world=ctx.world,
        world_snapshot=ctx.parent_turn.world_snapshot,
        player_state=ctx.current_player_state,
        char_states=ctx.parent_turn.character_states,
        player_actor_id=ctx.pov_actor_id,
        persona_character_id=ctx.persona_character_id,
        gm_unlocked_spatial=bool(ctx.campaign.world_settings.unlock_lore),
    )

    def _safe_load_char(cid: str):
        try:
            return ctx.repo.get_character(
                cid, campaign_id=ctx.campaign.id, valid_turn_ids=ctx.valid_turn_ids
            )
        except KeyError:
            return None

    total_hops = len(route.edges)
    for idx, edge in enumerate(route.edges):
        next_dest = route.destinations[idx]
        hop_msg = _format_hop_message(
            edge=edge,
            dest=next_dest,
            has_companions=_has_co_located_companions(
                location_id=ctx.active_location.id,
                parent_turn=ctx.parent_turn,
                player_actor_id=ctx.pov_actor_id,
                persona_character_id=ctx.persona_character_id,
            ),
        )
        hop_req = TurnSubmitRequest(
            user_message=hop_msg,
            parent_turn_id=ctx.parent_turn.id,
            fast_travel_edge_id=edge.id,
            dice_mode="disabled",
        )
        turn_id = f"turn_{uuid.uuid4().hex[:10]}"
        res = simulate_fast_travel_turn(
            req=hop_req,
            effective_prose_guidance=None,
            turn_id=turn_id,
            next_depth=ctx.next_depth,
            parent_turn=ctx.parent_turn,
            world=ctx.world,
            active_location=ctx.active_location,
            participants=ctx.participants,
            persona_snapshot=ctx.persona_snapshot,
            player_state=ctx.current_player_state,
            gm_unlocked_spatial=bool(ctx.campaign.world_settings.unlock_lore),
            has_whispers=False,
            is_search_action=False,
            is_narrator=False,
            load_raw_shards_fn=lambda cid: ctx.repo.get_raw_campaign_character_memories(
                ctx.campaign.id, cid
            ),
            load_char_fn=_safe_load_char,
            player_actor_id=ctx.pov_actor_id,
            persona_character_id=ctx.persona_character_id,
        )
        if not res.eligible or res.plan is None:
            yield {
                "event": "fast_travel_fallthrough",
                "data": {
                    "user_message": hop_msg,
                    "from_location_id": ctx.active_location.id,
                    "to_location_id": next_dest.id,
                    "edge_id": edge.id,
                    "completed_hops": idx,
                },
            }
            async with contextlib.aclosing(
                _prepare_fallthrough_context(
                    ctx,
                    hop_msg=hop_msg,
                    edge=edge,
                    latest_parent_id=ctx.parent_turn.id,
                )
            ) as prep_stream:
                async for pkt in prep_stream:
                    yield pkt
            return

        plan = res.plan
        prior_branch_turns = list(ctx.branch_turns)
        saved_turn = await _commit_fast_travel_hop(
            ctx,
            turn_id=turn_id,
            parent_turn_id=ctx.parent_turn.id,
            depth_index=ctx.next_depth,
            user_message=hop_msg,
            plan=plan,
        )
        _refresh_pov_player_state_after_hop(ctx, saved_turn, plan)
        ctx.next_depth += 1
        ctx.valid_turn_ids = set(ctx.valid_turn_ids) | {saved_turn.id}
        ctx.branch_turns = [*prior_branch_turns, saved_turn]

        if idx < total_hops - 1:
            masked_hop = ctx.repo.mask_turn_node_for_player(
                ctx.campaign,
                saved_turn,
                branch_turns=ctx.branch_turns,
            )
            yield {"event": "fast_travel_hop", "data": {"turn": masked_hop.model_dump()}}
            continue

        saved_pkt, complete_pkt = _build_terminal_fast_travel_packets(
            ctx,
            saved_turn=saved_turn,
            branch_turns=prior_branch_turns,
        )
        yield saved_pkt
        yield complete_pkt
        return


async def try_execute_fast_travel_stage(
    ctx: TurnExecutionContext,
) -> AsyncIterator[dict[str, Any]]:
    """Attempt zero-LLM single-edge or multi-hop fast travel before Phase 1."""
    has_target = bool(
        ctx.req.fast_travel_target_location_id
        and ctx.req.fast_travel_target_location_id.strip()
    )
    has_edge = bool(ctx.req.fast_travel_edge_id and ctx.req.fast_travel_edge_id.strip())
    if not has_target and not has_edge:
        return

    stream = (
        _execute_multi_hop_fast_travel(ctx)
        if has_target
        else _execute_single_edge_fast_travel(ctx)
    )
    async with contextlib.aclosing(stream) as inner:
        async for pkt in inner:
            yield pkt
