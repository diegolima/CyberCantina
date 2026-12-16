"""Phase 5 clerk Stage 4B: off-screen multi-turn movement, party routine extraction, and gossip."""

from __future__ import annotations

import inspect

from app.engine.affective_engine import (
    ensure_snapshot_care_state,
    materialize_snapshot_with_care,
    project_care_to_minute,
)
from app.engine.clerk.actor_disclosures import apply_generalized_disclosures_and_gossip
from app.engine.clerk.appointment_outcomes import process_appointment_outcomes
from app.engine.clerk.context import (
    ClerkTurnContext,
    resolve_appointment_extractor_fn,
    resolve_routine_extractor_fn,
)
from app.engine.clerk.fog_of_war_updates import (
    _ensure_pov_snapshot_in_updated,
    apply_turn_fog_of_war_updates,
)
from app.engine.movement import (
    AppointmentOutcome,
    advance_all_offscreen_movements_with_appointments,
    build_movement_plan,
    compute_non_secret_reachable_location_ids,
    finalize_requested_appointment_ends,
    is_world_clock_parseable,
)
from app.engine.parties import find_member_party
from app.engine.spatial_access import resolve_unit_traversable_edges
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, MemoryShard
from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    PartyEventDelta,
    pause_plan_in_party,
)
from app.schemas.physical import resolve_post_turn_physical_state
from app.schemas.world import LocationNode, resolve_revealed_edge_pairs


def _resolve_allowed_routine_locations(ctx: ClerkTurnContext) -> list[LocationNode]:
    world_rec = ctx.world_rec
    if ctx.gm_unlocked_spatial:
        return list(world_rec.locations)
    ext_rev_ids = set(ctx.updated_world_snapshot.revealed_edge_ids or ())
    ext_rev_pairs = resolve_revealed_edge_pairs(world_rec.edges, ext_rev_ids)
    ext_start_id = next(
        (loc.id for loc in world_rec.locations if loc.is_starting_location),
        world_rec.locations[0].id if world_rec.locations else ctx.new_location_id,
    )
    ext_reach_ids = compute_non_secret_reachable_location_ids(
        world_rec.locations,
        world_rec.edges,
        start_location_id=ext_start_id,
        revealed_edge_ids=ext_rev_ids,
        revealed_edge_pairs=ext_rev_pairs,
        visited_location_ids=ctx.updated_world_snapshot.visited_location_ids or (),
        current_location_id=ctx.new_location_id,
    )
    return [loc for loc in world_rec.locations if loc.id in ext_reach_ids]


