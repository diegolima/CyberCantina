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
    resolve_roll_for_character,
)
from app.engine.clerk.actor_disclosures import snapshot_preservation_fields
from app.engine.clerk.inventory_reconcile import apply_npc_inventory_clerk_ops
from app.engine.clerk.context import (
    ClerkTurnContext,
    canonicalize_clerk_char_relational_events,
)
from app.engine.clerk.item_transfers import (
    apply_npc_validated_transfers,
    materialize_location_drops_and_unclaimed_props,
)
from app.engine.clerk.objectives import (
    is_character_objective_disrupted,
    resolve_post_turn_arc_objective,
)
from app.engine.clerk.remote_comms import reconcile_remote_comms_characters
from app.engine.clerk.threshold import reconcile_threshold_characters
from app.engine.mentions import MentionTargetScope
from app.schemas.actor_identity import is_legacy_player_sentinel, resolve_legacy_actor_key_map
from app.schemas.affective import AffectiveCareState, VisibilityScope
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    ItemInstance,
    normalize_item_key,
)
from app.schemas.physical import resolve_post_turn_physical_state


def _eff_primary_id(ctx: ClerkTurnContext) -> str:
    return ctx.effective_pov_actor_id() or "user"


def _allowed_rel_targets(ctx: ClerkTurnContext, char_id: str) -> set[str]:
    eff_primary = _eff_primary_id(ctx)
    is_persona_pov = ctx.is_persona_pov()
    return {
        eff_primary,
        *(
            p.id
            for p in ctx.known_participants
            if p.id != char_id
            and p.id != eff_primary
            and not (is_persona_pov and p.character_scope == "campaign_persona")
        ),
    }


def _reconcile_narrator_characters(ctx: ClerkTurnContext) -> None:
    eff_primary = _eff_primary_id(ctx)
    for ch in ctx.scene_characters:
        prev_st = ctx.prev_states_by_char[ch.id]
        allowed_targets = _allowed_rel_targets(ctx, ch.id)
        prior_care = ensure_snapshot_care_state(
            prev_st,
            ch.baseline_psyche,
            elapsed_minutes=ctx.prior_elapsed,
            allowed_target_ids=allowed_targets,
            primary_target_id=eff_primary,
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
                k: v
                for k, v in resolve_legacy_actor_key_map(
                    prev_st.relationship_notes, eff_primary
                ).items()
                if k in allowed_targets
            },
            equipped=list(prev_st.equipped),
            inventory=list(prev_st.inventory),
            **snapshot_preservation_fields(prev_st),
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
    donor_pool: list[tuple[str, ItemInstance]],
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
    eff_primary = _eff_primary_id(ctx)
    allowed_rel_targets = _allowed_rel_targets(ctx, ch.id)
    prev_rel = resolve_legacy_actor_key_map(prev_st.relationship_notes, eff_primary)
    upd_rel = {
        (eff_primary if is_legacy_player_sentinel(k) else k): v
        for k, v in c_delta.stance_updates.items()
    }
    merged_rel = {
        k: v
        for k, v in {**prev_rel, **upd_rel}.items()
        if k in allowed_rel_targets
    }
    if ctx.inventory_clerk_ran:
        new_equipped, new_inventory = apply_npc_inventory_clerk_ops(
            ctx, ch.id, prev_st.equipped, prev_st.inventory
        )
    else:
        new_equipped, new_inventory = apply_character_inventory_delta(
            existing_equipped=prev_st.equipped,
            existing_inventory=prev_st.inventory,
            delta=c_delta,
            donor_pool=donor_pool,
            recipient_id=ch.id,
        )
        new_equipped, new_inventory = apply_npc_validated_transfers(
            ctx, ch.id, new_equipped, new_inventory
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
        primary_target_id=eff_primary,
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
        **snapshot_preservation_fields(prev_st),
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
    donor_pool: list[tuple[str, ItemInstance]],
    scene_ids: set[str],
) -> tuple[CharacterStateSnapshot, AffectiveCareState, str, list[ResolvedWitnessEvent]]:
    prev_st = ctx.prev_states_by_char[ch.id]
    base_snap, char_loc_id = _prepare_single_char_snapshot(ctx, ch, donor_pool=donor_pool)
    c_delta = ctx.char_deltas[ch.id]
    char_roll = resolve_roll_for_character(ctx.completed_turn.pre_turn, ch.id)
    char_cog = (ctx.completed_turn.cognitions or {}).get(ch.id) or (
        ctx.completed_turn.cognition if ch.id == ctx.completed_turn.actor_id else None
    )

    eff_primary = _eff_primary_id(ctx)
    rel_allowed_targets = {eff_primary} | (scene_ids - {ch.id})
    c_delta = canonicalize_clerk_char_relational_events(
        ctx, ch, c_delta, allowed_target_ids=rel_allowed_targets, primary_target_id=eff_primary
    )
    vis_ceiling: dict[str, VisibilityScope] = {
        tid: "public_room" for tid in (scene_ids | {eff_primary}) if tid != ch.id
    }
    w_entry = ctx.decomposed_msg.whispers_by_character_id.get(ch.id)
    if w_entry is not None:
        if w_entry.target_scope == MentionTargetScope.REMOTE:
            vis_ceiling[eff_primary] = "remote_comm"
        elif not ctx.decomposed_msg.public_text.strip() or (
            w_entry.sensory_parts and not w_entry.speech_parts
        ):
            vis_ceiling[eff_primary] = "local_whisper"

    if ctx.inventory_clerk_ran:
        seized_from_me = tuple(
            eff_primary if w == "player" else w
            for w in ctx.seized_from_me_by_holder.get(ch.id, ())
        )
    else:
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
        primary_target_id=eff_primary,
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
        allowed_target_ids=rel_allowed_targets,
        character_name_map=ctx.char_name_map,
        character_aliases_map=ctx.char_aliases_map,
        primary_target_id=eff_primary,
    )
    return base_snap, post_care, char_loc_id, witness_evs


def reconcile_character_states_with_care(ctx: ClerkTurnContext) -> None:
    """Reconcile per-character snapshots via CARE solver, witness coupling, and remote comms."""
    ctx.updated_states_by_char = {}
    ctx.physical_reset_reasons = {}
    ctx.objective_transitions = {}
    if ctx.is_narrator_turn:
        _reconcile_narrator_characters(ctx)
        return

    donor_pool = (
        []
        if ctx.inventory_clerk_ran
        else collect_relinquished_item_instances(
            scene_characters=ctx.scene_characters,
            prev_states_by_char=ctx.prev_states_by_char,
            character_deltas=ctx.char_deltas,
        )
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
        primary_target_id=ctx.effective_pov_actor_id() or "user",
    )
    for ch in ctx.scene_characters:
        ctx.updated_states_by_char[ch.id] = materialize_snapshot_with_care(
            base_snaps_by_char[ch.id],
            coupled_care_by_char[ch.id],
        )

    reconcile_remote_comms_characters(ctx)
    reconcile_threshold_characters(ctx)
    materialize_location_drops_and_unclaimed_props(ctx, donor_pool)
