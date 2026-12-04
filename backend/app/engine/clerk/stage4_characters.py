"""Phase 5 clerk Stage 4A: CharacterStateSnapshot reconciliation via CARE solver & witness coupling."""

from __future__ import annotations

from app.engine.affective_engine import (
    MechanicalTurnSignals,
    ResolvedWitnessEvent,
    apply_co_present_witness_coupling,
    ensure_snapshot_care_state,
    materialize_snapshot_with_care,
    project_care_to_minute,
    resolve_post_turn_care_state,
)
from app.engine.character_agent import (
    apply_character_inventory_delta,
    collect_relinquished_item_instances,
    heuristic_character_agent_delta,
    resolve_roll_for_character,
)
from app.engine.clerk.context import ClerkTurnContext
from app.engine.clerk.objectives import (
    is_character_objective_disrupted,
    resolve_post_turn_arc_objective,
)
from app.engine.mentions import MentionTargetScope
from app.engine.phase2_context import resolve_character_previous_state
from app.schemas.affective import AffectiveCareState, VisibilityScope
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, normalize_item_key
from app.schemas.physical import resolve_post_turn_physical_state


def _allowed_rel_targets(ctx: ClerkTurnContext, char_id: str) -> set[str]:
    return {"user", *(p.id for p in ctx.known_participants if p.id != char_id)}


def _reconcile_narrator_characters(ctx: ClerkTurnContext) -> None:
    for ch in ctx.scene_characters:
        prev_st = ctx.prev_states_by_char[ch.id]
        allowed_targets = _allowed_rel_targets(ctx, ch.id)
        prior_care = ensure_snapshot_care_state(
            prev_st,
            ch.baseline_psyche,
            elapsed_minutes=ctx.prior_elapsed,
            allowed_target_ids=allowed_targets,
        )
        projected_care = project_care_to_minute(
            prior_care,
            target_elapsed_minutes=ctx.new_campaign_elapsed,
            psyche=ch.baseline_psyche,
        )
        char_end_loc = ctx.resolved_end_locs.get(ch.id, prev_st.current_location_id)
        if ctx.is_static_describe:
            next_stance = prev_st.physical_stance
            next_ctx = prev_st.physical_context
            reset_reason = None
        else:
            char_idle_elapsed = max(
                ctx.turn_elapsed,
                ctx.new_campaign_elapsed - prior_care.state_elapsed_minutes,
            )
            next_stance, next_ctx, reset_reason = resolve_post_turn_physical_state(
                prev_st.physical_stance,
                prev_st.physical_context,
                prev_st.physical_stance,
                prev_st.physical_context,
                location_changed=(char_end_loc != prev_st.current_location_id),
                time_elapsed_minutes=char_idle_elapsed,
            )
        if reset_reason is not None:
            ctx.physical_reset_reasons[ch.id] = reset_reason
        base_snap = CharacterStateSnapshot(
            turn_id=ctx.completed_turn.id,
            character_id=ch.id,
            current_location_id=char_end_loc,
            mood_label=prev_st.mood_label,
            valence=prev_st.valence,
            arousal=prev_st.arousal,
            active_want=prev_st.active_want,
            active_plan=prev_st.active_plan,
            arc_objective=prev_st.arc_objective,
            movement_plan=prev_st.movement_plan,
            relationship_notes={
                k: v for k, v in prev_st.relationship_notes.items() if k in allowed_targets
            },
            equipped=list(prev_st.equipped),
            inventory=list(prev_st.inventory),
            unlocked_persona_keys=list(prev_st.unlocked_persona_keys),
            persona_knowledge_provenance=dict(prev_st.persona_knowledge_provenance),
            care_state=projected_care,
            physical_stance=next_stance,
            physical_context=next_ctx,
            join_meta=(
                prev_st.join_meta.without_pending_arrival_cue()
                if prev_st.join_meta is not None
                else None
            ),
        )
        ctx.updated_states_by_char[ch.id] = (
            base_snap
            if ctx.turn_elapsed == 0
            else materialize_snapshot_with_care(base_snap, projected_care)
        )