async def _extract_auto_routines_for_new_parties(
    ctx: ClerkTurnContext,
    movement_events: list[MovementEvent],
) -> None:
    if not (
        ctx.auto_extract_enabled
        and ctx.party_event_delta is not None
        and not ctx.is_narrator_turn
    ):
        return
    prior_parties_by_id = {
        p.id: p for p in (ctx.completed_turn.world_snapshot.parties or [])
    }
    formed_set = set(ctx.party_event_delta.formed_party_ids or [])
    eff_pov = ctx.effective_pov_actor_id()
    eff_ctrl_persona = ctx.effective_controlled_persona_id()
    converted_set = {
        pid
        for pid in (ctx.party_event_delta.updated_party_ids or [])
        if pid in prior_parties_by_id
        and party_contains_controlled_actor(
            prior_parties_by_id[pid].member_ids,
            active_pov_actor_id=eff_pov,
            persona_character_id=eff_ctrl_persona,
        )
    }
    newly_npc_party_ids = formed_set | converted_set
    if not newly_npc_party_ids:
        return

    ext_allowed_locs = _resolve_allowed_routine_locations(ctx)
    ext_valid_loc_ids = {loc.id for loc in ext_allowed_locs}
    extract_fn = resolve_routine_extractor_fn()
    refreshed_parties: list[object] = []

    for p in ctx.updated_world_snapshot.parties:
        if (
            p.id in newly_npc_party_ids
            and not party_contains_controlled_actor(
                p.member_ids,
                active_pov_actor_id=eff_pov,
                persona_character_id=eff_ctrl_persona,
            )
            and p.movement_plan is None
            and p.location_id in ext_valid_loc_ids
            and len(ext_allowed_locs) >= 2
        ):
            routine_kwargs: dict[str, object] = dict(
                party_name=p.name or "Group",
                member_names=[ctx.char_name_map.get(m, m) for m in p.member_ids],
                party_location_id=p.location_id,
                shared_goal=p.shared_goal,
                user_message=ctx.completed_turn.user_message or "",
                turn_prose=ctx.completed_turn.raw_prose or "",
                allowed_locations=ext_allowed_locs,
                edges=ctx.world_rec.edges,
                world_timestamp=ctx.new_timestamp,
                clerk_profile=ctx.clerk_prof,
            )
            if ctx.routine_extractor_prompt_template is not None:
                try:
                    sig = inspect.signature(extract_fn)
                    has_varkw = any(
                        param.kind == inspect.Parameter.VAR_KEYWORD
                        for param in sig.parameters.values()
                    )
                    if has_varkw or "prompt_template" in sig.parameters:
                        routine_kwargs["prompt_template"] = (
                            ctx.routine_extractor_prompt_template
                        )
                except (TypeError, ValueError):
                    pass
            extracted = await extract_fn(**routine_kwargs)
            if extracted.has_routine:
                try:
                    routine_member_states = [
                        st
                        for m in p.member_ids
                        if not is_controlled_actor(
                            m,
                            active_pov_actor_id=eff_pov,
                            persona_character_id=eff_ctrl_persona,
                        )
                        and (
                            st := ctx.updated_states_by_char.get(m)
                            or (ctx.completed_turn.character_states or {}).get(m)
                        )
                        is not None
                    ]
                    built_plan = build_movement_plan(
                        mode=extracted.mode,
                        current_location_id=p.location_id,
                        target_location_ids=extracted.target_location_ids,
                        routine_entries=extracted.routine_entries,
                        loop=extracted.loop,
                        dwell_minutes=extracted.dwell_minutes,
                        unit_speed_modifier=extracted.unit_speed_modifier,
                        edges=resolve_unit_traversable_edges(
                            ctx.world_rec.edges,
                            edge_block_overrides=ctx.updated_world_snapshot.edge_block_overrides,
                            member_states=routine_member_states,
                        ),
                        valid_location_ids=ext_valid_loc_ids,
                        player_location_id=ctx.new_location_id,
                        world_timestamp=ctx.new_timestamp,
                    )
                    if built_plan.status != "blocked":
                        p = p.model_copy(update={"movement_plan": built_plan})
                        stop_count = (
                            len(built_plan.routine_entries)
                            if built_plan.mode == "routine"
                            else len(built_plan.target_location_ids)
                        )
                        mode_desc = (
                            "daily routine" if built_plan.mode == "routine" else "patrol route"
                        )
                        movement_events.append(
                            MovementEvent(
                                unit_kind="party",
                                unit_id=p.id,
                                unit_name=p.name or "Group",
                                party_id=p.id,
                                kind="auto_extracted_routine",
                                from_location_id=p.location_id,
                                to_location_id=p.location_id,
                                note=f"{p.name or 'Group'} adopted a {stop_count}-stop {mode_desc}.",
                            )
                        )
                except Exception:
                    pass
        refreshed_parties.append(p)
    ctx.updated_world_snapshot.parties = refreshed_parties  # type: ignore[assignment]


