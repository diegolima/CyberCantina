"""Phase 5 clerk helpers for threshold characters, two-hook door enforcement, and admissions."""

from __future__ import annotations

from collections.abc import Coroutine
import re
from typing import Any

from app.config import settings
from app.engine.affective_engine import (
    MechanicalTurnSignals,
    ensure_snapshot_care_state,
    materialize_snapshot_with_care,
    project_care_to_minute,
    resolve_post_turn_care_state,
)
from app.engine.character_agent import (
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
from app.engine.movement import collect_waiting_threshold_visitors, reroute_movement_plan_after_relocation
from app.engine.phase2_context import (
    can_npc_open_threshold_edge,
    format_remote_location_label,
    resolve_character_previous_state,
)
from app.engine.spatial_access import (
    MultiOccupantDoorOutcome,
    resolve_actor_edge_access,
    resolve_multi_occupant_door_outcome,
    resolve_player_access_inputs,
)
from app.schemas.actor_identity import (
    is_controlled_actor,
    is_legacy_player_sentinel,
    party_contains_controlled_actor,
    resolve_legacy_actor_key_map,
)
from app.schemas.affective import VisibilityScope
from app.schemas.character import CharacterRecord, CharacterStateSnapshot
from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    PartyEventDelta,
    PartyRecord,
    is_plan_paused_in_party,
)
from app.schemas.spatial_links import directed_edge_key
from app.schemas.turn import (
    CharacterAgentDelta,
    Phase4ProgressEvent,
    Phase4RosterEntry,
    ResolvedSpatialAccessMutation,
    TurnNodeRecord,
)

_OFFLINE_ADMIT_PHRASE_RE = re.compile(
    r"\b(let\w*\s+(?:him|her|them|you|[a-z]+)\s+in|"
    r"come\s+(?:inside|on\s+in|in)\b|"
    r"open\w*\s+the\s+door\s+(?:for|to)\s+|"
    r"step\s+inside|wave\w*\s+(?:him|her|them|[a-z]+)\s+in|"
    r"admit\w*\s+(?:him|her|them|[a-z]+))\b",
    re.IGNORECASE,
)


def resolve_clerk_threshold_characters(ctx: ClerkTurnContext) -> None:
    """Resolve Phase 5 threshold characters from persisted `pre_turn.threshold_target_character_ids`."""
    if ctx.is_narrator_turn:
        ctx.threshold_characters = []
        return
    raw_ids = list(getattr(ctx.completed_turn.pre_turn, "threshold_target_character_ids", ()) or ())
    if not raw_ids:
        ctx.threshold_characters = []
        return
    scene_ids = {c.id for c in ctx.scene_characters}
    remote_ids = {c.id for c in ctx.remote_comms_characters}
    part_by_id = {c.id: c for c in ctx.known_participants}
    resolved: list[CharacterRecord] = []
    seen: set[str] = set()
    for cid in raw_ids:
        if cid in scene_ids or cid in remote_ids or cid in seen:
            continue
        ch = part_by_id.get(cid)
        if ch is not None:
            resolved.append(ch)
            seen.add(cid)
    ctx.threshold_characters = resolved


def append_threshold_roster_entries(
    ctx: ClerkTurnContext,
    roster: list[Phase4RosterEntry],
) -> None:
    """Append `channel='threshold'` entries to the Phase 4/5 roster."""
    if ctx.is_narrator_turn:
        return
    for tc in ctx.threshold_characters:
        roster.append(
            Phase4RosterEntry(
                agent_key=tc.id,
                kind="character",
                label=tc.name,
                channel="threshold",
            )
        )


def hydrate_threshold_context(
    ctx: ClerkTurnContext,
    prior_turns: list[TurnNodeRecord],
    valid_turn_ids: set[str],
) -> None:
    """Hydrate pre-turn snapshots and memory shards for engaged threshold targets."""
    completed_states = ctx.completed_turn.character_states or {}
    for ch in ctx.threshold_characters:
        fallback_loc = (
            completed_states[ch.id].current_location_id
            if ch.id in completed_states
            else (ch.default_starting_location_id or ctx.active_location.id)
        )
        ctx.prev_states_by_char[ch.id] = resolve_character_previous_state(
            prior_turns, ch, fallback_loc
        )
        raw_shards = ctx.repo.get_raw_campaign_character_memories(ctx.campaign_id, ch.id)
        ctx.raw_shards_by_char[ch.id] = raw_shards
        ctx.active_shards_by_char[ch.id] = [
            s for s in raw_shards if ctx.repo._is_shard_active_on_branch(s, valid_turn_ids)
        ]


