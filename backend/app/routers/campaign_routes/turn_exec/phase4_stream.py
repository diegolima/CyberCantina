"""Campaign turn execution Phase 4: prose streaming, content-filter fallback, and turn save."""

from __future__ import annotations

import contextlib
import inspect
import uuid
from collections.abc import AsyncIterator
from typing import Any

from app.db.repos.fog_of_war import collect_ancestor_container_ids, merge_discovered_states
from app.engine.affective_engine import (
    compute_provisional_cognition_preview,
    ensure_snapshot_care_state,
    materialize_snapshot_with_care,
)
from app.engine.llm_client import ContentFilterBlockedError
from app.engine.model_router import profiles_match, resolve_fallback_rule
from app.engine.phase2_context import (
    assemble_four_zone_messages,
    resolve_actor_context_ceiling,
)
from app.engine.phase4_prose import stream_phase4_prose
from app.routers.campaign_routes.turn_exec.types import (
    TurnExecutionContext,
    resolve_turn_attr,
)
from app.schemas.character import CharacterDiscoveredState, CharacterStateSnapshot, CognitionBlock
from app.schemas.turn import WorldStateSnapshot
from app.services.prose_diagnostics_impact import evaluate_applied_hints_against_prose


def _assemble_p4_messages(
    ctx: TurnExecutionContext,
    ctx_ceiling: int | None,
    reserved_out: int,
    addendum: str,
) -> list[dict[str, str]]:
    assemble_fn = resolve_turn_attr(
        "assemble_four_zone_messages", assemble_four_zone_messages
    )
    kwargs: dict[str, Any] = dict(
        world=ctx.world,
        character=ctx.character,
        branch_turns=ctx.branch_turns,
        episodic_chunks=ctx.episodic_chunks,
        active_location=ctx.active_location,
        neighbors=ctx.neighbors,
        origin_location_id=ctx.origin_location_id,
        recalled_items=ctx.recalled_items,
        pre_turn=ctx.pre_turn,
        user_message=ctx.effective_user_message,
        present_characters=ctx.awake_present_characters,
        character_name_map={c.id: c.name for c in ctx.participants},
        working_memory_turns=ctx.eff_wm_turns,
        actor_system_prompt_template=ctx.effective_zone1_template,
        is_narrator=ctx.is_narrator,
        is_solo=ctx.is_solo,
        narrative_mode=ctx.req.narrative_mode if ctx.is_narrator else None,
        narrator_directive=ctx.effective_narrator_directive if ctx.is_narrator else None,
        established_cognitions=ctx.established_cognitions,
        persona_snapshot=ctx.persona_snapshot,
        current_player_state=ctx.current_player_state,
        decomposed_message=ctx.decomposed_msg,
        max_context_tokens=ctx_ceiling,
        reserved_output_tokens=reserved_out,
        min_working_memory_turns=ctx.eff_models.min_working_memory_turns,
        lod_summary_chunks=ctx.eff_models.lod_summary_chunks,
        lod_importance_bonus=ctx.eff_models.lod_importance_bonus,
        zone2_budget_share_pct=ctx.eff_models.zone2_budget_share_pct,
        recall_budget_prose_tokens=ctx.eff_recall_prose_budget,
        active_parties=ctx.active_parties,
        newly_discovered_edge_ids=ctx.newly_discovered_edge_ids,
        visible_location_props=ctx.visible_location_props,
        newly_revealed_prop_ids=ctx.newly_revealed_prop_ids,
        newly_spawned_prop_ids=ctx.newly_spawned_prop_ids,
        narrative_voice=ctx.effective_narrative_voice,
        pov_character=(
            ctx.primary_character
            if (ctx.effective_narrative_voice == "first_person" and ctx.primary_is_present)
            else None
        ),
        routing_prompt_addendum=addendum,
        recent_arrivals_cue=ctx.context_bundle.recent_arrivals_cue,
        non_secret_reachable_location_ids=ctx.reachable_loc_ids,
        prose_guidance=ctx.effective_prose_guidance,
        remote_comms_characters=ctx.remote_comms_characters,
        remote_comms_medium=ctx.campaign.world_settings.remote_comms_medium,
        dormant_bundled_characters=ctx.dormant_bundled_characters,
        threshold_characters=ctx.threshold_characters,
        threshold_target_location_id=ctx.threshold_target_location_id,
        threshold_empty_room=ctx.threshold_empty_room,
        wait_interruption_notes=ctx.wait_interruption_notes,
        threshold_visitors_cue=getattr(ctx.context_bundle, "threshold_visitors_cue", None),
        active_pov_actor_id=getattr(ctx, "pov_actor_id", None),
        persona_character_id=getattr(ctx, "persona_character_id", None),
        pov_actor_record=getattr(ctx, "pov_actor_record", None),
    )
    try:
        sig = inspect.signature(assemble_fn)
        if not any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
            for optional_kw in (
                "remote_comms_characters",
                "remote_comms_medium",
                "dormant_bundled_characters",
                "threshold_characters",
                "threshold_target_location_id",
                "threshold_empty_room",
                "wait_interruption_notes",
                "threshold_visitors_cue",
                "active_pov_actor_id",
                "persona_character_id",
                "pov_actor_record",
            ):
                if optional_kw not in sig.parameters:
                    kwargs.pop(optional_kw, None)
    except (TypeError, ValueError):
        pass
    return assemble_fn(**kwargs)