def _sync_touched_character_movement_states(
    ctx: ClerkTurnContext,
    tick_char_plans: dict[str, MovementPlan | None],
    moved_char_locs: dict[str, str],
) -> None:
    touched_char_ids = (
        set(ctx.phase5_char_plans.keys())
        | set(tick_char_plans.keys())
        | set(moved_char_locs.keys())
        | {
            cid
            for cid, loc in ctx.resolved_end_locs.items()
            if loc != ctx.all_char_locations.get(cid)
        }
    )
    if not touched_char_ids:
        return

    participants_lookup = {kp.id: kp for kp in ctx.known_participants}
    for kp in ctx.scene_characters:
        participants_lookup.setdefault(kp.id, kp)

    for cid in touched_char_ids:
        existing = ctx.updated_states_by_char.get(cid)
        if existing is not None:
            upd: dict[str, object] = {}
            if cid in moved_char_locs:
                upd["current_location_id"] = moved_char_locs[cid]
            if cid in tick_char_plans:
                upd["movement_plan"] = tick_char_plans[cid]
            elif cid in ctx.phase5_char_plans:
                upd["movement_plan"] = ctx.phase5_char_plans[cid]
            if upd:
                ctx.updated_states_by_char[cid] = existing.model_copy(update=upd)
            continue

        base_prev = (ctx.completed_turn.character_states or {}).get(
            cid
        ) or ctx.prev_states_by_char.get(cid)
        if base_prev is None:
            continue
        next_loc = moved_char_locs.get(
            cid, ctx.resolved_end_locs.get(cid, base_prev.current_location_id)
        )
        if cid in tick_char_plans:
            next_plan = tick_char_plans[cid]
        elif cid in ctx.phase5_char_plans:
            next_plan = ctx.phase5_char_plans[cid]
        else:
            next_plan = base_prev.movement_plan

        char_obj = participants_lookup.get(cid)
        if char_obj is not None:
            c_prior_care = ensure_snapshot_care_state(
                base_prev,
                char_obj.baseline_psyche,
                elapsed_minutes=ctx.prior_elapsed,
            )
            c_proj_care = project_care_to_minute(
                c_prior_care,
                target_elapsed_minutes=ctx.new_campaign_elapsed,
                psyche=char_obj.baseline_psyche,
            )
            next_st, next_ctx, _ = resolve_post_turn_physical_state(
                base_prev.physical_stance,
                base_prev.physical_context,
                base_prev.physical_stance,
                base_prev.physical_context,
                location_changed=(next_loc != base_prev.current_location_id),
                time_elapsed_minutes=ctx.turn_elapsed,
            )
            rebuilt = base_prev.model_copy(
                update={
                    "turn_id": ctx.completed_turn.id,
                    "current_location_id": next_loc,
                    "movement_plan": next_plan,
                    "physical_stance": next_st,
                    "physical_context": next_ctx,
                    "join_meta": (
                        base_prev.join_meta.without_pending_arrival_cue()
                        if base_prev.join_meta is not None
                        else None
                    ),
                }
            )
            ctx.updated_states_by_char[cid] = materialize_snapshot_with_care(
                rebuilt, c_proj_care
            )
        else:
            ctx.updated_states_by_char[cid] = base_prev.model_copy(
                update={
                    "turn_id": ctx.completed_turn.id,
                    "current_location_id": next_loc,
                    "movement_plan": next_plan,
                    "join_meta": (
                        base_prev.join_meta.without_pending_arrival_cue()
                        if base_prev.join_meta is not None
                        else None
                    ),
                }
            )