def build_clerk_threshold_visitors_block(ctx: ClerkTurnContext) -> str:
    """List waiting threshold visitors with character IDs for World Clerk `admit_waiting_character_ids`."""
    if ctx.is_narrator_turn or ctx.world_for_secrets is None:
        return ""
    loc_names = {loc.id: loc.name for loc in ctx.world_for_secrets.locations}
    vis_nb_ids = {nb.destination.id for nb in ctx.neighbors}
    ws = ctx.completed_turn.world_snapshot
    visitors = collect_waiting_threshold_visitors(
        parties=ws.parties,
        character_states=ctx.completed_turn.character_states,
        character_names={c.id: c.name for c in ctx.known_participants},
        location_names=loc_names,
        active_location_id=ctx.active_location.id,
        visible_neighbor_ids=vis_nb_ids if vis_nb_ids else None,
        player_actor_id=ctx.effective_pov_actor_id(),
        persona_character_id=ctx.effective_controlled_persona_id(),
    )
    if not visitors:
        return ""
    eff_pov = ctx.effective_pov_actor_id()
    eff_ctrl_persona = ctx.effective_controlled_persona_id()
    lines: list[str] = []
    for vis in visitors:
        if vis.unit_kind == "party":
            party = next((p for p in (ws.parties or ()) if p.id == vis.unit_id), None)
            ids_str = (
                ", ".join(m for m in party.member_ids if not is_controlled_actor(m, eff_ctrl_persona, eff_pov))
                if party
                else vis.unit_id
            )
        else:
            ids_str = vis.unit_id
        lines.append(
            f"- {vis.unit_name} (eligible character_id(s): {ids_str}; staging in {vis.staging_location_name})"
        )
    return (
        "\nThreshold Visitors Waiting Outside Current Location (list eligible character_id(s) in "
        "`admit_waiting_character_ids` ONLY if clearly let inside on a one-time basis while keeping the door locked):\n"
        + "\n".join(lines)
        + "\n"
    )


async def run_threshold_char_agent_entry(
    ctx: ClerkTurnContext,
    ch: CharacterRecord,
) -> tuple[str, CharacterAgentDelta]:
    """Execute one Phase 5 character agent with `channel='threshold'`."""
    await ctx.emit_progress(
        Phase4ProgressEvent(
            event="phase4_agent_start",
            turn_id=ctx.completed_turn.id,
            agent_key=ch.id,
            kind="character",
            label=ch.name,
            channel="threshold",
        )
    )
    try:
        prev_st = ctx.prev_states_by_char[ch.id]
        loc_label = format_remote_location_label(
            ch.id, prev_st, ctx.completed_turn.world_snapshot.parties, ctx.world_for_secrets,
        )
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
            is_mixed_room=bool(ctx.scene_characters) or len(ctx.threshold_characters) > 1,
            remote_comms_medium="closed door / threshold",
        )
        # Never let character agents override Phase 3 `<door_decision>` placement.
        c_delta = c_delta.model_copy(
            update={"location_transition": "stay_here", "target_location_id": None}
        )
        await ctx.emit_progress(
            Phase4ProgressEvent(
                event="phase4_agent_complete",
                turn_id=ctx.completed_turn.id,
                agent_key=ch.id,
                kind="character",
                label=ch.name,
                channel="threshold",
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
                channel="threshold",
                error="Threshold character state update failed.",
            )
        )
        raise


def build_threshold_agent_tasks(
    ctx: ClerkTurnContext,
) -> list[Coroutine[Any, Any, tuple[str, CharacterAgentDelta]]]:
    """Return parallel Phase 5 coroutines for threshold characters."""
    return [run_threshold_char_agent_entry(ctx, tc) for tc in ctx.threshold_characters]