def _prepare_single_char_snapshot(
    ctx: ClerkTurnContext,
    ch: CharacterRecord,
    *,
    donor_pool: dict[str, list],
) -> tuple[CharacterStateSnapshot, str]:
    prev_st = ctx.prev_states_by_char[ch.id]
    c_delta = ctx.char_deltas[ch.id]

    char_loc_id = ctx.resolved_end_locs.get(ch.id, ctx.active_location.id)
    if char_loc_id == ctx.active_location.id:
        c_delta = c_delta.model_copy(
            update={"location_transition": "stay_here", "target_location_id": None}
        )
    elif ctx.location_changed and char_loc_id == ctx.new_location_id:
        c_delta = c_delta.model_copy(
            update={"location_transition": "follow_player", "target_location_id": None}
        )
    else:
        c_delta = c_delta.model_copy(
            update={"location_transition": "move_to_neighbor", "target_location_id": char_loc_id}
        )
    ctx.char_deltas[ch.id] = c_delta

    char_cog = (ctx.completed_turn.cognitions or {}).get(ch.id) or (
        ctx.completed_turn.cognition if ch.id == ctx.completed_turn.actor_id else None
    )
    if c_delta.updated_want and c_delta.updated_want.strip():
        new_want = c_delta.updated_want.strip()
    elif char_cog and char_cog.want and not char_cog.skipped:
        new_want = char_cog.want
    else:
        new_want = prev_st.active_want

    new_plan = (
        char_cog.plan
        if (char_cog and char_cog.plan and not char_cog.skipped)
        else prev_st.active_plan
    )
    allowed_rel_targets = _allowed_rel_targets(ctx, ch.id)
    merged_rel = {
        k: v
        for k, v in {**prev_st.relationship_notes, **c_delta.stance_updates}.items()
        if k in allowed_rel_targets
    }
    new_equipped, new_inventory = apply_character_inventory_delta(
        existing_equipped=prev_st.equipped,
        existing_inventory=prev_st.inventory,
        delta=c_delta,
        donor_pool=donor_pool,
        recipient_id=ch.id,
    )
    for claimed_prop in ctx.claimed_props_by_holder.get(ch.id, ()):
        claimed_item = claimed_prop.to_item_instance()
        claimed_key = normalize_item_key(claimed_item.name)
        if all(
            it.id != claimed_item.id and normalize_item_key(it.name) != claimed_key
            for it in new_inventory
        ):
            new_inventory.append(claimed_item)

    prev_care_for_idle = ensure_snapshot_care_state(
        prev_st,
        ch.baseline_psyche,
        elapsed_minutes=ctx.prior_elapsed,
        allowed_target_ids=allowed_rel_targets,
    )
    char_idle_elapsed = max(
        ctx.turn_elapsed,
        ctx.new_campaign_elapsed - prev_care_for_idle.state_elapsed_minutes,
    )
    next_stance, next_ctx, char_reset_reason = resolve_post_turn_physical_state(
        prev_st.physical_stance,
        prev_st.physical_context,
        c_delta.physical_stance,
        c_delta.physical_context,
        location_changed=(
            char_loc_id != prev_st.current_location_id
            or ch.id in ctx.excused_in_transit_char_ids
        ),
        time_elapsed_minutes=char_idle_elapsed,
    )
    if char_reset_reason is not None:
        ctx.physical_reset_reasons[ch.id] = char_reset_reason
    ctx.char_deltas[ch.id] = ctx.char_deltas[ch.id].model_copy(
        update={"physical_stance": next_stance, "physical_context": next_ctx}
    )

    char_roll = resolve_roll_for_character(ctx.completed_turn.pre_turn, ch.id)
    disruption_triggered = is_character_objective_disrupted(
        ctx.char_deltas[ch.id],
        major_event_fired=(ctx.world_delta.major_event is not None),
    )
    next_arc_objective, obj_transition, cleaned_obj_delta = resolve_post_turn_arc_objective(
        prev_st.arc_objective,
        ctx.char_deltas[ch.id],
        turn_depth=ctx.completed_turn.depth_index,
        disruption_triggered=disruption_triggered,
        roll_outcome=char_roll.outcome_tier if char_roll else None,
    )
    ctx.char_deltas[ch.id] = cleaned_obj_delta
    if obj_transition is not None:
        ctx.objective_transitions[ch.id] = obj_transition

    base_snap = CharacterStateSnapshot(
        turn_id=ctx.completed_turn.id,
        character_id=ch.id,
        current_location_id=char_loc_id,
        mood_label=ctx.char_deltas[ch.id].mood_label,
        valence=prev_st.valence,
        arousal=prev_st.arousal,
        active_want=new_want,
        active_plan=new_plan,
        arc_objective=next_arc_objective,
        movement_plan=prev_st.movement_plan,
        relationship_notes=merged_rel,
        equipped=new_equipped,
        inventory=new_inventory,
        unlocked_persona_keys=list(prev_st.unlocked_persona_keys),
        persona_knowledge_provenance=dict(prev_st.persona_knowledge_provenance),
        physical_stance=next_stance,
        physical_context=next_ctx,
        join_meta=(
            prev_st.join_meta.without_pending_arrival_cue()
            if prev_st.join_meta is not None
            else None
        ),
    )
    return base_snap, char_loc_id


