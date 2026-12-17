"""Phase 5 clerk helpers for dispatching and reconciling remote_comms participants."""

from __future__ import annotations

from collections.abc import Sequence

from app.engine.affective_engine import (
    MechanicalTurnSignals,
    ensure_snapshot_care_state,
    materialize_snapshot_with_care,
    resolve_post_turn_care_state,
)
from app.engine.character_agent import (
    heuristic_character_agent_delta,
    resolve_roll_for_character,
    run_remote_character_post_turn_agent,
)
from app.engine.clerk.actor_disclosures import snapshot_preservation_fields
from app.engine.clerk.context import (
    ClerkTurnContext,
    canonicalize_clerk_char_relational_events,
)
from app.engine.clerk.memories import _extract_heuristic_character_memories
from app.engine.clerk.objectives import (
    is_character_objective_disrupted,
    resolve_post_turn_arc_objective,
)
from app.engine.phase2_context import (
    format_remote_location_label,
    resolve_character_previous_state,
)
from app.schemas.actor_identity import is_legacy_player_sentinel, resolve_legacy_actor_key_map
from app.schemas.character import CharacterRecord, CharacterStateSnapshot
from app.schemas.turn import CharacterAgentDelta, Phase4ProgressEvent, TurnNodeRecord


def resolve_clerk_remote_comms_characters(ctx: ClerkTurnContext) -> None:
    """Resolve Phase 5 remote_comms characters from persisted `pre_turn.remote_comms_character_ids`."""
    if ctx.is_narrator_turn:
        ctx.remote_comms_characters = []
        return
    remote_ids = list(
        getattr(ctx.completed_turn.pre_turn, "remote_comms_character_ids", ()) or ()
    )
    if not remote_ids:
        ctx.remote_comms_characters = []
        return
    scene_ids = {c.id for c in ctx.scene_characters}
    part_by_id = {c.id: c for c in ctx.known_participants}
    resolved: list[CharacterRecord] = []
    seen: set[str] = set()
    for cid in remote_ids:
        if cid in scene_ids or cid in seen:
            continue
        ch = part_by_id.get(cid)
        if ch is not None:
            resolved.append(ch)
            seen.add(cid)
    ctx.remote_comms_characters = resolved


def hydrate_remote_comms_context(
    ctx: ClerkTurnContext,
    prior_turns: Sequence[TurnNodeRecord],
    valid_turn_ids: set[str],
) -> None:
    """Hydrate pre-turn snapshots (preserving off-site locations) and memory shards for remote targets."""
    completed_states = ctx.completed_turn.character_states or {}
    for ch in ctx.remote_comms_characters:
        fallback_loc = (
            completed_states[ch.id].current_location_id
            if ch.id in completed_states
            else (ch.default_starting_location_id or ctx.active_location.id)
        )
        ctx.prev_states_by_char[ch.id] = resolve_character_previous_state(
            list(prior_turns), ch, fallback_loc
        )
        raw_shards = ctx.repo.get_raw_campaign_character_memories(ctx.campaign_id, ch.id)
        ctx.raw_shards_by_char[ch.id] = raw_shards
        ctx.active_shards_by_char[ch.id] = [
            s for s in raw_shards if ctx.repo._is_shard_active_on_branch(s, valid_turn_ids)
        ]


async def run_remote_char_agent_entry(
    ctx: ClerkTurnContext,
    ch: CharacterRecord,
) -> tuple[str, CharacterAgentDelta]:
    """Execute one remote_comms Phase 5 character agent and emit `channel='remote_comms'` events."""
    await ctx.emit_progress(
        Phase4ProgressEvent(
            event="phase4_agent_start",
            turn_id=ctx.completed_turn.id,
            agent_key=ch.id,
            kind="character",
            label=ch.name,
            channel="remote_comms",
        )
    )
    try:
        prev_st = ctx.prev_states_by_char[ch.id]
        loc_label = format_remote_location_label(
            ch.id,
            prev_st,
            ctx.completed_turn.world_snapshot.parties,
            ctx.world_for_secrets,
        )
        eff_primary = ctx.effective_pov_actor_id() or "user"
        c_delta = await run_remote_character_post_turn_agent(
            character=ch,
            prev_state=prev_st,
            completed_turn=ctx.completed_turn,
            active_location=ctx.active_location,
            location_label=loc_label,
            all_participants=ctx.known_participants,
            active_shards=ctx.active_shards_by_char.get(ch.id, []),
            profile=ctx.clerk_prof,
            prompt_template=ctx.character_post_turn_prompt_template,
            extracted_memories_fn=_extract_heuristic_character_memories,
            persona_name=ctx.eff_persona_name,
            decomposed_message=ctx.decomposed_msg,
            campaign_elapsed_minutes=ctx.prior_elapsed,
            world_time_label=ctx.current_time_str,
            is_mixed_room=bool(ctx.scene_characters) or len(ctx.remote_comms_characters) > 1,
            remote_comms_medium=ctx.remote_comms_medium,
            primary_target_id=eff_primary,
            persona_character_id=ctx.persona_character_id,
        )
        await ctx.emit_progress(
            Phase4ProgressEvent(
                event="phase4_agent_complete",
                turn_id=ctx.completed_turn.id,
                agent_key=ch.id,
                kind="character",
                label=ch.name,
                channel="remote_comms",
                character_delta=c_delta,
            )
        )
        return ch.id, c_delta
    except Exception:
        await ctx.emit_progress(
            Phase4ProgressEvent(
                event="phase4_agent_error",
                turn_id=ctx.completed_turn.id,
                agent_key=ch.id,
                kind="character",
                label=ch.name,
                channel="remote_comms",
                error="Remote character state update failed.",
            )
        )
        raise