async def run_threshold_agents_sequential(ctx: ClerkTurnContext) -> None:
    """Sequentially run Phase 5 character agents for threshold characters."""
    for tc in ctx.threshold_characters:
        tcid, tc_delta = await run_threshold_char_agent_entry(ctx, tc)
        ctx.char_deltas[tcid] = tc_delta


def _compute_door_outcome_for_ctx(
    ctx: ClerkTurnContext,
    *,
    overrides: dict[str, bool] | None,
) -> MultiOccupantDoorOutcome:
    edges = ctx.world_rec.edges if ctx.world_rec is not None else (
        ctx.world_for_secrets.edges if ctx.world_for_secrets is not None else ()
    )
    cap_by_id: dict[str, bool] = {}
    order: list[str] = []
    for tc in ctx.threshold_characters:
        order.append(tc.id)
        prev_st = ctx.prev_states_by_char.get(tc.id) or (
            ctx.completed_turn.character_states or {}
        ).get(tc.id)
        npc_loc = prev_st.current_location_id if prev_st is not None else ctx.active_location.id
        cap_by_id[tc.id] = can_npc_open_threshold_edge(
            npc_location_id=npc_loc,
            player_location_id=ctx.active_location.id,
            npc_state=prev_st,
            edges=edges,
            edge_block_overrides=overrides,
        )
    return resolve_multi_occupant_door_outcome(
        ctx.completed_turn.cognitions or {},
        cap_by_id,
        participant_order=order,
    )


def apply_threshold_spatial_override_before_stage1(ctx: ClerkTurnContext) -> None:
    """Hook A: align `world_delta.transition_type` with Phase 3 `<door_decision>` before Stage 1."""
    if ctx.is_narrator_turn or not ctx.threshold_characters:
        return
    dest_id = getattr(ctx.completed_turn.pre_turn, "threshold_target_location_id", None)
    if not dest_id:
        return
    valid_nb_ids = {nb.destination.id for nb in ctx.neighbors}
    if dest_id not in valid_nb_ids:
        return

    ws = ctx.completed_turn.world_snapshot
    overrides = dict(ws.edge_block_overrides or {})
    outcome = _compute_door_outcome_for_ctx(ctx, overrides=overrides)
    target_nb = next((nb for nb in ctx.neighbors if nb.destination.id == dest_id), None)

    if outcome.winning_open_mode == "admit_once":
        ctx.world_delta.transition_type = "move_existing"
        ctx.world_delta.target_location_id = dest_id
        if target_nb is not None:
            ctx.world_delta.entered_location_name = target_nb.destination.name
        return

    if outcome.winning_open_mode == "unlock_door":
        matches_dest_name = bool(
            target_nb is not None
            and ctx.world_delta.entered_location_name
            and ctx.world_delta.entered_location_name.strip().lower()
            == target_nb.destination.name.strip().lower()
        )
        has_entry_intent = (
            ctx.world_delta.transition_type in ("move_existing", "connect_existing")
            and ctx.world_delta.target_location_id == dest_id
        ) or (
            ctx.completed_turn.pre_turn.spatial_intent == "move_known"
            and ctx.world_delta.target_location_id in (None, dest_id)
            and matches_dest_name
        )
        if has_entry_intent:
            ctx.world_delta.transition_type = "move_existing"
            ctx.world_delta.target_location_id = dest_id
            if target_nb is not None:
                ctx.world_delta.entered_location_name = target_nb.destination.name
        return

    # Closed door (talk_through_door / ignore_silent / step_out): never clip player through blocked door.
    if ctx.world_delta.transition_type == "move_existing" and ctx.world_delta.target_location_id == dest_id:
        has_unlock_mut = any(
            getattr(m, "kind", None) in ("world_unblocked", "bind_item_key")
            and getattr(m, "to_location_id", None) == dest_id
            for m in (getattr(ctx.world_delta, "spatial_access_mutations", None) or ())
        )
        if not has_unlock_mut and target_nb is not None:
            p_items, p_bypass, e_items, e_bypass = resolve_player_access_inputs(
                ctx.current_player_state,
                ctx.persona_snapshot if ctx.is_persona_pov() else None,
                ws.parties or (),
                ctx.prev_states_by_char,
                active_location_id=ctx.active_location.id,
                player_actor_id=ctx.effective_pov_actor_id(),
                persona_character_id=ctx.effective_controlled_persona_id(),
            )
            acc = resolve_actor_edge_access(
                ctx.active_location.id, dest_id, base_is_blocked=target_nb.is_blocked,
                edge_block_overrides=overrides, actor_items=p_items,
                actor_bypass_links=p_bypass, escort_items=e_items, escort_bypass_links=e_bypass,
            )
            if not acc.traversable:
                ctx.world_delta.transition_type = "stay"
                ctx.world_delta.target_location_id = None
                ctx.world_delta.entered_location_name = None