def _reconcile_single_scene_character(
    ctx: ClerkTurnContext,
    ch: CharacterRecord,
    *,
    donor_pool: dict[str, list],
    scene_ids: set[str],
) -> tuple[CharacterStateSnapshot, AffectiveCareState, str, list[ResolvedWitnessEvent]]:
    prev_st = ctx.prev_states_by_char[ch.id]
    base_snap, char_loc_id = _prepare_single_char_snapshot(ctx, ch, donor_pool=donor_pool)
    c_delta = ctx.char_deltas[ch.id]
    char_roll = resolve_roll_for_character(ctx.completed_turn.pre_turn, ch.id)
    char_cog = (ctx.completed_turn.cognitions or {}).get(ch.id) or (
        ctx.completed_turn.cognition if ch.id == ctx.completed_turn.actor_id else None
    )

    vis_ceiling: dict[str, VisibilityScope] = {
        tid: "public_room" for tid in (scene_ids | {"user"}) if tid != ch.id
    }
    w_entry = ctx.decomposed_msg.whispers_by_character_id.get(ch.id)
    if w_entry is not None:
        if w_entry.target_scope == MentionTargetScope.REMOTE:
            vis_ceiling["user"] = "remote_comm"
        elif not ctx.decomposed_msg.public_text.strip() or (
            w_entry.sensory_parts and not w_entry.speech_parts
        ):
            vis_ceiling["user"] = "local_whisper"

    seized_from_me = tuple(
        r.winner_id
        for r in ctx.arbitration_rulings
        if r.reason == "unrelinquished_transfer"
        and r.prior_holder_id == ch.id
        and r.winner_id not in ("none", ch.id)
    )
    signals = MechanicalTurnSignals(
        roll_outcome=char_roll.outcome_tier if char_roll else None,
        roll_check_role=char_roll.check_role if char_roll else None,
        seized_from_me_by=seized_from_me,
        extracted_memories=tuple(c_delta.new_memories),
        visibility_ceiling_by_target=vis_ceiling,
    )
    cog_imp = (
        char_cog.to_feeling_impulse() if (char_cog and not char_cog.skipped) else None
    )
    prior_care = ensure_snapshot_care_state(
        prev_st,
        ch.baseline_psyche,
        elapsed_minutes=ctx.prior_elapsed,
        allowed_target_ids=_allowed_rel_targets(ctx, ch.id),
    )
    post_care, witness_evs = resolve_post_turn_care_state(
        prior_care,
        psyche=ch.baseline_psyche,
        delta=c_delta,
        cognition_impulse=cog_imp,
        signals=signals,
        turn_elapsed_minutes=ctx.turn_elapsed,
        target_elapsed_minutes=ctx.new_campaign_elapsed,
        self_id=ch.id,
        self_name=ch.name,
        persona_name=ctx.eff_persona_name,
        allowed_target_ids={"user"} | (scene_ids - {ch.id}),
        character_name_map=ctx.char_name_map,
    )
    return base_snap, post_care, char_loc_id, witness_evs


