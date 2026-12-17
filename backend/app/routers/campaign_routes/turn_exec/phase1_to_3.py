"""Campaign turn execution Phases 1-3: routing, pre-analysis, discovery, RAG context, and cognition."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import time
from collections.abc import AsyncIterator
from typing import Any

from app.config import settings
from app.db.repos.turns import resolve_effective_location_props
from app.engine.bundled_activation import evaluate_bundled_character_activations
from app.engine.llm_client import ContentFilterBlockedError
from app.engine.model_router import (
    ResolvedRouteExecution,
    build_primary_execution,
    build_recent_turns_excerpt,
    build_rule_execution,
    classify_routing_standalone,
    finalize_classification_or_sticky,
    find_rule_by_id,
    get_llm_scorable_rules,
    match_fast_trigger,
    profiles_match,
    resolve_fallback_rule,
    resolve_sticky_carryover,
)
from app.engine.phase1_pre import run_phase1_pre_analysis, select_prioritized_known_entities
from app.engine.phase2_context import (
    merge_zone4_recalled_items,
    resolve_actor_context_ceiling,
    resolve_character_previous_state,
    resolve_effective_recall_prose_budget,
    resolve_phase2_turn_context,
    select_newly_discovered_hidden_props,
    select_newly_discovered_secret_edges,
)
from app.engine.phase3_cognition import run_phase3_multi_cognition
from app.engine.prop_spawn import generate_crit_auto_spawn_prop, is_crit_auto_spawn_eligible
from app.engine.spatial_geometry import select_candidate_known_locations
from app.routers.campaign_routes.turn_exec.context_helpers import (
    apply_post_phase1_threshold_resolution,
    build_narrator_pre_turn as _build_narrator_pre_turn,
    build_phase1_kwargs as _build_phase1_kwargs,
)
from app.routers.campaign_routes.turn_exec.types import (
    TurnExecutionContext,
    _PhaseQueueItem,
    _StreamDoneSentinel,
    _StreamErrorItem,
    _StreamPacketItem,
    resolve_turn_attr,
)
from app.schemas.character import CognitionBlock
from app.schemas.turn import (
    Phase3ProgressEvent,
    PreTurnAnalysis,
    SpawnedLocationProp,
)
from app.schemas.world import LocationProp
from app.services.prose_diagnostics_scoping import filter_auto_hints_for_resolved_turn


async def _resolve_classifier_or_fallback(
    ctx: TurnExecutionContext,
    scorable_rules: list[Any],
) -> ResolvedRouteExecution | None:
    routing_config = ctx.routing_config
    classifier_prof = routing_config.classifier_profile or ctx.base_clerk
    try:
        scores, lat_ms, clf_warning = await classify_routing_standalone(
            user_message=ctx.effective_user_message,
            rules=scorable_rules,
            classifier_profile=classifier_prof,
            recent_turns_excerpt=ctx.recent_turns_excerpt,
            scene_flags=ctx.active_scene_flags,
            location_name=ctx.active_location.name,
            narrative_mode=ctx.req.narrative_mode,
            prompt_template=ctx.effective_prompts.get("routing_classifier_system"),
        )
        return finalize_classification_or_sticky(
            routing_config=routing_config,
            scores=scores,
            classification_source="classifier_standalone",
            default_actor=ctx.base_actor,
            default_clerk=ctx.base_clerk,
            parent_routing=ctx.parent_turn.routing,
            location_changed=ctx.location_changed,
            release_sticky_route=ctx.req.release_sticky_route,
            classifier_warning=clf_warning,
            classifier_mode="standalone",
            classifier_model=classifier_prof.model,
            classifier_latency_ms=lat_ms,
        )
    except ContentFilterBlockedError:
        fb_exec = resolve_fallback_rule(
            routing_config,
            default_actor=ctx.base_actor,
            default_clerk=ctx.base_clerk,
            fallback_reason="classifier_content_filter",
        )
        if fb_exec is None:
            raise
        return fb_exec


async def _resolve_pre_phase1_routing(ctx: TurnExecutionContext) -> None:
    routing_config = ctx.routing_config
    ctx.recent_turns_excerpt = build_recent_turns_excerpt(ctx.branch_turns)
    ctx.active_scene_flags = list(ctx.parent_turn.world_snapshot.scene_flags or [])
    route_exec: ResolvedRouteExecution | None = None
    phase1_routing_rules: list[Any] = []

    if not routing_config.enabled:
        kill_warning: str | None = None
        if ctx.req.route_override_rule_id and ctx.req.route_override_rule_id != "primary":
            kill_warning = "Situational Model Routing is disabled; using Primary model."
        elif ctx.campaign.world_settings.routing_mode == "pinned":
            kill_warning = (
                "Situational Model Routing is disabled; pinned campaign rule was ignored."
            )
        route_exec = build_primary_execution(
            ctx.base_actor,
            ctx.base_clerk,
            source="turn_override" if ctx.req.route_override_rule_id else "primary",
            warning=kill_warning,
        )
    elif ctx.req.route_override_rule_id:
        if ctx.req.route_override_rule_id == "primary":
            route_exec = build_primary_execution(
                ctx.base_actor,
                ctx.base_clerk,
                source="turn_override",
                reason="Manual per-turn override to Primary model.",
                classifier_mode="skipped",
            )
        else:
            ov_rule = find_rule_by_id(routing_config.rules, ctx.req.route_override_rule_id)
            if ov_rule is not None and ov_rule.enabled:
                route_exec = build_rule_execution(
                    ov_rule,
                    default_actor=ctx.base_actor,
                    default_clerk=ctx.base_clerk,
                    source="turn_override",
                    confidence=1.0,
                    reason=f"Manual per-turn override to '{ov_rule.name}'.",
                    sticky_cooldown_remaining=0,
                    classifier_mode="skipped",
                )
            else:
                route_exec = build_primary_execution(
                    ctx.base_actor,
                    ctx.base_clerk,
                    source="turn_override",
                    warning="Requested override rule was not found or disabled; using Primary model.",
                    classifier_mode="skipped",
                )
    elif ctx.campaign.world_settings.routing_mode == "off":
        route_exec = build_primary_execution(
            ctx.base_actor,
            ctx.base_clerk,
            source="primary",
            classifier_mode="skipped",
        )
    elif ctx.campaign.world_settings.routing_mode == "pinned":
        pinned_rule = find_rule_by_id(
            routing_config.rules, ctx.campaign.world_settings.pinned_routing_rule_id
        )
        if pinned_rule is not None and pinned_rule.enabled:
            route_exec = build_rule_execution(
                pinned_rule,
                default_actor=ctx.base_actor,
                default_clerk=ctx.base_clerk,
                source="campaign_pinned",
                confidence=1.0,
                reason=f"Pinned campaign route '{pinned_rule.name}'.",
                sticky_cooldown_remaining=0,
                classifier_mode="skipped",
            )
        else:
            route_exec = build_primary_execution(
                ctx.base_actor,
                ctx.base_clerk,
                source="primary",
                warning="Pinned campaign routing rule was not found or disabled; using Primary model.",
                classifier_mode="skipped",
            )
    elif not any(r.enabled for r in routing_config.rules):
        route_exec = build_primary_execution(
            ctx.base_actor,
            ctx.base_clerk,
            source="primary",
            classifier_mode="skipped",
        )
    else:
        fast_match = match_fast_trigger(
            routing_config.rules,
            user_message=ctx.effective_user_message,
            narrative_mode=ctx.req.narrative_mode,
        )
        sticky_guard = resolve_sticky_carryover(
            routing_config.rules,
            ctx.parent_turn.routing,
            location_changed=ctx.location_changed,
            release_sticky_route=ctx.req.release_sticky_route,
        )
        if fast_match is not None and not (
            sticky_guard is not None
            and sticky_guard[0].strict_no_primary_fallback
            and not fast_match[0].strict_no_primary_fallback
        ):
            matched_rule, fast_reason = fast_match
            route_exec = build_rule_execution(
                matched_rule,
                default_actor=ctx.base_actor,
                default_clerk=ctx.base_clerk,
                source="fast_trigger",
                confidence=1.0,
                reason=fast_reason,
                sticky_cooldown_remaining=matched_rule.cooldown_turns,
                classifier_mode="skipped",
            )
        else:
            scorable_rules = get_llm_scorable_rules(routing_config.rules)
            if not scorable_rules:
                route_exec = finalize_classification_or_sticky(
                    routing_config=routing_config,
                    scores=[],
                    classification_source="primary",
                    default_actor=ctx.base_actor,
                    default_clerk=ctx.base_clerk,
                    parent_routing=ctx.parent_turn.routing,
                    location_changed=ctx.location_changed,
                    release_sticky_route=ctx.req.release_sticky_route,
                    classifier_mode="skipped",
                )
            elif routing_config.classifier_profile is not None or ctx.is_narrator:
                route_exec = await _resolve_classifier_or_fallback(ctx, scorable_rules)
            else:
                phase1_routing_rules = scorable_rules

    ctx.route_exec = route_exec
    ctx.phase1_routing_rules = phase1_routing_rules


def _apply_bundled_activation_gate(ctx: TurnExecutionContext) -> None:
    """Partition co-present cast into awake speakers vs. dormant background locals."""
    raw_p1_selected = set(getattr(ctx.pre_turn, "phase1_selected_bundled_ids", ()) or ())
    bundled_in_room = {
        c.id for c in ctx.present_characters if c.character_scope == "world_bundled"
    }
    if not raw_p1_selected and bundled_in_room:
        for cand in (
            ctx.pre_turn.active_speaker_id,
            *(chk.character_id for chk in ctx.pre_turn.character_checks),
        ):
            if cand and cand in bundled_in_room:
                raw_p1_selected.add(cand)

    activation = evaluate_bundled_character_activations(
        present_characters=ctx.present_characters,
        decomposed_message=ctx.decomposed_msg,
        parent_turn=ctx.parent_turn,
        phase1_selected_bundled_ids=raw_p1_selected,
    )
    ctx.awake_present_characters = activation.awake_characters
    ctx.dormant_bundled_characters = activation.dormant_bundled_characters
    ctx.dormant_bundled_character_ids = {c.id for c in activation.dormant_bundled_characters}
    if ctx.dormant_bundled_character_ids:
        ctx.pre_turn.speaker_order = [
            cid
            for cid in ctx.pre_turn.speaker_order
            if cid not in ctx.dormant_bundled_character_ids
        ]
        ctx.pre_turn.character_checks = [
            chk
            for chk in ctx.pre_turn.character_checks
            if chk.character_id not in ctx.dormant_bundled_character_ids
        ]
        ctx.pre_turn.character_rolls = {
            cid: roll
            for cid, roll in ctx.pre_turn.character_rolls.items()
            if cid not in ctx.dormant_bundled_character_ids
        }

    awake_char_pool = ctx.awake_present_characters or ctx.present_characters
    awake_ids = {c.id for c in awake_char_pool}
    ctx.character = (
        ctx.participants_by_id.get(ctx.pre_turn.active_speaker_id or "")
        if ctx.pre_turn.active_speaker_id in awake_ids
        else None
    ) or awake_char_pool[0]
    if ctx.pre_turn.active_speaker_id not in awake_ids:
        ctx.pre_turn.active_speaker_id = ctx.character.id
    ctx.actor_id = ctx.character.id
    ctx.prev_char_state = resolve_character_previous_state(
        ctx.branch_turns,
        ctx.character,
        ctx.active_location.id,
        primary_target_id=ctx.pov_actor_id or "user",
    )


async def _execute_phase1_pre_turn(ctx: TurnExecutionContext) -> None:
    ctx.known_entities = select_prioritized_known_entities(
        user_message=ctx.effective_user_message,
        recent_turn_texts=[f"{t.user_message}\n{t.raw_prose}" for t in ctx.branch_turns[-3:]],
        active_scene_entities=ctx.active_scene_entities,
        world_pool_entities=ctx.world_pool_entities,
    )
    visited_locs_for_known = (
        list(ctx.pov_discovered_state.visited_location_ids)
        if (ctx.pov_discovered_state is not None and not ctx.campaign.world_settings.unlock_lore)
        else (ctx.parent_turn.world_snapshot.visited_location_ids or [])
    )
    ctx.candidate_known_locations = select_candidate_known_locations(
        ctx.world,
        ctx.active_location.id,
        ctx.neighbors,
        visited_location_ids=visited_locs_for_known,
        revealed_edge_ids=ctx.revealed_edge_id_set,
        gm_unlocked=bool(ctx.campaign.world_settings.unlock_lore),
        user_message=ctx.effective_user_message,
    )
    phase1_clerk_profile = (
        ctx.route_exec.clerk_profile if ctx.route_exec is not None else ctx.base_clerk
    )

    async def _run_phase1_with_fallback(p1_kwargs: dict[str, Any]) -> PreTurnAnalysis:
        p1_runner = resolve_turn_attr("run_phase1_pre_analysis", run_phase1_pre_analysis)
        call_kwargs = dict(p1_kwargs)
        try:
            sig = inspect.signature(p1_runner)
            if not any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
                for opt_p1 in ("remote_characters", "remote_overflow_names", "subject_character", "subject_state", "primary_target_id"):
                    if opt_p1 not in sig.parameters:
                        call_kwargs.pop(opt_p1, None)
        except (TypeError, ValueError):
            pass
        try:
            return await p1_runner(**call_kwargs)
        except ContentFilterBlockedError:
            fb_exec = resolve_fallback_rule(
                ctx.routing_config,
                default_actor=ctx.base_actor,
                default_clerk=ctx.base_clerk,
                fallback_reason="phase1_content_filter",
                force_clerk_swap=True,
            )
            if fb_exec is None or profiles_match(fb_exec.clerk_profile, phase1_clerk_profile):
                raise
            ctx.route_exec = fb_exec
            call_kwargs["profile"] = fb_exec.clerk_profile
            call_kwargs["routing_rules"] = []
            return await p1_runner(**call_kwargs)

    p1_elapsed_ms: int | None = None
    if ctx.is_narrator:
        _build_narrator_pre_turn(ctx)
        has_lib_present = any(c.character_scope != "world_bundled" for c in ctx.present_characters)
        if has_lib_present:
            ctx.awake_present_characters = [
                c for c in ctx.present_characters if c.character_scope != "world_bundled"
            ]
            ctx.dormant_bundled_characters = [
                c for c in ctx.present_characters if c.character_scope == "world_bundled"
            ]
        else:
            ctx.awake_present_characters = list(ctx.present_characters)
            ctx.dormant_bundled_characters = []
        ctx.dormant_bundled_character_ids = {c.id for c in ctx.dormant_bundled_characters}
    elif ctx.is_solo:
        ctx.awake_present_characters = []
        ctx.dormant_bundled_characters = []
        ctx.dormant_bundled_character_ids = set()
        p1_kwargs = _build_phase1_kwargs(
            ctx,
            phase1_clerk_profile=phase1_clerk_profile,
            target_character=ctx.primary_character,
            present_chars=[],
            char_states={},
        )
        p1_started = time.monotonic()
        ctx.pre_turn = await _run_phase1_with_fallback(p1_kwargs)
        p1_elapsed_ms = max(0, int((time.monotonic() - p1_started) * 1000))
        ctx.character = ctx.primary_character
        ctx.actor_id = "__solo__"
        ctx.prev_char_state = (
            resolve_character_previous_state(
                ctx.branch_turns,
                ctx.primary_character,
                ctx.primary_true_loc_id,
            )
            if ctx.primary_character is not None
            else None
        )
    else:
        char_states_for_p1 = {
            c.id: resolve_character_previous_state(
                ctx.branch_turns, c, ctx.active_location.id
            )
            for c in ctx.present_characters
        }
        p1_kwargs = _build_phase1_kwargs(
            ctx,
            phase1_clerk_profile=phase1_clerk_profile,
            target_character=ctx.present_characters[0],
            present_chars=ctx.present_characters,
            char_states=char_states_for_p1,
        )
        p1_started = time.monotonic()
        ctx.pre_turn = await _run_phase1_with_fallback(p1_kwargs)
        p1_elapsed_ms = max(0, int((time.monotonic() - p1_started) * 1000))
        _apply_bundled_activation_gate(ctx)

    if ctx.effective_applied_prose_hints or ctx.effective_prose_guidance:
        ctx.effective_prose_guidance, ctx.effective_applied_prose_hints = (
            filter_auto_hints_for_resolved_turn(
                resolved_actor_id=ctx.actor_id,
                prose_guidance=ctx.effective_prose_guidance,
                applied_hints=ctx.effective_applied_prose_hints,
            )
        )

    if ctx.effective_prose_guidance:
        ctx.pre_turn.prose_guidance = ctx.effective_prose_guidance
    if ctx.effective_applied_prose_hints:
        ctx.pre_turn.applied_prose_hints = list(ctx.effective_applied_prose_hints)

    if ctx.route_exec is None:
        ctx.route_exec = finalize_classification_or_sticky(
            routing_config=ctx.routing_config,
            scores=ctx.pre_turn.routing_scores,
            classification_source="classifier_phase1",
            default_actor=ctx.base_actor,
            default_clerk=ctx.base_clerk,
            parent_routing=ctx.parent_turn.routing,
            location_changed=ctx.location_changed,
            release_sticky_route=ctx.req.release_sticky_route,
            classifier_mode="phase1_piggyback" if ctx.phase1_routing_rules else "skipped",
            classifier_model=phase1_clerk_profile.model if ctx.phase1_routing_rules else None,
            classifier_latency_ms=p1_elapsed_ms if ctx.phase1_routing_rules else None,
        )

    ctx.eff_actor = ctx.route_exec.actor_profile
    ctx.eff_clerk = ctx.route_exec.clerk_profile
    ctx.routing_prompt_addendum = ctx.route_exec.prompt_addendum
    apply_post_phase1_threshold_resolution(ctx)


async def _resolve_prop_discovery_for_turn(ctx: TurnExecutionContext) -> None:
    prior_revealed_props = (
        list(ctx.pov_discovered_state.revealed_prop_ids)
        if (ctx.pov_discovered_state is not None and not ctx.campaign.world_settings.unlock_lore)
        else list(ctx.parent_turn.world_snapshot.revealed_prop_ids or [])
    )
    props_world_snapshot = (
        ctx.parent_turn.world_snapshot.model_copy(update={"revealed_prop_ids": prior_revealed_props})
        if (ctx.pov_discovered_state is not None and not ctx.campaign.world_settings.unlock_lore)
        else ctx.parent_turn.world_snapshot
    )
    effective_unclaimed_props = resolve_effective_location_props(
        ctx.active_location, props_world_snapshot, include_hidden=True
    )
    unrevealed_hidden_props = [p for p in effective_unclaimed_props if p.is_hidden]
    newly_revealed_props = select_newly_discovered_hidden_props(
        unrevealed_hidden_props, user_message=ctx.effective_user_message, pre_turn=ctx.pre_turn
    )
    newly_revealed_prop_ids = {p.id for p in newly_revealed_props}
    ctx.newly_revealed_prop_ids = newly_revealed_prop_ids
    ctx.initial_revealed_prop_ids = list(dict.fromkeys([*prior_revealed_props, *newly_revealed_prop_ids]))
    initial_spawned_props = list(ctx.parent_turn.world_snapshot.spawned_props or [])
    initial_auto_spawned_locs = list(ctx.parent_turn.world_snapshot.auto_spawned_prop_location_ids or [])
    newly_spawned_prop_ids: set[str] = set()
    spawned_crit_prop: SpawnedLocationProp | None = None
    if is_crit_auto_spawn_eligible(
        world_settings=ctx.campaign.world_settings,
        pre_turn=ctx.pre_turn,
        effective_unclaimed_props=effective_unclaimed_props,
        world_snapshot=ctx.parent_turn.world_snapshot,
        active_location_id=ctx.active_location.id,
    ):
        spawned_crit_prop = await generate_crit_auto_spawn_prop(
            active_location=ctx.active_location,
            world=ctx.world,
            recent_turns=ctx.branch_turns,
            search_focus=ctx.search_focus,
            profile=ctx.eff_clerk,
            prompt_template=ctx.effective_prompts.get("prop_spawn_system"),
        )
        initial_spawned_props.append(spawned_crit_prop)
        initial_auto_spawned_locs = list(dict.fromkeys([*initial_auto_spawned_locs, ctx.active_location.id]))
        newly_spawned_prop_ids.add(spawned_crit_prop.id)

    ctx.initial_spawned_props = initial_spawned_props
    ctx.initial_auto_spawned_locs = initial_auto_spawned_locs
    ctx.newly_spawned_prop_ids = newly_spawned_prop_ids
    visible_location_props: list[LocationProp] = [
        p.model_copy(update={"is_hidden": False})
        for p in effective_unclaimed_props
        if not p.is_hidden or p.id in newly_revealed_prop_ids
    ]
    if spawned_crit_prop is not None:
        visible_location_props.append(
            LocationProp(
                id=spawned_crit_prop.id, name=spawned_crit_prop.name, note=spawned_crit_prop.note,
                directives=getattr(spawned_crit_prop, "directives", "") or "",
                flags=list(spawned_crit_prop.flags), lore_id=spawned_crit_prop.lore_id,
                is_hidden=False, auto_spawned=True,
            )
        )
    ctx.visible_location_props = visible_location_props


async def _resolve_discovery_and_phase2_context(ctx: TurnExecutionContext) -> None:
    newly_discovered_edges = select_newly_discovered_secret_edges(
        ctx.undiscovered_secret_neighbors,
        user_message=ctx.effective_user_message,
        pre_turn=ctx.pre_turn,
        dice_mode="auto" if ctx.is_narrator else ctx.req.dice_mode,
        narrator_directive=ctx.req.narrator_directive if ctx.is_narrator else None,
    )
    newly_discovered_edge_ids = {nb.edge_id for nb in newly_discovered_edges}
    ctx.newly_discovered_edge_ids = newly_discovered_edge_ids
    if newly_discovered_edges:
        ctx.neighbors = [*ctx.neighbors, *newly_discovered_edges]
        discovered_dest_ids = {nb.destination.id for nb in newly_discovered_edges}
        newly_discovered_pair_ids: list[str] = list(newly_discovered_edge_ids)
        for edge in ctx.world.edges:
            if edge.id in newly_discovered_edge_ids or (
                edge.from_location_id in discovered_dest_ids
                and edge.to_location_id == ctx.active_location.id
                and edge.is_secret
            ):
                newly_discovered_pair_ids.append(edge.id)
        ctx.initial_revealed_edge_ids = list(
            dict.fromkeys([*ctx.prior_revealed_edge_ids, *newly_discovered_pair_ids])
        )
    else:
        ctx.initial_revealed_edge_ids = ctx.prior_revealed_edge_ids

    await _resolve_prop_discovery_for_turn(ctx)

    initial_search_depths = dict(ctx.prior_search_depths)
    if ctx.is_search_action:
        initial_search_depths[ctx.active_location.id] = ctx.next_depth
    ctx.initial_search_depths = initial_search_depths

    ceiling_fn = resolve_turn_attr(
        "resolve_actor_context_ceiling", resolve_actor_context_ceiling
    )
    ctx.actor_ctx_ceiling, ctx.actor_reserved_out = ceiling_fn(
        ctx.eff_actor, provider_store=ctx.provider_store
    )
    ctx.eff_recall_prose_budget = resolve_effective_recall_prose_budget(
        ctx.eff_models.recall_budget_prose_tokens,
        has_user_override=ctx.eff_models.has_recall_prose_override,
        actor_context_ceiling=ctx.actor_ctx_ceiling,
    )
    p2_kwargs: dict[str, Any] = dict(
        repo=ctx.repo,
        campaign_id=ctx.campaign.id,
        world=ctx.world,
        branch_turns=ctx.branch_turns,
        pre_turn=ctx.pre_turn,
        user_message=ctx.effective_user_message,
        active_location=ctx.active_location,
        neighbors=ctx.neighbors,
        present_characters=ctx.awake_present_characters,
        character_name_map={c.id: c.name for c in ctx.participants},
        episodic_chunks=ctx.episodic_chunks,
        is_narrator=ctx.is_narrator,
        narrative_mode=ctx.req.narrative_mode if ctx.is_narrator else None,
        narrator_directive=ctx.effective_narrator_directive if ctx.is_narrator else None,
        working_memory_turns=ctx.eff_wm_turns,
        actor_system_prompt_template=ctx.effective_zone1_template,
        rag_top_k=settings.memory_config.rag_top_k,
        persona_snapshot=ctx.persona_snapshot,
        current_player_state=ctx.current_player_state,
        decomposed_message=ctx.decomposed_msg,
        recall_budget_cognition_tokens=ctx.eff_models.recall_budget_cognition_tokens,
        recall_budget_prose_tokens=ctx.eff_recall_prose_budget,
        narrative_voice=ctx.effective_narrative_voice,
        recent_arrivals_cue=ctx.recent_arrivals_cue,
        non_secret_reachable_location_ids=ctx.reachable_loc_ids,
        remote_comms_characters=ctx.remote_comms_characters,
        remote_comms_medium=ctx.campaign.world_settings.remote_comms_medium,
        threshold_characters=ctx.threshold_characters,
        threshold_target_location_id=ctx.threshold_target_location_id,
        threshold_contact_mode=ctx.threshold_contact_mode,
        threshold_empty_room=ctx.threshold_empty_room,
        wait_interruption_notes=ctx.wait_interruption_notes,
        active_pov_actor_id=ctx.pov_actor_id,
        persona_character_id=ctx.persona_character_id,
        pov_actor_record=ctx.pov_actor_record,
    )
    p2_fn = resolve_phase2_turn_context
    try:
        p2_sig = inspect.signature(p2_fn)
        if not any(p.kind == inspect.Parameter.VAR_KEYWORD for p in p2_sig.parameters.values()):
            for opt_p2 in ("active_pov_actor_id", "persona_character_id", "pov_actor_record"):
                if opt_p2 not in p2_sig.parameters:
                    p2_kwargs.pop(opt_p2, None)
    except (TypeError, ValueError):
        pass
    ctx.context_bundle = await p2_fn(**p2_kwargs)


async def run_phase1_and_discovery(ctx: TurnExecutionContext) -> AsyncIterator[dict[str, Any]]:
    """Run routing, Phase 1 analysis, secret/prop discovery, and Phase 2 RAG assembly."""
    await _resolve_pre_phase1_routing(ctx)
    await _execute_phase1_pre_turn(ctx)

    assert ctx.route_exec is not None
    if (
        ctx.routing_config.enabled
        or ctx.route_exec.decision.source != "primary"
        or ctx.route_exec.decision.warning is not None
    ):
        yield {"event": "routing_decision", "data": ctx.route_exec.decision.model_dump()}

    await _resolve_discovery_and_phase2_context(ctx)

    recall_owner_id: str | None = None
    if (
        ctx.effective_narrative_voice == "first_person"
        and ctx.primary_is_present
        and ctx.primary_character is not None
    ):
        recall_owner_id = ctx.primary_character.id
    elif ctx.character is not None:
        recall_owner_id = ctx.character.id
    owner_char_items = (
        ctx.context_bundle.per_character_recalled_items.get(recall_owner_id, [])
        if recall_owner_id is not None and recall_owner_id in ctx.present_char_ids
        else []
    )
    ctx.recalled_items = merge_zone4_recalled_items(
        ctx.context_bundle.shared_scene_items,
        owner_char_items,
    )

    yield {
        "event": "phase1_complete",
        "data": {
            "pre_turn": ctx.pre_turn.model_dump(),
            "recalled_items": [m.model_dump() for m in ctx.recalled_items],
        },
    }


async def run_phase3_cognition(ctx: TurnExecutionContext) -> AsyncIterator[dict[str, Any]]:
    """Stream Phase 3 multi-character cognition events with fallback retry and task cleanup."""
    established_cognitions: dict[str, CognitionBlock] = {}
    ceiling_fn = resolve_turn_attr(
        "resolve_actor_context_ceiling", resolve_actor_context_ceiling
    )
    p3_runner = resolve_turn_attr("run_phase3_multi_cognition", run_phase3_multi_cognition)

    for p3_attempt in range(2):
        p3_queue: asyncio.Queue[_PhaseQueueItem] = asyncio.Queue()

        async def _phase3_progress_cb(
            ev: Phase3ProgressEvent, q: asyncio.Queue[_PhaseQueueItem] = p3_queue
        ) -> None:
            await q.put(_StreamPacketItem(event=ev.event, data=ev.model_dump()))

        async def _run_phase3_worker(
            q: asyncio.Queue[_PhaseQueueItem] = p3_queue,
            clerk_prof=ctx.eff_clerk,
        ) -> None:
            try:
                cogs = await p3_runner(
                    context=ctx.context_bundle,
                    profile=clerk_prof,
                    dispatch_mode=ctx.eff_dispatch_mode,
                    cognition_system_template=ctx.effective_prompts.get(
                        "character_cognition_system"
                    ),
                    on_progress=_phase3_progress_cb,
                )
                await q.put(
                    _StreamPacketItem(event="_p3_internal_done", data={"cognitions": cogs})
                )
            except asyncio.CancelledError:
                raise
            except BaseException as exc:
                await q.put(_StreamErrorItem(exception=exc))
            finally:
                await q.put(_StreamDoneSentinel())

        p3_task = asyncio.create_task(_run_phase3_worker())
        try:
            while True:
                item = await p3_queue.get()
                if isinstance(item, _StreamDoneSentinel):
                    break
                if isinstance(item, _StreamErrorItem):
                    raise item.exception
                if item.event == "_p3_internal_done":
                    established_cognitions = item.data["cognitions"]
                else:
                    yield {"event": item.event, "data": item.data}
            break
        except ContentFilterBlockedError:
            assert ctx.route_exec is not None
            if p3_attempt == 0 and not ctx.route_exec.decision.fallback_triggered:
                fb_exec = resolve_fallback_rule(
                    ctx.routing_config,
                    default_actor=ctx.base_actor,
                    default_clerk=ctx.base_clerk,
                    fallback_reason="phase3_content_filter",
                    force_clerk_swap=True,
                    prior_decision=ctx.route_exec.decision,
                )
                if fb_exec is not None and not profiles_match(
                    fb_exec.clerk_profile, ctx.eff_clerk
                ):
                    ctx.route_exec = fb_exec
                    ctx.eff_actor = fb_exec.actor_profile
                    ctx.eff_clerk = fb_exec.clerk_profile
                    ctx.routing_prompt_addendum = fb_exec.prompt_addendum
                    ctx.actor_ctx_ceiling, ctx.actor_reserved_out = ceiling_fn(
                        ctx.eff_actor, provider_store=ctx.provider_store
                    )
                    yield {
                        "event": "routing_decision",
                        "data": ctx.route_exec.decision.model_dump(),
                    }
                    continue
            raise
        finally:
            if not p3_task.done():
                p3_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await p3_task

    ctx.established_cognitions = established_cognitions