def reconcile_threshold_characters(ctx: ClerkTurnContext) -> None:
    """Reconcile CARE, arc objectives, want/plan, notes, and recaps for threshold participants."""
    ctx.threshold_recaps = {}
    scene_ids = {c.id for c in ctx.scene_characters}
    remote_ids = {c.id for c in ctx.remote_comms_characters}
    outcome = _compute_door_outcome_for_ctx(
        ctx,
        overrides=dict(ctx.completed_turn.world_snapshot.edge_block_overrides or {}),
    )
    door_opened = outcome.winning_open_mode in ("admit_once", "unlock_door")

    for ch in ctx.threshold_characters:
        if ch.id in scene_ids or ch.id in remote_ids:
            continue
        prev_st = ctx.prev_states_by_char[ch.id]
        c_delta = ctx.char_deltas.get(ch.id) or CharacterAgentDelta(
            mood_label=prev_st.mood_label, location_transition="stay_here"
        )
        c_delta = c_delta.model_copy(
            update={
                "items_equipped": [], "items_unequipped": [],
                "items_obtained": [], "items_removed": [], "items_consumed": [],
                "location_transition": "stay_here", "target_location_id": None,
                "physical_stance": prev_st.physical_stance,
                "physical_context": prev_st.physical_context,
            }
        )
        char_cog = (ctx.completed_turn.cognitions or {}).get(ch.id)
        char_roll = resolve_roll_for_character(ctx.completed_turn.pre_turn, ch.id)
        disrupted = is_character_objective_disrupted(c_delta, major_event_fired=False)
        next_arc, obj_tr, cleaned_delta = resolve_post_turn_arc_objective(
            prev_st.arc_objective, c_delta, turn_depth=ctx.completed_turn.depth_index,
            disruption_triggered=disrupted,
            roll_outcome=char_roll.outcome_tier if char_roll else None,
        )
        ctx.char_deltas[ch.id] = cleaned_delta
        if obj_tr is not None:
            ctx.objective_transitions[ch.id] = obj_tr
        if cleaned_delta.remote_comms_recap:
            ctx.threshold_recaps[ch.id] = cleaned_delta.remote_comms_recap

        eff_primary = ctx.effective_pov_actor_id() or "user"
        cleaned_delta = canonicalize_clerk_char_relational_events(
            ctx, ch, cleaned_delta, allowed_target_ids={eff_primary}, primary_target_id=eff_primary
        )
        allowed_targets = {eff_primary, *(p.id for p in ctx.known_participants if p.id != ch.id)}
        user_up: dict[str, str] = {}
        for k, v in cleaned_delta.stance_updates.items():
            if k == eff_primary or is_legacy_player_sentinel(k):
                user_up[eff_primary] = v
        prev_rel = resolve_legacy_actor_key_map(prev_st.relationship_notes, eff_primary)
        merged_rel = {
            k: v for k, v in {**prev_rel, **user_up}.items() if k in allowed_targets
        }
        vis_scope: VisibilityScope = (
            "public_room"
            if (door_opened and prev_st.current_location_id == ctx.new_location_id)
            or ch.id in outcome.step_out_character_ids
            else "remote_comm"
        )
        prior_care = ensure_snapshot_care_state(
            prev_st, ch.baseline_psyche, elapsed_minutes=ctx.prior_elapsed,
            allowed_target_ids=allowed_targets, primary_target_id=eff_primary,
        )
        post_care, _ = resolve_post_turn_care_state(
            prior_care,
            psyche=ch.baseline_psyche,
            delta=cleaned_delta,
            cognition_impulse=(
                char_cog.to_feeling_impulse() if (char_cog and not char_cog.skipped) else None
            ),
            signals=MechanicalTurnSignals(
                roll_outcome=char_roll.outcome_tier if char_roll else None,
                roll_check_role=char_roll.check_role if char_roll else None,
                extracted_memories=tuple(cleaned_delta.new_memories),
                visibility_ceiling_by_target={eff_primary: vis_scope},
            ),
            turn_elapsed_minutes=ctx.turn_elapsed,
            target_elapsed_minutes=ctx.new_campaign_elapsed,
            self_id=ch.id, self_name=ch.name, persona_name=ctx.eff_persona_name,
            allowed_target_ids={eff_primary}, character_name_map=ctx.char_name_map,
            character_aliases_map=ctx.char_aliases_map, primary_target_id=eff_primary,
        )
        new_want = cleaned_delta.updated_want or (
            char_cog.want if (char_cog and char_cog.want and not char_cog.skipped) else prev_st.active_want
        )
        new_plan = (
            char_cog.plan if (char_cog and char_cog.plan and not char_cog.skipped) else prev_st.active_plan
        )
        base_snap = CharacterStateSnapshot(
            turn_id=ctx.completed_turn.id, character_id=ch.id,
            current_location_id=prev_st.current_location_id,
            mood_label=cleaned_delta.mood_label, valence=prev_st.valence, arousal=prev_st.arousal,
            active_want=new_want, active_plan=new_plan, arc_objective=next_arc,
            movement_plan=prev_st.movement_plan, relationship_notes=merged_rel,
            equipped=list(prev_st.equipped), inventory=list(prev_st.inventory),
            **snapshot_preservation_fields(prev_st),
            physical_stance=prev_st.physical_stance, physical_context=prev_st.physical_context,
            join_meta=(prev_st.join_meta.without_pending_arrival_cue() if prev_st.join_meta else None),
        )
        ctx.updated_states_by_char[ch.id] = materialize_snapshot_with_care(base_snap, post_care)