def _apply_remote_whisper_care_updates(ctx: ClerkTurnContext) -> None:
    if not ctx.decomposed_msg.remote_whispers:
        return
    participants_by_id = {p.id: p for p in ctx.known_participants}
    for rw in ctx.decomposed_msg.remote_whispers:
        rem_char = participants_by_id.get(rw.character_id)
        if rem_char is None or rem_char.id in ctx.updated_states_by_char:
            continue
        rem_prev = resolve_character_previous_state(
            ctx.prior_branch_turns, rem_char, ctx.active_location.id
        )
        rem_visible_msg = "\n".join(rw.raw_lines)
        rem_delta = heuristic_character_agent_delta(
            character=rem_char,
            prev_state=rem_prev,
            completed_turn=ctx.completed_turn.model_copy(update={"raw_prose": ""}),
            active_location=ctx.active_location,
            neighbors=[],
            present_characters=[rem_char],
            user_message_override=rem_visible_msg,
        )
        rem_delta = rem_delta.model_copy(
            update={
                "items_equipped": [],
                "items_unequipped": [],
                "items_obtained": [],
                "items_removed": [],
                "location_transition": "stay_here",
                "target_location_id": None,
            }
        )
        rem_allowed = _allowed_rel_targets(ctx, rem_char.id)
        rem_prior_care = ensure_snapshot_care_state(
            rem_prev,
            rem_char.baseline_psyche,
            elapsed_minutes=ctx.prior_elapsed,
            allowed_target_ids=rem_allowed,
        )
        rem_post_care, _ = resolve_post_turn_care_state(
            rem_prior_care,
            psyche=rem_char.baseline_psyche,
            delta=rem_delta,
            cognition_impulse=None,
            signals=MechanicalTurnSignals(visibility_ceiling_by_target={"user": "remote_comm"}),
            turn_elapsed_minutes=ctx.turn_elapsed,
            target_elapsed_minutes=ctx.new_campaign_elapsed,
            self_id=rem_char.id,
            self_name=rem_char.name,
            persona_name=ctx.eff_persona_name,
            allowed_target_ids={"user"},
            character_name_map=ctx.char_name_map,
        )
        rem_snap = rem_prev.model_copy(
            update={
                "turn_id": ctx.completed_turn.id,
                "relationship_notes": {
                    k: v
                    for k, v in rem_prev.relationship_notes.items()
                    if k in rem_allowed
                },
            }
        )
        ctx.updated_states_by_char[rem_char.id] = materialize_snapshot_with_care(
            rem_snap, rem_post_care
        )


def reconcile_character_states_with_care(ctx: ClerkTurnContext) -> None:
    """Reconcile per-character snapshots via CARE solver, witness coupling, and remote whispers."""
    ctx.updated_states_by_char = {}
    ctx.physical_reset_reasons = {}
    ctx.objective_transitions = {}
    if ctx.is_narrator_turn:
        _reconcile_narrator_characters(ctx)
        return

    donor_pool = collect_relinquished_item_instances(
        scene_characters=ctx.scene_characters,
        prev_states_by_char=ctx.prev_states_by_char,
        character_deltas=ctx.char_deltas,
    )
    base_snaps_by_char: dict[str, CharacterStateSnapshot] = {}
    post_care_by_char: dict[str, AffectiveCareState] = {}
    end_loc_by_char: dict[str, str] = {}
    all_public_witness_events: list[ResolvedWitnessEvent] = []
    scene_ids = {c.id for c in ctx.scene_characters}

    for ch in ctx.scene_characters:
        base_snap, post_care, char_loc_id, witness_evs = _reconcile_single_scene_character(
            ctx, ch, donor_pool=donor_pool, scene_ids=scene_ids
        )
        base_snaps_by_char[ch.id] = base_snap
        post_care_by_char[ch.id] = post_care
        end_loc_by_char[ch.id] = char_loc_id
        all_public_witness_events.extend(witness_evs)

    co_present_throughout_ids = {
        cid
        for cid, end_loc in end_loc_by_char.items()
        if end_loc == ctx.new_location_id and cid not in ctx.excused_in_transit_char_ids
    }
    coupled_care_by_char = apply_co_present_witness_coupling(
        post_care_by_char,
        psyches_by_char={c.id: c.baseline_psyche for c in ctx.scene_characters},
        public_events=all_public_witness_events,
        co_present_throughout_ids=co_present_throughout_ids,
    )
    for ch in ctx.scene_characters:
        ctx.updated_states_by_char[ch.id] = materialize_snapshot_with_care(
            base_snaps_by_char[ch.id],
            coupled_care_by_char[ch.id],
        )

    _apply_remote_whisper_care_updates(ctx)