def _build_extra_participant_snapshots(
    ctx: TurnExecutionContext,
    *,
    new_turn_id: str,
    parent_elapsed: int,
) -> tuple[list[CharacterStateSnapshot], list[CharacterStateSnapshot]]:
    extra_character_states: list[CharacterStateSnapshot] = []
    canonical_extra_states: list[CharacterStateSnapshot] = []
    for p in ctx.participants:
        if (ctx.character is not None and p.id == ctx.character.id) or p.id not in ctx.context_bundle.all_character_states:
            continue
        raw_extra = ctx.context_bundle.all_character_states[p.id]
        next_extra_join_meta = (
            raw_extra.join_meta.without_pending_arrival_cue()
            if raw_extra.join_meta is not None
            else None
        )
        st = raw_extra.model_copy(
            update={"turn_id": new_turn_id, "join_meta": next_extra_join_meta}
        )
        p_base_care = ensure_snapshot_care_state(
            st,
            p.baseline_psyche,
            elapsed_minutes=parent_elapsed,
        ).model_copy(update={"is_provisional": False})
        canonical_extra_states.append(
            materialize_snapshot_with_care(st, p_base_care).model_copy(
                update={
                    "mood_label": st.mood_label,
                    "active_want": st.active_want,
                    "active_plan": st.active_plan,
                    "arc_objective": st.arc_objective,
                }
            )
        )
        cog = ctx.established_cognitions.get(p.id)
        if cog and not cog.skipped and not ctx.is_narrator:
            p_roll = ctx.pre_turn.character_rolls.get(p.id)
            p_prov = compute_provisional_cognition_preview(
                p_base_care,
                cog.to_feeling_impulse(),
                roll_outcome=p_roll.outcome_tier if p_roll else None,
                composure_resilience=p.baseline_psyche.temperament.composure_resilience,
            )
            st = materialize_snapshot_with_care(st, p_prov).model_copy(
                update={
                    "mood_label": cog.feeling[:80] or p_prov.short_mood_label,
                    "active_want": cog.want or st.active_want,
                    "active_plan": cog.plan or st.active_plan,
                }
            )
        extra_character_states.append(st)

    emitted_ids = {st.character_id for st in extra_character_states}
    if (
        ctx.pov_actor_id
        and ctx.pov_actor_id not in emitted_ids
        and (ctx.character is None or ctx.character.id != ctx.pov_actor_id)
    ):
        pov_raw = (
            ctx.context_bundle.all_character_states.get(ctx.pov_actor_id)
            or ctx.parent_turn.character_states.get(ctx.pov_actor_id)
        )
        if pov_raw is not None:
            locs_by_id = {loc.id: loc for loc in ctx.world.locations}
            conts_by_id = {c.id: c for c in ctx.world.containers}
            anc_ids = collect_ancestor_container_ids(
                ctx.active_location.id, locs_by_id, conts_by_id
            )
            pre_turn_edges = [
                eid
                for eid in ctx.initial_revealed_edge_ids
                if eid not in ctx.prior_revealed_edge_ids
            ]
            pov_disc = merge_discovered_states(
                ctx.pov_discovered_state or pov_raw.discovered_state,
                CharacterDiscoveredState(
                    visited_location_ids=[ctx.active_location.id],
                    visited_container_ids=anc_ids,
                    revealed_edge_ids=pre_turn_edges,
                    revealed_prop_ids=list(ctx.newly_revealed_prop_ids),
                    met_character_ids=[c.id for c in ctx.present_characters],
                ),
            )
            next_pov_join = (
                pov_raw.join_meta.without_pending_arrival_cue()
                if pov_raw.join_meta is not None
                else None
            )
            pov_carried = pov_raw.model_copy(
                update={
                    "turn_id": new_turn_id,
                    "current_location_id": ctx.active_location.id,
                    "join_meta": next_pov_join,
                    "discovered_state": pov_disc,
                }
            )
            extra_character_states.append(pov_carried)
            canonical_extra_states.append(pov_carried)

    return extra_character_states, canonical_extra_states