def _clear_admitted_plan(
    plan: MovementPlan,
    *,
    active_location_id: str,
    new_timestamp: str,
    turn_depth: int = 0,
) -> MovementPlan:
    del turn_depth
    updated_appts = []
    for ap in plan.appointments:
        if ap.location_id == active_location_id and ap.status == "pending":
            updated_appts.append(
                ap.model_copy(
                    update={
                        "status": "ongoing",
                        "arrived_at": ap.arrived_at or new_timestamp,
                    }
                )
            )
        else:
            updated_appts.append(ap)

    if plan.mode == "manual" and not plan.appointments and not plan.routine_entries:
        return plan.model_copy(
            update={
                "status": "arrived",
                "status_reason": None,
                "blocked_target_location_id": None,
                "in_transit": False,
                "waypoints": [active_location_id],
            }
        )
    return plan.model_copy(
        update={
            "status": "dwelling",
            "status_reason": None,
            "blocked_target_location_id": None,
            "in_transit": False,
            "waypoints": [active_location_id],
            "appointments": updated_appts,
        }
    )


def _resume_stepped_plan(
    ctx: ClerkTurnContext,
    plan: MovementPlan | None,
    location_id: str,
) -> MovementPlan | None:
    if plan is None or not is_plan_paused_in_party(plan):
        return plan
    if ctx.world_rec is None:
        return plan.model_copy(update={"status": "dwelling", "waypoints": [location_id]})
    return reroute_movement_plan_after_relocation(
        plan,
        location_id,
        ctx.world_rec.edges,
        valid_location_ids={loc.id for loc in ctx.world_rec.locations},
        player_location_id=ctx.new_location_id or ctx.active_location.id,
        force_resume=True,
        world_timestamp=ctx.new_timestamp,
    )