def _record_missed_appointment_memories(
    ctx: ClerkTurnContext,
    movement_events: list[MovementEvent],
    *,
    skip_keys: set[tuple[str, str, str]] | None = None,
) -> None:
    missed_events = [
        ev
        for ev in movement_events
        if ev.kind == "appointment_missed"
        and (
            skip_keys is None
            or (ev.unit_kind, ev.unit_id, ev.to_location_id) not in skip_keys
        )
    ]
    if not missed_events:
        return
    loc_name_map = (
        {loc.id: loc.name for loc in ctx.world_rec.locations}
        if ctx.world_rec is not None
        else {}
    )
    parties_by_id = {
        p.id: p
        for p in (
            *(ctx.completed_turn.world_snapshot.parties or []),
            *(ctx.updated_world_snapshot.parties or []),
        )
    }
    for idx, ev in enumerate(missed_events):
        if ev.unit_kind == "solo" and ev.character_id:
            target_cids = [ev.character_id]
        elif ev.unit_kind == "party" and ev.party_id and ev.party_id in parties_by_id:
            target_cids = [
                m
                for m in parties_by_id[ev.party_id].member_ids
                if not is_controlled_actor(
                    m,
                    active_pov_actor_id=ctx.effective_pov_actor_id(),
                    persona_character_id=ctx.effective_controlled_persona_id(),
                )
            ]
        else:
            continue
        loc_label = loc_name_map.get(ev.to_location_id, ev.to_location_id)
        title = f"Missed appointment at {loc_label}"[:80]
        content = (ev.note or f"Missed a scheduled appointment at {loc_label}.").strip()
        keywords = list(dict.fromkeys([k for k in ("appointment", "missed", loc_label) if k]))[:6]
        for cid in target_cids:
            if cid not in ctx.raw_shards_by_char:
                ctx.raw_shards_by_char[cid] = list(
                    ctx.repo.get_raw_campaign_character_memories(ctx.campaign_id, cid)
                )
            shard_id = f"mem_appt_miss_{cid}_{ctx.completed_turn.id}_{idx}"
            existing_ids = {s.id for s in ctx.raw_shards_by_char[cid]}
            if shard_id not in existing_ids:
                ctx.raw_shards_by_char[cid].append(
                    MemoryShard(
                        id=shard_id,
                        title=title,
                        content=content,
                        keywords=keywords,
                        emotional_weight=0.55,
                        origin="clerk_ephemeral",
                        significance="commitment",
                        anchor_turn_id=ctx.completed_turn.id,
                        created_at_depth=ctx.completed_turn.depth_index,
                        superseded_at_turn_id=None,
                    )
                )
                ctx.appointment_miss_memory_char_ids.add(cid)