def _build_primary_participant_snapshots(
    ctx: TurnExecutionContext,
    *,
    new_turn_id: str,
    parent_elapsed: int,
    final_cognition: CognitionBlock,
    is_sentinel_scene: bool,
) -> tuple[CharacterStateSnapshot | None, CharacterStateSnapshot | None]:
    if ctx.character is None or ctx.prev_char_state is None:
        return None, None
    base_primary_state = (
        ctx.context_bundle.all_character_states.get(ctx.character.id) or ctx.prev_char_state
    )
    base_primary_care = ensure_snapshot_care_state(
        base_primary_state,
        ctx.character.baseline_psyche,
        elapsed_minutes=parent_elapsed,
    )
    remote_primary_cog = (
        ctx.established_cognitions.get(ctx.character.id)
        if (ctx.is_solo and not ctx.is_narrator and ctx.character.id in ctx.established_cognitions)
        else None
    )
    apply_primary_preview = (
        not is_sentinel_scene and not final_cognition.skipped
    ) or (remote_primary_cog is not None and not remote_primary_cog.skipped)
    preview_cog = (
        remote_primary_cog if (remote_primary_cog is not None and is_sentinel_scene) else final_cognition
    )
    if apply_primary_preview:
        primary_roll = ctx.pre_turn.character_rolls.get(ctx.character.id) or (
            ctx.pre_turn.resolved_roll
            if (
                not is_sentinel_scene
                and ctx.pre_turn.resolved_roll
                and ctx.pre_turn.resolved_roll.character_id in (None, ctx.character.id)
            )
            else None
        )
        provisional_primary_care = compute_provisional_cognition_preview(
            base_primary_care,
            preview_cog.to_feeling_impulse(),
            roll_outcome=primary_roll.outcome_tier if primary_roll else None,
            composure_resilience=ctx.character.baseline_psyche.temperament.composure_resilience,
        )
    else:
        provisional_primary_care = base_primary_care

    initial_char_loc_id = (
        ctx.active_location.id
        if ctx.character.id in ctx.present_char_ids
        else ctx.primary_true_loc_id
    )
    canonical_primary_care = base_primary_care.model_copy(update={"is_provisional": False})
    next_primary_join_meta = (
        base_primary_state.join_meta.without_pending_arrival_cue()
        if base_primary_state.join_meta is not None
        else None
    )
    canonical_primary_state = materialize_snapshot_with_care(
        base_primary_state, canonical_primary_care
    ).model_copy(
        update={
            "turn_id": new_turn_id,
            "current_location_id": initial_char_loc_id,
            "mood_label": base_primary_state.mood_label,
            "active_want": base_primary_state.active_want,
            "active_plan": base_primary_state.active_plan,
            "arc_objective": base_primary_state.arc_objective,
            "join_meta": next_primary_join_meta,
        }
    )
    initial_char_state = CharacterStateSnapshot(
        turn_id=new_turn_id,
        character_id=ctx.character.id,
        current_location_id=initial_char_loc_id,
        mood_label=(
            base_primary_state.mood_label
            if not apply_primary_preview
            else (preview_cog.feeling[:80] or provisional_primary_care.short_mood_label)
        ),
        valence=(
            base_primary_state.valence
            if not apply_primary_preview
            else provisional_primary_care.valence
        ),
        arousal=(
            base_primary_state.arousal
            if not apply_primary_preview
            else provisional_primary_care.arousal
        ),
        active_want=(
            base_primary_state.active_want
            if not apply_primary_preview
            else (preview_cog.want or base_primary_state.active_want)
        ),
        active_plan=(
            base_primary_state.active_plan
            if not apply_primary_preview
            else (preview_cog.plan or base_primary_state.active_plan)
        ),
        arc_objective=base_primary_state.arc_objective,
        relationship_notes=dict(base_primary_state.relationship_notes),
        equipped=list(base_primary_state.equipped),
        inventory=list(base_primary_state.inventory),
        unlocked_persona_keys=list(base_primary_state.unlocked_persona_keys),
        persona_knowledge_provenance=dict(base_primary_state.persona_knowledge_provenance),
        care_state=provisional_primary_care,
        movement_plan=base_primary_state.movement_plan,
        physical_stance=base_primary_state.physical_stance,
        physical_context=base_primary_state.physical_context,
        join_meta=next_primary_join_meta,
        bypass_blocked_links=list(base_primary_state.bypass_blocked_links),
        discovered_state=base_primary_state.discovered_state,
        actor_disclosures={k: list(v) for k, v in base_primary_state.actor_disclosures.items()},
        actor_disclosure_provenance={
            k: list(v) for k, v in base_primary_state.actor_disclosure_provenance.items()
        },
    )
    return initial_char_state, canonical_primary_state