def _ensure_snapshot_for_relocation(
    ctx: ClerkTurnContext,
    cid: str,
    *,
    new_location_id: str,
    new_plan: MovementPlan | None = None,
) -> None:
    existing = ctx.updated_states_by_char.get(cid)
    if existing is not None:
        upd: dict[str, Any] = {"current_location_id": new_location_id}
        if new_plan is not None:
            upd["movement_plan"] = new_plan
        ctx.updated_states_by_char[cid] = existing.model_copy(update=upd)
        ctx.resolved_end_locs[cid] = new_location_id
        return
    base_prev = (ctx.completed_turn.character_states or {}).get(cid) or ctx.prev_states_by_char.get(cid)
    if base_prev is None:
        return
    ch_obj = next((c for c in ctx.known_participants if c.id == cid), None)
    if ch_obj is not None:
        prior_care = ensure_snapshot_care_state(
            base_prev, ch_obj.baseline_psyche, elapsed_minutes=ctx.prior_elapsed,
        )
        proj_care = project_care_to_minute(
            prior_care, target_elapsed_minutes=ctx.new_campaign_elapsed, psyche=ch_obj.baseline_psyche,
        )
        snap = base_prev.model_copy(
            update={
                "turn_id": ctx.completed_turn.id,
                "current_location_id": new_location_id,
                "movement_plan": new_plan if new_plan is not None else base_prev.movement_plan,
                "join_meta": base_prev.join_meta.without_pending_arrival_cue() if base_prev.join_meta else None,
            }
        )
        ctx.updated_states_by_char[cid] = materialize_snapshot_with_care(snap, proj_care)
    else:
        ctx.updated_states_by_char[cid] = base_prev.model_copy(
            update={
                "turn_id": ctx.completed_turn.id,
                "current_location_id": new_location_id,
                "movement_plan": new_plan if new_plan is not None else base_prev.movement_plan,
            }
        )
    ctx.resolved_end_locs[cid] = new_location_id


def _resolve_admit_candidate_ids(ctx: ClerkTurnContext) -> list[str]:
    explicit = [
        cid.strip()
        for cid in (getattr(ctx.world_delta, "admit_waiting_character_ids", None) or ())
        if cid and cid.strip()
    ]
    if explicit:
        return list(dict.fromkeys(explicit))
    if not settings.allow_offline_fallback:
        return []
    combined_text = f"{ctx.completed_turn.user_message}\n{ctx.completed_turn.raw_prose}"
    if not _OFFLINE_ADMIT_PHRASE_RE.search(combined_text):
        return []
    ws = ctx.updated_world_snapshot
    vis_nb_ids = {nb.destination.id for nb in ctx.neighbors}
    visitors = collect_waiting_threshold_visitors(
        parties=ws.parties,
        character_states=ctx.completed_turn.character_states,
        character_names=ctx.char_name_map,
        location_names={},
        active_location_id=ctx.active_location.id,
        visible_neighbor_ids=vis_nb_ids if vis_nb_ids else None,
        player_actor_id=ctx.effective_pov_actor_id(),
        persona_character_id=ctx.effective_controlled_persona_id(),
    )
    out: list[str] = []
    for vis in visitors:
        if vis.unit_kind == "party":
            party = next((p for p in (ws.parties or ()) if p.id == vis.unit_id), None)
            if party:
                eff_pov_a, eff_ctrl_a = ctx.effective_pov_actor_id(), ctx.effective_controlled_persona_id()
                npc_mids = [m for m in party.member_ids if not is_controlled_actor(m, eff_ctrl_a, eff_pov_a)]
                if npc_mids:
                    out.append(npc_mids[0])
        else:
            out.append(vis.unit_id)
    return list(dict.fromkeys(out))


def _record_threshold_arrival_event(ctx: ClerkTurnContext, ev: MovementEvent) -> None:
    if ctx.party_event_delta is None:
        ctx.party_event_delta = PartyEventDelta()
    ctx.party_event_delta.movement_events.append(ev)
    if ev.note:
        ctx.party_event_delta.notes.append(ev.note)