async def _extract_auto_appointments_from_dialogue(
    ctx: ClerkTurnContext,
    movement_events: list[MovementEvent],
) -> None:
    if not (
        ctx.world_rec is not None
        and not ctx.is_narrator_turn
        and (len(ctx.scene_characters) > 0 or len(ctx.remote_comms_characters) > 0)
        and is_world_clock_parseable(ctx.new_timestamp)
    ):
        return

    effective_states: dict[str, CharacterStateSnapshot] = {
        **(ctx.completed_turn.character_states or {}),
        **ctx.updated_states_by_char,
    }
    parties = list(ctx.updated_world_snapshot.parties or [])
    pre_scene_party_ids = set(ctx.pre_on_scene_party_ids or ())
    eff_pov = ctx.effective_pov_actor_id()
    co_present_npc_parties = [
        p
        for p in parties
        if not party_contains_controlled_actor(
            p.member_ids,
            active_pov_actor_id=eff_pov,
            persona_character_id=ctx.effective_controlled_persona_id(),
        )
        and (p.location_id == ctx.new_location_id or p.id in pre_scene_party_ids)
    ]
    chars_by_id: dict[str, CharacterRecord] = {}
    for ch in (*ctx.known_participants, *ctx.scene_characters):
        chars_by_id.setdefault(ch.id, ch)
    dormant_ids = set(ctx.dormant_bundled_character_ids or ())
    scene_char_ids = {ch.id for ch in ctx.scene_characters if ch.id not in dormant_ids}
    co_present_chars: list[CharacterRecord] = []
    for cid, ch in chars_by_id.items():
        if cid in dormant_ids:
            continue
        st = effective_states.get(cid)
        if st is None:
            continue
        if st.current_location_id != ctx.new_location_id and cid not in scene_char_ids:
            continue
        co_present_chars.append(ch)
    co_present_id_set = {c.id for c in co_present_chars}
    remote_chars = [
        rc for rc in ctx.remote_comms_characters if rc.id not in co_present_id_set
    ]
    if not co_present_chars and not co_present_npc_parties and not remote_chars:
        return

    has_co_present_ongoing = any(
        (
            (st := effective_states.get(ch.id)) is not None
            and st.movement_plan is not None
            and any(
                a.status in ("ongoing", "ongoing_partial") and a.end_requested_at is None
                for a in st.movement_plan.appointments
            )
        )
        for ch in co_present_chars
    ) or any(
        p.movement_plan is not None
        and any(
            a.status in ("ongoing", "ongoing_partial") and a.end_requested_at is None
            for a in p.movement_plan.appointments
        )
        for p in co_present_npc_parties
    )
    if not ctx.auto_extract_appointments_enabled and not has_co_present_ongoing:
        return

    allowed_locs = _resolve_allowed_routine_locations(ctx)
    if not allowed_locs:
        return

    end_only = not ctx.auto_extract_appointments_enabled
    extract_fn = resolve_appointment_extractor_fn()
    kwargs: dict[str, object] = dict(
        world_timestamp=ctx.new_timestamp,
        user_message=ctx.completed_turn.user_message or "",
        turn_prose=ctx.completed_turn.raw_prose or "",
        edges=ctx.world_rec.edges,
        allowed_locations=allowed_locs,
        co_present_characters=co_present_chars,
        character_states=effective_states,
        co_present_npc_parties=co_present_npc_parties,
        player_location_id=ctx.new_location_id,
        clerk_profile=ctx.clerk_prof,
    )
    pre_turn = getattr(ctx.completed_turn, "pre_turn", None)
    touches_schedule = bool(getattr(pre_turn, "touches_schedule", False))
    optional_kwargs: dict[str, object] = {
        "end_only": end_only,
        "known_characters": list(ctx.known_participants),
        "all_parties": parties,
        "remote_comms_characters": remote_chars,
        "touches_schedule": touches_schedule,
        "player_actor_id": eff_pov,
        "persona_character_id": ctx.effective_controlled_persona_id(),
    }
    if ctx.appointment_extractor_prompt_template is not None:
        optional_kwargs["prompt_template"] = ctx.appointment_extractor_prompt_template
    try:
        sig = inspect.signature(extract_fn)
        has_varkw = any(
            param.kind == inspect.Parameter.VAR_KEYWORD
            for param in sig.parameters.values()
        )
        for k, v in optional_kwargs.items():
            if has_varkw or k in sig.parameters:
                kwargs[k] = v
    except (TypeError, ValueError):
        pass

    ext_res = await extract_fn(**kwargs)
    if ext_res.updated_party_plans:
        ctx.updated_world_snapshot.parties = [
            p.model_copy(update={"movement_plan": ext_res.updated_party_plans[p.id]})
            if p.id in ext_res.updated_party_plans
            else p
            for p in parties
        ]
    if ext_res.updated_char_plans:
        for cid, next_plan in ext_res.updated_char_plans.items():
            if next_plan is not None:
                c_party = find_member_party(parties, cid)
                if c_party is not None:
                    pause_status = (
                        "paused_in_player_party"
                        if party_contains_controlled_actor(
                            c_party.member_ids,
                            active_pov_actor_id=ctx.effective_pov_actor_id(),
                            persona_character_id=ctx.effective_controlled_persona_id(),
                        )
                        else "paused_in_npc_party"
                    )
                    next_plan = pause_plan_in_party(next_plan, pause_status)
            cur_st = ctx.updated_states_by_char.get(cid) or effective_states.get(cid)
            if cur_st is not None:
                ctx.updated_states_by_char[cid] = cur_st.model_copy(
                    update={"turn_id": ctx.completed_turn.id, "movement_plan": next_plan}
                )
    if ext_res.movement_events:
        movement_events.extend(ext_res.movement_events)


