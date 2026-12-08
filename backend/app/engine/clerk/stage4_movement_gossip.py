"""Phase 5 clerk Stage 4B: off-screen multi-turn movement, party routine extraction, and gossip."""

from __future__ import annotations

import inspect

from app.engine.affective_engine import (
    ensure_snapshot_care_state,
    materialize_snapshot_with_care,
    project_care_to_minute,
)
from app.engine.clerk.context import (
    ClerkTurnContext,
    resolve_appointment_extractor_fn,
    resolve_routine_extractor_fn,
)
from app.engine.clerk.gossip import (
    apply_turn_persona_state_and_gossip,
    verify_prose_gossip_exchanges,
)
from app.engine.movement import (
    advance_all_offscreen_movements,
    build_movement_plan,
    compute_non_secret_reachable_location_ids,
    is_world_clock_parseable,
)
from app.engine.parties import find_member_party
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, MemoryShard
from app.schemas.party import (
    MovementEvent,
    MovementPlan,
    PartyEventDelta,
    USER_PARTY_MEMBER_ID,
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
    converted_set = {
        pid
        for pid in (ctx.party_event_delta.updated_party_ids or [])
        if pid in prior_parties_by_id
        and USER_PARTY_MEMBER_ID in prior_parties_by_id[pid].member_ids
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
            and USER_PARTY_MEMBER_ID not in p.member_ids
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
                    built_plan = build_movement_plan(
                        mode=extracted.mode,
                        current_location_id=p.location_id,
                        target_location_ids=extracted.target_location_ids,
                        routine_entries=extracted.routine_entries,
                        loop=extracted.loop,
                        dwell_minutes=extracted.dwell_minutes,
                        unit_speed_modifier=extracted.unit_speed_modifier,
                        edges=ctx.world_rec.edges,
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
) -> None:
    missed_events = [ev for ev in movement_events if ev.kind == "appointment_missed"]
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
                m for m in parties_by_id[ev.party_id].member_ids if m != USER_PARTY_MEMBER_ID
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
        and ctx.auto_extract_appointments_enabled
        and not ctx.is_narrator_turn
        and len(ctx.scene_characters) > 0
        and is_world_clock_parseable(ctx.new_timestamp)
    ):
        return

    allowed_locs = _resolve_allowed_routine_locations(ctx)
    if not allowed_locs:
        return

    effective_states: dict[str, CharacterStateSnapshot] = {
        **(ctx.completed_turn.character_states or {}),
        **ctx.updated_states_by_char,
    }
    parties = list(ctx.updated_world_snapshot.parties or [])
    co_present_npc_parties = [
        p
        for p in parties
        if USER_PARTY_MEMBER_ID not in p.member_ids and p.location_id == ctx.new_location_id
    ]
    chars_by_id: dict[str, CharacterRecord] = {}
    for ch in (*ctx.known_participants, *ctx.scene_characters):
        chars_by_id.setdefault(ch.id, ch)
    co_present_chars: list[CharacterRecord] = []
    for cid, ch in chars_by_id.items():
        st = effective_states.get(cid)
        if st is None or st.current_location_id != ctx.new_location_id:
            continue
        co_present_chars.append(ch)
    if not co_present_chars and not co_present_npc_parties:
        return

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
    if ctx.appointment_extractor_prompt_template is not None:
        try:
            sig = inspect.signature(extract_fn)
            has_varkw = any(
                param.kind == inspect.Parameter.VAR_KEYWORD
                for param in sig.parameters.values()
            )
            if has_varkw or "prompt_template" in sig.parameters:
                kwargs["prompt_template"] = ctx.appointment_extractor_prompt_template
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
                        if USER_PARTY_MEMBER_ID in c_party.member_ids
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


async def advance_movements_routines_and_gossip(ctx: ClerkTurnContext) -> None:
    """Advance off-screen movements, extract opt-in routines, and apply prose gossip protocol."""
    tick_char_plans: dict[str, MovementPlan | None] = {}
    moved_char_locs: dict[str, str] = {}
    movement_events: list[MovementEvent] = []

    if ctx.world_rec is not None:
        offscreen_input_states: dict[str, CharacterStateSnapshot] = {
            cid: st for cid, st in (ctx.completed_turn.character_states or {}).items()
        }
        for cid, st in ctx.updated_states_by_char.items():
            offscreen_input_states[cid] = st
        for cid, st in list(offscreen_input_states.items()):
            upd: dict[str, object] = {}
            if cid in ctx.resolved_end_locs and ctx.resolved_end_locs[cid] != st.current_location_id:
                upd["current_location_id"] = ctx.resolved_end_locs[cid]
            if cid in ctx.phase5_char_plans:
                upd["movement_plan"] = ctx.phase5_char_plans[cid]
            if upd:
                offscreen_input_states[cid] = st.model_copy(update=upd)

        (
            final_parties,
            tick_char_plans,
            moved_char_locs,
            movement_events,
        ) = advance_all_offscreen_movements(
            parties=ctx.updated_world_snapshot.parties,
            character_states=offscreen_input_states,
            character_names=ctx.char_name_map,
            edges=ctx.world_rec.edges,
            locations=ctx.world_rec.locations,
            start_player_location_id=ctx.active_location.id,
            new_player_location_id=ctx.new_location_id,
            elapsed_minutes=ctx.turn_elapsed,
            skip_party_ids=ctx.pre_on_scene_party_ids | ctx.excused_departed_party_ids,
            skip_character_ids=ctx.pre_on_scene_char_ids | ctx.excused_departed_char_ids,
            prev_world_timestamp=ctx.current_timestamp,
            new_world_timestamp=ctx.new_timestamp,
        )
        ctx.updated_world_snapshot.parties = final_parties
        await _extract_auto_routines_for_new_parties(ctx, movement_events)

    _sync_touched_character_movement_states(ctx, tick_char_plans, moved_char_locs)
    await _extract_auto_appointments_from_dialogue(ctx, movement_events)
    _record_missed_appointment_memories(ctx, movement_events)

    if movement_events:
        if ctx.party_event_delta is None:
            ctx.party_event_delta = PartyEventDelta()
        ctx.party_event_delta.movement_events.extend(movement_events)
        for mv_ev in movement_events:
            if mv_ev.kind in ("arrived_at_player_location", "auto_extracted_appointment") and mv_ev.note:
                ctx.party_event_delta.notes.append(mv_ev.note)

    ctx.verified_gossip = []
    if ctx.persona_snapshot is not None:
        gossip_speaker_id = (
            ctx.completed_turn.actor_id
            if ctx.completed_turn.actor_id not in ("__narrator__", "__solo__", "__arrival__")
            else None
        )
        ctx.verified_gossip = verify_prose_gossip_exchanges(
            raw_prose=ctx.completed_turn.raw_prose,
            present_characters=ctx.scene_characters,
            all_character_states=ctx.updated_states_by_char,
            persona_snapshot=ctx.persona_snapshot,
            current_player_state=ctx.current_player_state,
            speaker_id=gossip_speaker_id,
        )
        ctx.updated_states_by_char, ctx.current_player_state = (
            apply_turn_persona_state_and_gossip(
                turn_id=ctx.completed_turn.id,
                present_characters=ctx.scene_characters,
                character_states=ctx.updated_states_by_char,
                current_player_state=ctx.current_player_state,
                player_revealed_keys=ctx.completed_turn.pre_turn.revealed_persona_keys,
                verified_gossip_events=ctx.verified_gossip,
            )
        )