def reconcile_threshold_post_turn(ctx: ClerkTurnContext) -> None:
    """Hook B: enforce `unlock_door`, `step_out`, and Direction A `admit_waiting_character_ids`."""
    ctx.threshold_skip_party_ids = set()
    ctx.threshold_skip_char_ids = set()
    if ctx.is_narrator_turn:
        return

    ws = ctx.updated_world_snapshot
    loc_names = (
        {loc.id: loc.name for loc in ctx.world_rec.locations}
        if ctx.world_rec is not None
        else {ctx.active_location.id: ctx.active_location.name}
    )
    eff_new_loc_id = ctx.new_location_id or ctx.active_location.id
    dest_loc_name = loc_names.get(eff_new_loc_id, ctx.active_location.name)

    # 1. Direction B post-turn door & step_out enforcement
    dest_id = getattr(ctx.completed_turn.pre_turn, "threshold_target_location_id", None)
    if ctx.threshold_characters and dest_id:
        overrides = dict(ws.edge_block_overrides or {})
        outcome = _compute_door_outcome_for_ctx(ctx, overrides=overrides)
        if outcome.winning_open_mode == "unlock_door":
            edges = ctx.world_rec.edges if ctx.world_rec is not None else ()
            has_fwd = any(e.from_location_id == ctx.active_location.id and e.to_location_id == dest_id for e in edges)
            has_rev = any(e.from_location_id == dest_id and e.to_location_id == ctx.active_location.id for e in edges)
            if has_fwd:
                overrides[directed_edge_key(ctx.active_location.id, dest_id)] = False
            if has_rev:
                overrides[directed_edge_key(dest_id, ctx.active_location.id)] = False
            ctx.updated_world_snapshot = ws.model_copy(update={"edge_block_overrides": overrides})
            ws = ctx.updated_world_snapshot
            if not any(
                m.kind == "world_unblocked"
                and (
                    (m.from_location_id == ctx.active_location.id and m.to_location_id == dest_id)
                    or (m.bidirectional and m.from_location_id == dest_id and m.to_location_id == ctx.active_location.id)
                )
                for m in ctx.spatial_access_changes
            ):
                ctx.spatial_access_changes.append(
                    ResolvedSpatialAccessMutation(
                        kind="world_unblocked",
                        from_location_id=ctx.active_location.id,
                        to_location_id=dest_id,
                        bidirectional=has_rev,
                        reason="Threshold occupant unlocked the barrier from inside.",
                    )
                )

        if outcome.step_out_character_ids:
            stepped_set = set(outcome.step_out_character_ids)
            updated_parties: list[PartyRecord] = []
            eff_pov = ctx.effective_pov_actor_id()
            for party in (ws.parties or []):
                if party_contains_controlled_actor(
                    party.member_ids,
                    active_pov_actor_id=eff_pov,
                    persona_character_id=ctx.persona_character_id,
                ) or not any(m in stepped_set for m in party.member_ids):
                    updated_parties.append(party)
                    continue
                remaining = [m for m in party.member_ids if m not in stepped_set]
                if not remaining:
                    updated_parties.append(party.model_copy(update={"location_id": eff_new_loc_id}))
                    ctx.threshold_skip_party_ids.add(party.id)
                elif len(remaining) >= 2:
                    next_leader = party.leader_character_id if party.leader_character_id in remaining else remaining[0]
                    updated_parties.append(party.model_copy(update={"member_ids": remaining, "leader_character_id": next_leader}))
                else:
                    # Dissolving 2->1 NPC party: resume/inherit remaining solo member's schedule at their room.
                    rem_cid = remaining[0]
                    rem_st = ctx.updated_states_by_char.get(rem_cid) or (ctx.completed_turn.character_states or {}).get(rem_cid) or ctx.prev_states_by_char.get(rem_cid)
                    if rem_st is not None:
                        cand_plan = rem_st.movement_plan if rem_st.movement_plan is not None else party.movement_plan
                        resumed_rem = _resume_stepped_plan(ctx, cand_plan, party.location_id)
                        _ensure_snapshot_for_relocation(ctx, rem_cid, new_location_id=party.location_id, new_plan=resumed_rem)
                        if resumed_rem is not None:
                            ctx.phase5_char_plans[rem_cid] = resumed_rem
            for cid in outcome.step_out_character_ids:
                prev_st = ctx.updated_states_by_char.get(cid) or (ctx.completed_turn.character_states or {}).get(cid) or ctx.prev_states_by_char.get(cid)
                resumed = _resume_stepped_plan(ctx, getattr(prev_st, "movement_plan", None), eff_new_loc_id)
                _ensure_snapshot_for_relocation(ctx, cid, new_location_id=eff_new_loc_id, new_plan=resumed)
                if resumed is not None and resumed != getattr(prev_st, "movement_plan", None):
                    ctx.phase5_char_plans[cid] = resumed
                ctx.threshold_skip_char_ids.add(cid)
            ws.parties = updated_parties

    # 2. Direction A one-time visitor admission (`admit_waiting_character_ids`)
    _apply_admit_waiting_visitors(ctx, ws, dest_loc_name, eff_new_loc_id)