def _apply_uncovered_remote_whisper_fallback(
    ctx: ClerkTurnContext,
    already_handled_ids: set[str],
) -> None:
    """Fallback CARE update when Phase 5 is invoked directly in legacy tests without Phase 1 IDs."""
    if not ctx.decomposed_msg.remote_whispers:
        return
    pre = ctx.completed_turn.pre_turn
    if (
        pre.remote_comms_character_ids
        or pre.remote_comms_overflow_names
        or pre.threshold_target_character_ids
        or pre.threshold_target_location_id
    ):
        # Phase 1 already resolved the capped remote/threshold tier; never touch overflow targets (FR-2).
        return
    threshold_ids = {c.id for c in ctx.threshold_characters}
    participants_by_id = {p.id: p for p in ctx.known_participants}
    for rw in ctx.decomposed_msg.remote_whispers:
        rem_char = participants_by_id.get(rw.character_id)
        if (
            rem_char is None
            or rem_char.id in ctx.updated_states_by_char
            or rem_char.id in already_handled_ids
            or rem_char.id in threshold_ids
        ):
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
        ).model_copy(
            update={
                "items_equipped": [],
                "items_unequipped": [],
                "items_obtained": [],
                "items_removed": [],
                "items_consumed": [],
                "location_transition": "stay_here",
                "target_location_id": None,
            }
        )
        eff_primary = ctx.effective_pov_actor_id() or "user"
        rem_allowed = {eff_primary, *(p.id for p in ctx.known_participants if p.id != rem_char.id)}
        rem_prior_care = ensure_snapshot_care_state(
            rem_prev,
            rem_char.baseline_psyche,
            elapsed_minutes=ctx.prior_elapsed,
            allowed_target_ids=rem_allowed,
            primary_target_id=eff_primary,
        )
        rem_post_care, _ = resolve_post_turn_care_state(
            rem_prior_care,
            psyche=rem_char.baseline_psyche,
            delta=rem_delta,
            cognition_impulse=None,
            signals=MechanicalTurnSignals(visibility_ceiling_by_target={eff_primary: "remote_comm"}),
            turn_elapsed_minutes=ctx.turn_elapsed,
            target_elapsed_minutes=ctx.new_campaign_elapsed,
            self_id=rem_char.id,
            self_name=rem_char.name,
            persona_name=ctx.eff_persona_name,
            allowed_target_ids={eff_primary},
            character_name_map=ctx.char_name_map,
            character_aliases_map=ctx.char_aliases_map,
            primary_target_id=eff_primary,
        )
        rem_snap = rem_prev.model_copy(
            update={
                "turn_id": ctx.completed_turn.id,
                "relationship_notes": {
                    k: v
                    for k, v in resolve_legacy_actor_key_map(
                        rem_prev.relationship_notes, eff_primary
                    ).items()
                    if k in rem_allowed
                },
            }
        )
        ctx.updated_states_by_char[rem_char.id] = materialize_snapshot_with_care(
            rem_snap, rem_post_care
        )