def _persist_provisional_turn_node(
    ctx: TurnExecutionContext,
    *,
    final_cognition: CognitionBlock,
    final_prose: str,
    is_sentinel_scene: bool,
) -> dict[str, Any]:
    new_turn_id = f"turn_{uuid.uuid4().hex[:10]}"
    new_depth = ctx.parent_turn.depth_index + 1
    parent_elapsed = ctx.parent_turn.world_snapshot.campaign_elapsed_minutes
    initial_world_snapshot = WorldStateSnapshot(
        turn_id=new_turn_id,
        world_timestamp=ctx.parent_turn.world_snapshot.world_timestamp,
        campaign_elapsed_minutes=parent_elapsed,
        active_location_id=ctx.active_location.id,
        scene_flags=ctx.parent_turn.world_snapshot.scene_flags,
        revealed_edge_ids=ctx.initial_revealed_edge_ids,
        edge_block_overrides=dict(ctx.parent_turn.world_snapshot.edge_block_overrides or {}),
        revealed_prop_ids=ctx.initial_revealed_prop_ids,
        claimed_prop_ids=list(ctx.parent_turn.world_snapshot.claimed_prop_ids or []),
        spawned_props=ctx.initial_spawned_props,
        location_search_last_turn_depth=ctx.initial_search_depths,
        auto_spawned_prop_location_ids=ctx.initial_auto_spawned_locs,
        parties=ctx.active_parties,
    )

    initial_char_state, ctx.canonical_primary_state = _build_primary_participant_snapshots(
        ctx,
        new_turn_id=new_turn_id,
        parent_elapsed=parent_elapsed,
        final_cognition=final_cognition,
        is_sentinel_scene=is_sentinel_scene,
    )

    extra_character_states, canonical_extra_states = _build_extra_participant_snapshots(
        ctx,
        new_turn_id=new_turn_id,
        parent_elapsed=parent_elapsed,
    )
    ctx.canonical_extra_states = canonical_extra_states
    provisional_telemetry = (
        ctx.telemetry_collector.build_snapshot(phase5_pending=True)
        if ctx.telemetry_collector is not None
        else None
    )
    assert ctx.route_exec is not None
    if ctx.pre_turn.applied_prose_hints:
        ctx.pre_turn.applied_prose_hints = evaluate_applied_hints_against_prose(
            ctx.pre_turn.applied_prose_hints,
            final_prose,
        )
    save_kwargs: dict[str, Any] = dict(
        turn_id=new_turn_id,
        campaign_id=ctx.campaign.id,
        parent_turn_id=ctx.parent_turn.id,
        depth_index=new_depth,
        user_message=ctx.effective_user_message,
        actor_id=ctx.actor_id,
        raw_prose=final_prose,
        cognition=final_cognition,
        cognitions=ctx.established_cognitions,
        cognition_character_names={c.id: c.name for c in ctx.participants},
        pre_turn=ctx.pre_turn,
        whispers=ctx.decomposed_msg.whispers,
        world_snapshot=initial_world_snapshot,
        character_state=initial_char_state,
        extra_character_states=extra_character_states,
        recalled_items=ctx.recalled_items,
        telemetry=provisional_telemetry,
        routing=ctx.route_exec.decision,
        pov_actor_id=ctx.pov_actor_id,
    )
    try:
        save_sig = inspect.signature(ctx.repo.save_turn_node)
        if (
            not any(p.kind == inspect.Parameter.VAR_KEYWORD for p in save_sig.parameters.values())
            and "pov_actor_id" not in save_sig.parameters
        ):
            save_kwargs.pop("pov_actor_id", None)
    except (TypeError, ValueError):
        pass
    saved_turn = ctx.repo.save_turn_node(**save_kwargs)
    ctx.saved_turn = saved_turn
    masked_saved_turn = ctx.repo.mask_turn_node_for_player(
        ctx.campaign,
        saved_turn,
        branch_turns=[*ctx.branch_turns, saved_turn],
    )
    return {"event": "turn_saved", "data": masked_saved_turn.model_dump()}