def _finalize_requested_ends_for_turn(
    ctx: ClerkTurnContext,
    *,
    tick_char_plans: dict[str, MovementPlan | None],
    moved_char_locs: dict[str, str],
    player_follower_char_ids: set[str],
    movement_events: list[MovementEvent],
    all_outcomes: list[AppointmentOutcome],
) -> None:
    if ctx.world_rec is None or not is_world_clock_parseable(ctx.new_timestamp):
        return
    parties = list(ctx.updated_world_snapshot.parties or [])
    base_states: dict[str, CharacterStateSnapshot] = {
        **(ctx.completed_turn.character_states or {}),
        **ctx.updated_states_by_char,
    }
    eff_plans: dict[str, MovementPlan | None] = {}
    eff_locs: dict[str, str] = {}
    for cid, st in base_states.items():
        eff_plans[cid] = (
            ctx.updated_states_by_char[cid].movement_plan
            if cid in ctx.updated_states_by_char
            else tick_char_plans.get(cid, st.movement_plan)
        )
        eff_locs[cid] = moved_char_locs.get(
            cid, ctx.resolved_end_locs.get(cid, st.current_location_id)
        )
    eff_pov = ctx.effective_pov_actor_id()
    has_end_req = any(
        p.movement_plan is not None
        and any(a.end_requested_at is not None for a in p.movement_plan.appointments)
        for p in parties
        if not party_contains_controlled_actor(
            p.member_ids,
            active_pov_actor_id=eff_pov,
            persona_character_id=ctx.effective_controlled_persona_id(),
        )
    ) or any(
        pl is not None and any(a.end_requested_at is not None for a in pl.appointments)
        for pl in eff_plans.values()
    )
    if not has_end_req:
        return

    end_res = finalize_requested_appointment_ends(
        parties=parties,
        char_plans=eff_plans,
        char_locations=eff_locs,
        character_names=ctx.char_name_map,
        player_location_id=ctx.new_location_id,
        player_follower_char_ids=player_follower_char_ids,
        active_character_ids=set(base_states.keys()),
        valid_location_ids={loc.id for loc in ctx.world_rec.locations},
        location_names={loc.id: loc.name for loc in ctx.world_rec.locations},
        world_timestamp=ctx.new_timestamp,
        player_actor_id=eff_pov,
        persona_character_id=ctx.effective_controlled_persona_id(),
    )
    ctx.updated_world_snapshot.parties = end_res.parties
    for cid, next_plan in end_res.char_plans.items():
        if next_plan == eff_plans.get(cid):
            continue
        tick_char_plans[cid] = next_plan
        existing = ctx.updated_states_by_char.get(cid) or base_states.get(cid)
        if existing is not None:
            ctx.updated_states_by_char[cid] = existing.model_copy(
                update={
                    "turn_id": ctx.completed_turn.id,
                    "current_location_id": eff_locs.get(cid, existing.current_location_id),
                    "movement_plan": next_plan,
                }
            )
    if end_res.events:
        movement_events.extend(end_res.events)
    if end_res.outcomes:
        all_outcomes.extend(end_res.outcomes)