def reconcile_remote_comms_characters(ctx: ClerkTurnContext) -> None:
    """Reconcile CARE (`remote_comm`), arc objectives, want/plan, notes, and recaps for remote targets."""
    ctx.remote_comms_recaps = {}
    handled_ids: set[str] = set()
    scene_ids = {c.id for c in ctx.scene_characters}

    for ch in ctx.remote_comms_characters:
        if ch.id in scene_ids:
            continue
        handled_ids.add(ch.id)
        prev_st = ctx.prev_states_by_char[ch.id]
        c_delta = ctx.char_deltas.get(ch.id)
        if c_delta is None:
            c_delta = CharacterAgentDelta(
                mood_label=prev_st.mood_label,
                location_transition="stay_here",
            )
            ctx.char_deltas[ch.id] = c_delta

        c_delta = c_delta.model_copy(
            update={
                "items_equipped": [],
                "items_unequipped": [],
                "items_obtained": [],
                "items_removed": [],
                "items_consumed": [],
                "location_transition": "stay_here",
                "target_location_id": None,
                "physical_stance": prev_st.physical_stance,
                "physical_context": prev_st.physical_context,
            }
        )
        char_cog = (ctx.completed_turn.cognitions or {}).get(ch.id)
        char_roll = resolve_roll_for_character(ctx.completed_turn.pre_turn, ch.id)
        disruption_triggered = is_character_objective_disrupted(
            c_delta,
            major_event_fired=False,
        )
        next_arc_objective, obj_transition, cleaned_obj_delta = resolve_post_turn_arc_objective(
            prev_st.arc_objective,
            c_delta,
            turn_depth=ctx.completed_turn.depth_index,
            disruption_triggered=disruption_triggered,
            roll_outcome=char_roll.outcome_tier if char_roll else None,
        )
        ctx.char_deltas[ch.id] = cleaned_obj_delta
        if obj_transition is not None:
            ctx.objective_transitions[ch.id] = obj_transition

        if cleaned_obj_delta.remote_comms_recap:
            ctx.remote_comms_recaps[ch.id] = cleaned_obj_delta.remote_comms_recap

        eff_primary = ctx.effective_pov_actor_id() or "user"
        cleaned_obj_delta = canonicalize_clerk_char_relational_events(
            ctx, ch, cleaned_obj_delta, allowed_target_ids={eff_primary}, primary_target_id=eff_primary
        )
        allowed_targets = {eff_primary, *(p.id for p in ctx.known_participants if p.id != ch.id)}
        user_updates: dict[str, str] = {}
        for k, v in cleaned_obj_delta.stance_updates.items():
            if k == eff_primary or is_legacy_player_sentinel(k):
                user_updates[eff_primary] = v
        prev_rel = resolve_legacy_actor_key_map(prev_st.relationship_notes, eff_primary)
        merged_rel = {
            k: v
            for k, v in {**prev_rel, **user_updates}.items()
            if k in allowed_targets
        }
        new_want = cleaned_obj_delta.updated_want or (
            char_cog.want
            if (char_cog and char_cog.want and not char_cog.skipped)
            else prev_st.active_want
        )
        new_plan = (
            char_cog.plan
            if (char_cog and char_cog.plan and not char_cog.skipped)
            else prev_st.active_plan
        )
        prior_care = ensure_snapshot_care_state(
            prev_st,
            ch.baseline_psyche,
            elapsed_minutes=ctx.prior_elapsed,
            allowed_target_ids=allowed_targets,
            primary_target_id=eff_primary,
        )
        signals = MechanicalTurnSignals(
            roll_outcome=char_roll.outcome_tier if char_roll else None,
            roll_check_role=char_roll.check_role if char_roll else None,
            extracted_memories=tuple(cleaned_obj_delta.new_memories),
            visibility_ceiling_by_target={eff_primary: "remote_comm"},
        )
        cog_imp = (
            char_cog.to_feeling_impulse()
            if (char_cog and not char_cog.skipped)
            else None
        )
        post_care, _ = resolve_post_turn_care_state(
            prior_care,
            psyche=ch.baseline_psyche,
            delta=cleaned_obj_delta,
            cognition_impulse=cog_imp,
            signals=signals,
            turn_elapsed_minutes=ctx.turn_elapsed,
            target_elapsed_minutes=ctx.new_campaign_elapsed,
            self_id=ch.id,
            self_name=ch.name,
            persona_name=ctx.eff_persona_name,
            allowed_target_ids={eff_primary},
            character_name_map=ctx.char_name_map,
            character_aliases_map=ctx.char_aliases_map,
            primary_target_id=eff_primary,
        )
        base_snap = CharacterStateSnapshot(
            turn_id=ctx.completed_turn.id,
            character_id=ch.id,
            current_location_id=prev_st.current_location_id,
            mood_label=cleaned_obj_delta.mood_label,
            valence=prev_st.valence,
            arousal=prev_st.arousal,
            active_want=new_want,
            active_plan=new_plan,
            arc_objective=next_arc_objective,
            movement_plan=prev_st.movement_plan,
            relationship_notes=merged_rel,
            equipped=list(prev_st.equipped),
            inventory=list(prev_st.inventory),
            **snapshot_preservation_fields(prev_st),
            physical_stance=prev_st.physical_stance,
            physical_context=prev_st.physical_context,
            join_meta=(
                prev_st.join_meta.without_pending_arrival_cue()
                if prev_st.join_meta is not None
                else None
            ),
        )
        ctx.updated_states_by_char[ch.id] = materialize_snapshot_with_care(base_snap, post_care)

    _apply_uncovered_remote_whisper_fallback(ctx, handled_ids)