async def stream_phase4_and_persist_turn(
    ctx: TurnExecutionContext,
) -> AsyncIterator[dict[str, Any]]:
    """Stream Phase 4 prose with fallback retry, then save and emit `turn_saved`."""
    messages = _assemble_p4_messages(
        ctx, ctx.actor_ctx_ceiling, ctx.actor_reserved_out, ctx.routing_prompt_addendum
    )
    is_sentinel_scene = ctx.is_narrator or ctx.is_solo
    has_char = ctx.character is not None and ctx.prev_char_state is not None
    primary_cognition = (
        ctx.established_cognitions.get(ctx.character.id)
        if not is_sentinel_scene and ctx.character is not None and ctx.character.id in ctx.established_cognitions
        else CognitionBlock(
            recall=f"Observing {ctx.active_location.name}",
            feeling=(
                "Objective / Detached"
                if (is_sentinel_scene or not has_char)
                else ctx.prev_char_state.mood_label  # type: ignore[union-attr]
            ),
            valence=0.0 if (is_sentinel_scene or not has_char) else ctx.prev_char_state.valence,  # type: ignore[union-attr]
            arousal=0.0 if (is_sentinel_scene or not has_char) else ctx.prev_char_state.arousal,  # type: ignore[union-attr]
            want=(
                "Depict environment and world state neutrally"
                if (is_sentinel_scene or not has_char)
                else ctx.prev_char_state.active_want  # type: ignore[union-attr]
            ),
            plan=(
                ctx.req.narrator_directive or "Describe scene"
                if (is_sentinel_scene or not has_char)
                else ctx.prev_char_state.active_plan  # type: ignore[union-attr]
            ),
            skipped=is_sentinel_scene or not has_char,
        )
    )
    final_cognition = primary_cognition
    final_prose = ""

    emitted_any_prose = False
    cognition_emitted_to_sse = False
    p4_streamer = resolve_turn_attr("stream_phase4_prose", stream_phase4_prose)
    ceiling_fn = resolve_turn_attr(
        "resolve_actor_context_ceiling", resolve_actor_context_ceiling
    )

    for p4_attempt in range(2):
        p4_kwargs: dict[str, Any] = dict(
            messages=messages,
            user_message=ctx.effective_user_message,
            character=ctx.character,
            previous_state=ctx.prev_char_state,
            active_location=ctx.active_location,
            neighbors=ctx.neighbors,
            recalled_items=ctx.recalled_items,
            pre_turn=ctx.pre_turn,
            present_characters=ctx.awake_present_characters,
            all_character_states=ctx.context_bundle.all_character_states,
            established_cognitions=ctx.established_cognitions,
            profile=ctx.eff_actor,
            is_narrator=ctx.is_narrator,
            is_solo=ctx.is_solo,
            narrative_mode=ctx.req.narrative_mode if ctx.is_narrator else None,
            narrator_directive=ctx.effective_narrator_directive if ctx.is_narrator else None,
            persona_snapshot=ctx.persona_snapshot,
            current_player_state=ctx.current_player_state,
            decomposed_message=ctx.decomposed_msg,
            remote_comms_characters=ctx.remote_comms_characters,
            remote_comms_medium=ctx.campaign.world_settings.remote_comms_medium,
            threshold_characters=ctx.threshold_characters,
        )
        try:
            p4_sig = inspect.signature(p4_streamer)
            if not any(p.kind == inspect.Parameter.VAR_KEYWORD for p in p4_sig.parameters.values()):
                if "remote_comms_characters" not in p4_sig.parameters:
                    p4_kwargs.pop("remote_comms_characters", None)
                if "remote_comms_medium" not in p4_sig.parameters:
                    p4_kwargs.pop("remote_comms_medium", None)
                if "threshold_characters" not in p4_sig.parameters:
                    p4_kwargs.pop("threshold_characters", None)
        except (TypeError, ValueError):
            pass
        try:
            async with contextlib.aclosing(p4_streamer(**p4_kwargs)) as p4_it:
                async for item in p4_it:
                    if item["event"] == "actor_finished":
                        final_cognition = CognitionBlock.model_validate(item["data"]["cognition"])
                        final_prose = item["data"]["raw_prose"]
                    elif item["event"] == "cognition_complete":
                        if not cognition_emitted_to_sse:
                            cognition_emitted_to_sse = True
                            yield item
                    else:
                        if item["event"] == "prose_delta" and str(
                            item.get("data", {}).get("delta") or ""
                        ):
                            emitted_any_prose = True
                        yield item
            break
        except ContentFilterBlockedError:
            assert ctx.route_exec is not None
            if (
                p4_attempt == 0
                and not emitted_any_prose
                and not ctx.route_exec.decision.fallback_triggered
            ):
                fb_exec = resolve_fallback_rule(
                    ctx.routing_config,
                    default_actor=ctx.base_actor,
                    default_clerk=ctx.base_clerk,
                    fallback_reason="actor_content_filter",
                    prior_decision=ctx.route_exec.decision,
                )
                if fb_exec is not None and not profiles_match(
                    fb_exec.actor_profile, ctx.eff_actor
                ):
                    ctx.route_exec = fb_exec
                    ctx.eff_actor = fb_exec.actor_profile
                    ctx.eff_clerk = fb_exec.clerk_profile
                    fb_ctx_ceiling, fb_reserved_out = ceiling_fn(
                        ctx.eff_actor, provider_store=ctx.provider_store
                    )
                    messages = _assemble_p4_messages(
                        ctx, fb_ctx_ceiling, fb_reserved_out, fb_exec.prompt_addendum
                    )
                    yield {
                        "event": "routing_decision",
                        "data": ctx.route_exec.decision.model_dump(),
                    }
                    continue
            raise

    yield _persist_provisional_turn_node(
        ctx,
        final_cognition=final_cognition,
        final_prose=final_prose,
        is_sentinel_scene=is_sentinel_scene,
    )