async def advance_movements_routines_and_gossip(ctx: ClerkTurnContext) -> None:
    """Advance off-screen movements, extract opt-in routines, and apply prose gossip protocol."""
    tick_char_plans: dict[str, MovementPlan | None] = {}
    moved_char_locs: dict[str, str] = {}
    movement_events: list[MovementEvent] = []
    all_outcomes: list[AppointmentOutcome] = []
    eff_pov = ctx.effective_pov_actor_id()
    eff_ctrl_persona = ctx.effective_controlled_persona_id()
    player_follower_char_ids = {
        m
        for p in (ctx.updated_world_snapshot.parties or [])
        if party_contains_controlled_actor(
            p.member_ids,
            active_pov_actor_id=eff_pov,
            persona_character_id=eff_ctrl_persona,
        )
        for m in p.member_ids
        if not is_controlled_actor(
            m,
            active_pov_actor_id=eff_pov,
            persona_character_id=eff_ctrl_persona,
        )
    }

    if ctx.world_rec is not None:
        offscreen_input_states: dict[str, CharacterStateSnapshot] = {
            cid: st for cid, st in (ctx.completed_turn.character_states or {}).items()
        }
        for cid, st in ctx.updated_states_by_char.items():
            offscreen_input_states[cid] = st
        # Capture start locations BEFORE overwriting offscreen_input_states with resolved_end_locs
        start_char_locations = {
            cid: ctx.all_char_locations.get(cid, st.current_location_id)
            for cid, st in offscreen_input_states.items()
        }
        for cid, st in list(offscreen_input_states.items()):
            upd: dict[str, object] = {}
            if cid in ctx.resolved_end_locs and ctx.resolved_end_locs[cid] != st.current_location_id:
                upd["current_location_id"] = ctx.resolved_end_locs[cid]
            if cid in ctx.phase5_char_plans:
                upd["movement_plan"] = ctx.phase5_char_plans[cid]
            if upd:
                offscreen_input_states[cid] = st.model_copy(update=upd)

        adv_res = advance_all_offscreen_movements_with_appointments(
            parties=ctx.updated_world_snapshot.parties,
            character_states=offscreen_input_states,
            character_names=ctx.char_name_map,
            edges=ctx.world_rec.edges,
            locations=ctx.world_rec.locations,
            start_player_location_id=ctx.active_location.id,
            new_player_location_id=ctx.new_location_id,
            elapsed_minutes=ctx.turn_elapsed,
            skip_party_ids=ctx.pre_on_scene_party_ids | ctx.excused_departed_party_ids | ctx.threshold_skip_party_ids,
            skip_character_ids=ctx.pre_on_scene_char_ids | ctx.excused_departed_char_ids | ctx.threshold_skip_char_ids,
            prev_world_timestamp=ctx.current_timestamp,
            new_world_timestamp=ctx.new_timestamp,
            start_char_locations=start_char_locations,
            player_follower_char_ids=player_follower_char_ids,
            active_character_ids=set(offscreen_input_states.keys()),
            edge_block_overrides=ctx.updated_world_snapshot.edge_block_overrides,
            player_actor_id=eff_pov,
            persona_character_id=ctx.persona_character_id,
        )
        ctx.updated_world_snapshot.parties = adv_res.parties
        tick_char_plans = adv_res.char_plans
        moved_char_locs = adv_res.moved_char_locations
        movement_events = list(adv_res.events)
        all_outcomes.extend(adv_res.appointment_outcomes)
        await _extract_auto_routines_for_new_parties(ctx, movement_events)

    _sync_touched_character_movement_states(ctx, tick_char_plans, moved_char_locs)
    await _extract_auto_appointments_from_dialogue(ctx, movement_events)
    _finalize_requested_ends_for_turn(
        ctx,
        tick_char_plans=tick_char_plans,
        moved_char_locs=moved_char_locs,
        player_follower_char_ids=player_follower_char_ids,
        movement_events=movement_events,
        all_outcomes=all_outcomes,
    )
    if all_outcomes and ctx.world_rec is not None:
        non_secret_ids = {loc.id for loc in _resolve_allowed_routine_locations(ctx)}
        process_appointment_outcomes(
            ctx,
            all_outcomes,
            non_secret_reachable_ids=non_secret_ids,
        )
    stood_up_skip = {
        (o.unit_kind, o.unit_id, o.appointment.location_id)
        for o in all_outcomes
        if o.subtype == "missed_stood_up"
    }
    _record_missed_appointment_memories(ctx, movement_events, skip_keys=stood_up_skip)

    if movement_events:
        if ctx.party_event_delta is None:
            ctx.party_event_delta = PartyEventDelta()
        ctx.party_event_delta.movement_events.extend(movement_events)
        for mv_ev in movement_events:
            if mv_ev.kind in ("arrived_at_player_location", "knocked_at_threshold", "auto_extracted_appointment") and mv_ev.note:
                ctx.party_event_delta.notes.append(mv_ev.note)

    if eff_pov:
        _ensure_pov_snapshot_in_updated(ctx, eff_pov)
    gossip_speaker_id = (
        ctx.completed_turn.actor_id
        if ctx.completed_turn.actor_id not in ("__narrator__", "__solo__", "__arrival__", "__fast_travel__")
        else None
    )
    ctx.updated_states_by_char, ctx.current_player_state, ctx.verified_gossip = (
        apply_generalized_disclosures_and_gossip(
            turn_id=ctx.completed_turn.id,
            raw_prose=ctx.completed_turn.raw_prose,
            present_characters=ctx.scene_characters,
            all_participants=ctx.known_participants,
            character_states=ctx.updated_states_by_char,
            pov_actor_id=eff_pov,
            persona_character_id=ctx.persona_character_id,
            persona_snapshot=ctx.persona_snapshot,
            current_player_state=ctx.current_player_state,
            player_revealed_keys=ctx.completed_turn.pre_turn.revealed_persona_keys,
            speaker_id=gossip_speaker_id,
            whisper_secret_player_unlocks=ctx.whisper_secret_player_unlocks,
        )
    )
    apply_turn_fog_of_war_updates(ctx)