def _apply_admit_waiting_visitors(
    ctx: ClerkTurnContext,
    ws: Any,
    dest_loc_name: str,
    eff_new_loc_id: str,
) -> None:
    """Relocate admitted `waiting_at_threshold` units inside without unlocking the door."""
    admit_ids = _resolve_admit_candidate_ids(ctx)
    if not admit_ids:
        return

    updated_parties: list[PartyRecord] = list(ws.parties or [])
    admitted_party_ids: set[str] = set()
    for cid in admit_ids:
        matched_party_idx = next(
            (
                i for i, p in enumerate(updated_parties)
                if cid in p.member_ids and p.id not in admitted_party_ids
                and p.movement_plan is not None and p.movement_plan.status == "waiting_at_threshold"
                and p.movement_plan.blocked_target_location_id == ctx.active_location.id
            ),
            None,
        )
        if matched_party_idx is not None:
            party = updated_parties[matched_party_idx]
            assert party.movement_plan is not None
            admitted_party_ids.add(party.id)
            prev_loc = party.location_id
            next_plan = _clear_admitted_plan(
                party.movement_plan, active_location_id=eff_new_loc_id,
                new_timestamp=ctx.new_timestamp, turn_depth=ctx.completed_turn.depth_index,
            )
            updated_parties[matched_party_idx] = party.model_copy(
                update={"location_id": eff_new_loc_id, "movement_plan": next_plan}
            )
            ctx.threshold_skip_party_ids.add(party.id)
            eff_pov = ctx.effective_pov_actor_id()
            eff_ctrl_persona = ctx.effective_controlled_persona_id()
            for mid in party.member_ids:
                if is_controlled_actor(mid, eff_ctrl_persona, eff_pov):
                    continue
                _ensure_snapshot_for_relocation(ctx, mid, new_location_id=eff_new_loc_id, new_plan=None)
                ctx.threshold_skip_char_ids.add(mid)
            label = party.name or ctx.char_name_map.get(cid, cid)
            _record_threshold_arrival_event(ctx, MovementEvent(
                unit_kind="party", unit_id=party.id, unit_name=label, party_id=party.id,
                kind="arrived_at_player_location", from_location_id=prev_loc, to_location_id=eff_new_loc_id,
                note=f"{label} was admitted inside {dest_loc_name}.",
            ))
            continue

        cur_st = (
            ctx.updated_states_by_char.get(cid)
            or (ctx.completed_turn.character_states or {}).get(cid)
            or ctx.prev_states_by_char.get(cid)
        )
        if (
            cur_st is not None and cur_st.movement_plan is not None
            and cur_st.movement_plan.status == "waiting_at_threshold"
            and cur_st.movement_plan.blocked_target_location_id == ctx.active_location.id
        ):
            prev_loc = cur_st.current_location_id
            next_plan = _clear_admitted_plan(
                cur_st.movement_plan, active_location_id=eff_new_loc_id,
                new_timestamp=ctx.new_timestamp, turn_depth=ctx.completed_turn.depth_index,
            )
            _ensure_snapshot_for_relocation(ctx, cid, new_location_id=eff_new_loc_id, new_plan=next_plan)
            ctx.threshold_skip_char_ids.add(cid)
            label = ctx.char_name_map.get(cid, cid)
            _record_threshold_arrival_event(ctx, MovementEvent(
                unit_kind="solo", unit_id=cid, unit_name=label,
                kind="arrived_at_player_location", from_location_id=prev_loc, to_location_id=eff_new_loc_id,
                note=f"{label} was admitted inside {dest_loc_name}.",
            ))

    ws.parties = updated_parties
