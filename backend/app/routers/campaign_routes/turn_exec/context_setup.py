"""Campaign turn execution setup: branch/room loading, slash commands, and message validation."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any

from fastapi import HTTPException

from app.db.provider_store import ProviderStore
from app.dependencies import (
    get_effective_agent_dispatch_mode,
    get_effective_persona_disclosure_mode,
    get_effective_user_model_settings,
    get_repo,
    resolve_effective_models,
)
from app.engine.bundled_activation import filter_eligible_mention_characters
from app.engine.choices import DIRECTOR_CONTINUE_MESSAGE, filter_choices_to_present
from app.engine.mentions import (
    decompose_user_message,
    extract_narrator_prose_guidance,
    merge_prose_guidance,
)
from app.engine.movement import (
    compute_non_secret_reachable_location_ids,
    format_recent_arrivals_cue,
    get_in_transit_character_ids,
    mask_movement_events_for_player,
    preview_wait_interruption,
)
from app.engine.parties import (
    is_party_slash_command,
    parse_party_slash_command,
    resolve_location_override_movement,
    synthesize_party_action_message,
    validate_party_action,
)
from app.engine.phase2_context import (
    append_pending_join_arrival_cues,
    append_recent_fast_travel_cue,
    resolve_remote_comms_targets,
)
from app.engine.world_clock import (
    WaitValidationError,
    advance_world_timestamp,
    describe_world_timestamp,
    format_wait_duration_label,
    parse_wait_interval_minutes,
    parse_world_timestamp,
    resolve_target_timestamp_minutes,
)
from app.routers.campaign_routes.turn_exec.context_helpers import (
    apply_knock_or_threshold_targeting,
    build_player_state_fallback,
    collect_scene_and_world_entities,
    compute_turn_setup_fow_state,
    get_branch_retired_character_ids,
    partition_adjacent_threshold_mentions,
    resolve_pov_and_filter_participants,
)
from app.routers.campaign_routes.turn_exec.types import (
    TurnExecutionContext,
    assert_parent_turn_finalized,
    parse_search_slash_command,
    resolve_turn_attr,
)
from app.schemas.prose_diagnostics import AppliedProseHintRecord
from app.schemas.party import PartyActionSpec
from app.schemas.turn import SEARCH_COOLDOWN_TURNS
from app.schemas.world import is_edge_revealed


def _load_and_materialize_campaign(ctx: TurnExecutionContext, repo: Any) -> Any:
    campaign = repo.get_campaign(ctx.campaign_id, owner_id=ctx.owner_id)
    if getattr(campaign, "persona_id", None) and not getattr(campaign, "persona_character_id", None):
        materialize_fn = getattr(repo, "ensure_campaign_persona_materialized", None)
        if callable(materialize_fn):
            materialize_fn(campaign.id, owner_id=ctx.owner_id)
            campaign = repo.get_campaign(ctx.campaign_id, owner_id=ctx.owner_id)
    return campaign


def _resolve_parent_pov_location_id(parent_turn: Any, pov_actor_id: str | None) -> str:
    pov_state = parent_turn.character_states.get(pov_actor_id) if pov_actor_id else None
    if pov_state is not None and pov_state.current_location_id:
        return pov_state.current_location_id
    return parent_turn.world_snapshot.active_location_id


def _load_branch_participants_and_location(ctx: TurnExecutionContext) -> None:
    repo = resolve_turn_attr("get_repo", get_repo)()
    ctx.repo = repo
    ctx.provider_store = getattr(repo, "providers", None) or (
        ProviderStore(repo.db_path) if getattr(repo, "db_path", None) else None
    )
    campaign = _load_and_materialize_campaign(ctx, repo)
    ctx.campaign = campaign

    parent_id = ctx.req.parent_turn_id or campaign.active_leaf_turn_id
    if not parent_id:
        raise RuntimeError(f"Campaign '{ctx.campaign_id}' has no parent turn node")

    branch_turns = repo.get_branch_turn_chain(parent_id, campaign_id=campaign.id)
    if not branch_turns:
        raise KeyError(f"Turn '{parent_id}' not found in campaign '{ctx.campaign_id}'")
    valid_turn_ids = {t.id for t in branch_turns}
    parent_turn = branch_turns[-1]
    assert_parent_turn_finalized(parent_turn)
    ctx.branch_turns = branch_turns
    ctx.valid_turn_ids = valid_turn_ids
    ctx.parent_turn = parent_turn

    persona_snapshot = campaign.persona_snapshot
    ctx.persona_snapshot = persona_snapshot

    world = repo.get_world(
        campaign.world_id,
        valid_turn_ids=valid_turn_ids,
        campaign_id=campaign.id,
    )
    ctx.world = world
    primary_character = (
        repo.get_character(
            campaign.character_id, campaign_id=campaign.id, valid_turn_ids=valid_turn_ids
        )
        if campaign.character_id
        else None
    )
    ctx.primary_character = primary_character

    retired_ids = get_branch_retired_character_ids(repo, campaign.id, valid_turn_ids)
    raw_pids = list(parent_turn.character_states.keys()) if parent_turn.character_states else ([campaign.character_id] if campaign.character_id else [])
    participant_ids = [cid for cid in raw_pids if cid not in retired_ids]
    persona_char_id, pov_actor_id, pov_actor_record, participants = resolve_pov_and_filter_participants(ctx, participant_ids)
    ctx.persona_character_id = persona_char_id
    ctx.pov_actor_id = pov_actor_id
    ctx.pov_actor_record = pov_actor_record
    ctx.current_player_state = build_player_state_fallback(
        repo, turn_id=parent_turn.id, parent_turn=parent_turn, persona_snapshot=persona_snapshot,
        pov_actor_id=pov_actor_id, persona_character_id=persona_char_id, pov_actor_record=pov_actor_record,
    )
    ctx.participants = participants
    ctx.participants_by_id = {c.id: c for c in participants}

    parent_active_loc_id = _resolve_parent_pov_location_id(parent_turn, ctx.pov_actor_id)
    ctx.parent_active_loc_id = parent_active_loc_id
    active_parties = list(parent_turn.world_snapshot.parties or [])
    if ctx.req.override_location_id and ctx.req.override_location_id != parent_active_loc_id:
        override_loc = repo.get_location(ctx.req.override_location_id, campaign_id=campaign.id)
        if override_loc.world_id == world.id:
            active_location = override_loc
            if active_location.created_at_turn_id:
                ctx.valid_turn_ids = set(ctx.valid_turn_ids) | {active_location.created_at_turn_id}
            all_char_locations = {
                cid: st.current_location_id for cid, st in parent_turn.character_states.items()
            }
            updated_override_plans = {}
            active_parties, updated_char_locs, _moving = resolve_location_override_movement(
                prior_parties=active_parties,
                old_loc_id=parent_active_loc_id,
                target_loc_id=active_location.id,
                all_char_locations=all_char_locations,
                move_mode="party",
                turn_id=parent_turn.id,
                name_map={c.id: c.name for c in participants},
                edges=world.edges,
                valid_location_ids={loc.id for loc in world.locations},
                prior_char_movement_plans={
                    cid: st.movement_plan for cid, st in parent_turn.character_states.items()
                },
                updated_char_plans_out=updated_override_plans,
                world_timestamp=parent_turn.world_snapshot.world_timestamp,
                player_actor_id=ctx.pov_actor_id,
                persona_character_id=ctx.persona_character_id,
            )
            parent_turn.world_snapshot.active_location_id = active_location.id
            parent_turn.world_snapshot.parties = active_parties
            for cid, st in parent_turn.character_states.items():
                if cid in updated_char_locs:
                    st.current_location_id = updated_char_locs[cid]
                if cid in updated_override_plans:
                    st.movement_plan = updated_override_plans[cid]
            if (
                ctx.pov_actor_id
                and ctx.pov_actor_id in parent_turn.character_states
                and ctx.pov_actor_id not in updated_char_locs
            ):
                parent_turn.character_states[ctx.pov_actor_id].current_location_id = active_location.id
            p_state = parent_turn.character_state
            if p_state is not None:
                if p_state.character_id in updated_char_locs:
                    p_state.current_location_id = updated_char_locs[p_state.character_id]
                if p_state.character_id in updated_override_plans:
                    p_state.movement_plan = updated_override_plans[p_state.character_id]
        else:
            active_location = repo.get_location(parent_active_loc_id, campaign_id=campaign.id)
    else:
        active_location = repo.get_location(parent_active_loc_id, campaign_id=campaign.id)

    ctx.active_parties = active_parties
    ctx.active_location = active_location
    ctx.location_changed = active_location.id != parent_active_loc_id
    if ctx.req.override_location_id and ctx.req.override_location_id != parent_active_loc_id:
        ctx.origin_location_id = parent_active_loc_id
    elif len(branch_turns) >= 2:
        ctx.origin_location_id = _resolve_parent_pov_location_id(branch_turns[-2], ctx.pov_actor_id)


def _populate_scene_visibility_and_entities(ctx: TurnExecutionContext) -> None:
    repo = ctx.repo
    world = ctx.world
    parent_turn = ctx.parent_turn
    active_location = ctx.active_location

    all_neighbors = repo.get_neighbor_locations(
        world.id,
        active_location.id,
        valid_turn_ids=ctx.valid_turn_ids,
        campaign_id=ctx.campaign.id,
    )
    prior_revealed_edge_ids, setup_visited_loc_ids, _ = compute_turn_setup_fow_state(ctx)
    revealed_edge_id_set, revealed_edge_pairs = repo._resolve_revealed_edge_state(
        world.id, prior_revealed_edge_ids
    )
    ctx.prior_revealed_edge_ids = prior_revealed_edge_ids
    ctx.revealed_edge_id_set = revealed_edge_id_set
    ctx.neighbors = [
        nb for nb in all_neighbors
        if not nb.is_secret
        or is_edge_revealed(nb.edge_id, active_location.id, nb.destination.id, revealed_edge_id_set, revealed_edge_pairs)
    ]
    ctx.undiscovered_secret_neighbors = [
        nb for nb in all_neighbors
        if nb.is_secret
        and not is_edge_revealed(nb.edge_id, active_location.id, nb.destination.id, revealed_edge_id_set, revealed_edge_pairs)
    ]
    ctx.episodic_chunks = repo.get_branch_episodic_chunks(ctx.campaign.id, ctx.valid_turn_ids)

    in_transit_ids = get_in_transit_character_ids(
        ctx.active_parties,
        parent_turn.character_states,
        player_actor_id=ctx.pov_actor_id,
        persona_character_id=ctx.persona_character_id,
    )
    present_characters = [
        c
        for c in ctx.participants
        if c.id not in in_transit_ids
        and c.id in parent_turn.character_states
        and parent_turn.character_states[c.id].current_location_id == active_location.id
    ]
    ctx.present_characters = present_characters
    ctx.present_char_ids = {c.id for c in present_characters}

    parent_ped = parent_turn.post_turn.party_event_delta if parent_turn.post_turn else None
    raw_arrival_events = list(parent_ped.movement_events) if parent_ped else []
    start_loc_id = next(
        (loc.id for loc in world.locations if loc.is_starting_location),
        world.locations[0].id if world.locations else active_location.id,
    )
    reachable_loc_ids = compute_non_secret_reachable_location_ids(
        world.locations,
        world.edges,
        start_location_id=start_loc_id,
        revealed_edge_ids=revealed_edge_id_set,
        revealed_edge_pairs=revealed_edge_pairs,
        visited_location_ids=setup_visited_loc_ids,
        current_location_id=active_location.id,
    )
    ctx.reachable_loc_ids = reachable_loc_ids
    eff_arrival_events = mask_movement_events_for_player(
        raw_arrival_events,
        edges=world.edges,
        revealed_edge_ids=revealed_edge_id_set,
        revealed_edge_pairs=revealed_edge_pairs,
        non_secret_reachable_ids=reachable_loc_ids,
    )
    present_npc_party_ids = {
        p.id
        for p in ctx.active_parties
        if p.location_id == active_location.id
        and not (p.movement_plan is not None and p.movement_plan.in_transit)
    }
    present_arrival_events = [
        ev
        for ev in eff_arrival_events
        if (ev.unit_kind == "solo" and ev.character_id in ctx.present_char_ids)
        or (ev.unit_kind == "party" and ev.party_id in present_npc_party_ids)
    ]
    recent_arrivals_cue = format_recent_arrivals_cue(
        present_arrival_events,
        location_names={loc.id: loc.name for loc in world.locations},
        active_location_id=active_location.id,
    )
    base_join_cue = append_pending_join_arrival_cues(
        recent_arrivals_cue,
        leaf_turn=parent_turn,
        active_location=active_location,
        present_characters=present_characters,
    )
    ctx.recent_arrivals_cue = append_recent_fast_travel_cue(
        base_join_cue,
        branch_turns=ctx.branch_turns,
    )
    _collect_scene_and_world_entities(ctx)


def _collect_scene_and_world_entities(ctx: TurnExecutionContext) -> None:
    collect_scene_and_world_entities(ctx)


def _detect_auto_narrator_and_search(ctx: TurnExecutionContext) -> bool:
    eff_actor, eff_clerk, eff_wm_turns, eff_max_flags = get_effective_user_model_settings(
        ctx.owner_id
    )
    eff_models = resolve_turn_attr("resolve_effective_models", resolve_effective_models)(
        ctx.owner_id
    )
    ctx.base_actor = eff_actor
    ctx.base_clerk = eff_clerk
    ctx.eff_actor = eff_actor
    ctx.eff_clerk = eff_clerk
    ctx.eff_models = eff_models
    ctx.routing_config = eff_models.model_routing
    ctx.eff_wm_turns = eff_wm_turns
    ctx.eff_max_flags = eff_max_flags
    ctx.eff_dispatch_mode = get_effective_agent_dispatch_mode(ctx.owner_id)
    ctx.eff_disclosure_mode = get_effective_persona_disclosure_mode(ctx.owner_id)
    ctx.effective_prompts = ctx.repo.resolve_effective_prompts(
        user_id=ctx.owner_id, campaign_id=ctx.campaign.id
    )

    effective_user_message, extracted_prose_guidance, narrator_guidance_lines = (
        extract_narrator_prose_guidance(ctx.req.user_message)
    )
    ctx.effective_prose_guidance = merge_prose_guidance(
        extracted_prose_guidance, ctx.req.prose_guidance
    )
    ctx.effective_applied_prose_hints = _sanitize_applied_prose_hints(
        ctx.req.applied_prose_hints,
        ctx.effective_prose_guidance,
    )
    saw_narrator_line = len(narrator_guidance_lines) > 0

    is_search_action = bool(ctx.req.search_action)
    search_focus = (
        ctx.req.search_focus.strip()[:240]
        if (ctx.req.search_focus and ctx.req.search_focus.strip())
        else None
    )
    is_search_slash, parsed_search_focus = parse_search_slash_command(effective_user_message)
    if not is_search_action and ctx.req.narrative_mode == "standard" and is_search_slash:
        is_search_action = True
        if not search_focus and parsed_search_focus:
            search_focus = parsed_search_focus

    if ctx.req.narrative_mode == "standard" and effective_user_message:
        lower_msg = effective_user_message.lower()
        if lower_msg.startswith("[describe the current scene"):
            ctx.req.narrative_mode = "describe"
        elif lower_msg.startswith("[advance the story") or (
            lower_msg.startswith("[")
            and ("wait for" in lower_msg or "minutes elapse" in lower_msg)
        ):
            ctx.req.narrative_mode = "advance"
        elif lower_msg.startswith("[introduce a complication") or lower_msg.startswith(
            "[introduce an unexpected complication"
        ):
            ctx.req.narrative_mode = "complication"
            dir_match = re.search(
                r"^\[introduce a complication:(.*)\]$", effective_user_message, re.IGNORECASE
            )
            if dir_match and not ctx.req.narrator_directive:
                ctx.req.narrator_directive = dir_match.group(1).strip()
        elif lower_msg.startswith("[perception check") or lower_msg.startswith("[examine the scene"):
            ctx.req.narrative_mode = "custom"
            dir_match = re.search(
                r"^\[perception check:(.*)\]$", effective_user_message, re.IGNORECASE
            )
            if dir_match:
                ctx.req.narrator_directive = dir_match.group(1).strip()
            else:
                ctx.req.narrator_directive = (
                    effective_user_message.replace("[", "").replace("]", "").strip()
                )
        elif ctx.req.parent_turn_id and ctx.campaign.active_leaf_turn_id:
            try:
                active_leaf = ctx.repo.get_turn_node(ctx.campaign.active_leaf_turn_id)
                if (
                    active_leaf.parent_turn_id == ctx.req.parent_turn_id
                    and active_leaf.actor_id == "__narrator__"
                    and active_leaf.user_message.strip() == effective_user_message
                ):
                    ctx.req.narrative_mode = "custom"
                    ctx.req.narrator_directive = effective_user_message
            except KeyError:
                pass

    ctx.effective_user_message = effective_user_message
    ctx.is_search_action = is_search_action
    ctx.search_focus = search_focus
    ctx.is_narrator = ctx.req.narrative_mode in ("describe", "advance", "complication", "custom")
    ctx.is_solo = (not ctx.is_narrator) and (len(ctx.present_characters) == 0)
    return saw_narrator_line


def _validate_and_finalize_user_message(
    ctx: TurnExecutionContext,
    *,
    saw_narrator_line: bool,
) -> None:
    effective_user_message = ctx.effective_user_message
    message_is_synthetic = False
    effective_party_action: PartyActionSpec | None = ctx.req.party_action
    if effective_party_action is not None:
        if ctx.is_narrator:
            raise HTTPException(
                status_code=422,
                detail="Party actions cannot be executed in narrator modes.",
            )
        try:
            effective_party_action = validate_party_action(
                effective_party_action,
                all_characters=ctx.participants,
                present_character_ids=ctx.present_char_ids,
                active_parties=ctx.active_parties,
                player_actor_id=ctx.pov_actor_id,
                persona_character_id=ctx.persona_character_id,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail="Invalid party action for current room and party state.",
            ) from exc
        if not effective_user_message or is_party_slash_command(effective_user_message):
            effective_user_message = synthesize_party_action_message(
                effective_party_action, {c.id: c.name for c in ctx.participants}
            )
            message_is_synthetic = True
    elif is_party_slash_command(effective_user_message):
        if ctx.is_narrator:
            raise HTTPException(
                status_code=422,
                detail="Party slash commands cannot be executed in narrator modes.",
            )
        loc_names = {loc.id: loc.name for loc in ctx.world.locations}
        char_locs_map = {
            cid: st.current_location_id for cid, st in ctx.parent_turn.character_states.items()
        }
        parsed_pa, parse_err = parse_party_slash_command(
            effective_user_message,
            all_characters=ctx.participants,
            present_character_ids=ctx.present_char_ids,
            active_parties=ctx.active_parties,
            location_name_by_id=loc_names,
            char_locations=char_locs_map,
            player_actor_id=ctx.pov_actor_id,
            persona_character_id=ctx.persona_character_id,
        )
        if parse_err is not None or parsed_pa is None:
            raise HTTPException(
                status_code=422,
                detail="Invalid /party command for current room and party state.",
            )
        try:
            effective_party_action = validate_party_action(
                parsed_pa,
                all_characters=ctx.participants,
                present_character_ids=ctx.present_char_ids,
                active_parties=ctx.active_parties,
                player_actor_id=ctx.pov_actor_id,
                persona_character_id=ctx.persona_character_id,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail="Invalid /party command for current room and party state.",
            ) from exc
        effective_user_message = synthesize_party_action_message(
            effective_party_action, {c.id: c.name for c in ctx.participants}
        )
        message_is_synthetic = True
        ctx.is_solo = False

    if ctx.is_search_action and (
        not effective_user_message or parse_search_slash_command(effective_user_message)[0]
    ):
        effective_user_message = (
            f"I carefully search around {ctx.search_focus}."
            if ctx.search_focus
            else f"I carefully search {ctx.active_location.name}."
        )
        message_is_synthetic = True

    effective_user_message, knock_synth = apply_knock_or_threshold_targeting(
        ctx, effective_user_message
    )
    if knock_synth:
        message_is_synthetic = True

    if not effective_user_message:
        if ctx.applied_choices:
            effective_user_message = DIRECTOR_CONTINUE_MESSAGE
            message_is_synthetic = True
        elif ctx.req.narrative_mode == "describe":
            effective_user_message = "[Describe the current scene]"
        elif ctx.req.narrative_mode == "advance":
            if ctx.locked_wait_minutes:
                span_lbl = format_wait_duration_label(ctx.locked_wait_minutes)
                if ctx.req.target_world_timestamp and ctx.locked_wait_target_timestamp:
                    target_disp = (
                        ctx.locked_wait_target_timestamp
                        if ctx.locked_wait_minutes >= 1440
                        else ctx.locked_wait_target_timestamp.split()[-1]
                    )
                    effective_user_message = (
                        f"[Advance the story: wait until {target_disp} ({span_lbl})]"
                    )
                else:
                    effective_user_message = f"[Advance the story: wait for {span_lbl}]"
            elif ctx.req.narrator_directive:
                effective_user_message = f"[Advance the story: {ctx.req.narrator_directive}]"
            else:
                effective_user_message = "[Advance the story without player action]"
        elif ctx.req.narrative_mode == "complication":
            effective_user_message = (
                f"[Introduce a complication: {ctx.req.narrator_directive}]"
                if ctx.req.narrator_directive
                else "[Introduce an unexpected complication or external event]"
            )
        elif ctx.req.narrative_mode == "custom":
            effective_user_message = ctx.req.narrator_directive or "[Director request]"
        elif (ctx.req.fast_travel_target_location_id or "").strip():
            effective_user_message = "[Fast travel]"
            message_is_synthetic = True
        elif ctx.effective_prose_guidance or saw_narrator_line:
            raise HTTPException(
                status_code=422,
                detail="Add an action or dialogue alongside @narrator:, or use /narrate for a Narrator-only turn.",
            )
        else:
            raise HTTPException(status_code=400, detail="User message cannot be empty")

    ctx.effective_user_message = effective_user_message
    ctx.message_is_synthetic = message_is_synthetic
    ctx.effective_party_action = effective_party_action


def _sanitize_applied_prose_hints(
    raw_hints: list[AppliedProseHintRecord],
    effective_prose_guidance: str | None,
) -> list[AppliedProseHintRecord]:
    if not effective_prose_guidance or not raw_hints:
        return []
    seen_ids: set[str] = set()
    cleaned: list[AppliedProseHintRecord] = []
    for hint in raw_hints:
        hid = hint.hint_id.strip()
        if not hid or hid in seen_ids:
            continue
        seen_ids.add(hid)
        scoped_actors: list[str] = []
        seen_actors: set[str] = set()
        for aid in hint.scoped_actor_ids or []:
            clean_aid = aid.strip()[:128]
            if clean_aid and clean_aid not in seen_actors:
                seen_actors.add(clean_aid)
                scoped_actors.append(clean_aid)
                if len(scoped_actors) >= 12:
                    break
        cleaned.append(
            hint.model_copy(
                update={
                    "hint_id": hid,
                    "avoided_on_turn": None,
                    "scoped_actor_ids": scoped_actors,
                }
            )
        )
        if len(cleaned) >= 12:
            break
    return cleaned


def _extract_advance_directive_candidate(ctx: TurnExecutionContext) -> str:
    directive = (ctx.req.narrator_directive or "").strip()
    if directive:
        return directive
    msg = (ctx.effective_user_message or "").strip()
    lower = msg.lower()
    if lower.startswith("[advance the story:") and msg.endswith("]"):
        return msg[len("[advance the story:") : -1].strip()
    return ""


def _resolve_deterministic_wait(ctx: TurnExecutionContext) -> None:
    parent_ts = ctx.parent_turn.world_snapshot.world_timestamp
    raw_target = (ctx.req.target_world_timestamp or "").strip() or None
    if raw_target is not None:
        if ctx.req.narrative_mode != "advance":
            raise WaitValidationError(
                "target_world_timestamp is only supported when narrative_mode is 'advance'."
            )
        if ctx.req.duration_minutes is not None:
            raise WaitValidationError(
                "Provide either duration_minutes or target_world_timestamp, not both."
            )
        res = resolve_target_timestamp_minutes(raw_target, parent_ts)
        if res.kind == "invalid":
            raise WaitValidationError(res.error_message or "Invalid target timestamp.")
        ctx.locked_wait_minutes = res.minutes
        ctx.locked_wait_target_timestamp = res.target_timestamp
    elif ctx.req.narrative_mode == "advance":
        if ctx.req.duration_minutes is not None:
            ctx.locked_wait_minutes = int(ctx.req.duration_minutes)
            if parse_world_timestamp(parent_ts) is not None:
                ctx.locked_wait_target_timestamp = advance_world_timestamp(
                    parent_ts, ctx.locked_wait_minutes
                )
        else:
            candidate = _extract_advance_directive_candidate(ctx)
            res = parse_wait_interval_minutes(candidate, parent_ts)
            if res.kind == "invalid":
                raise WaitValidationError(res.error_message or "Invalid wait duration.")
            if res.minutes is not None:
                ctx.locked_wait_minutes = res.minutes
                ctx.locked_wait_target_timestamp = res.target_timestamp

    ctx.wait_interruption_notes = []
    orig_wait_minutes = ctx.locked_wait_minutes
    if ctx.req.narrative_mode == "advance" and ctx.locked_wait_minutes is not None:
        wait_pov = getattr(ctx, "pov_actor_id", None)
        wait_persona = getattr(ctx, "persona_character_id", None)
        clamp_preview = preview_wait_interruption(
            parties=ctx.parent_turn.world_snapshot.parties,
            character_states=ctx.parent_turn.character_states,
            character_names={c.id: c.name for c in ctx.participants},
            edges=ctx.world.edges,
            locations=ctx.world.locations,
            active_location_id=ctx.active_location.id,
            prev_world_timestamp=parent_ts,
            locked_wait_minutes=ctx.locked_wait_minutes,
            edge_block_overrides=ctx.parent_turn.world_snapshot.edge_block_overrides,
            player_actor_id=wait_pov,
            persona_character_id=(wait_persona if (not wait_pov or wait_pov == wait_persona) else None),
        )
        if clamp_preview is not None:
            ctx.locked_wait_minutes = clamp_preview.clamped_minutes
            if clamp_preview.clamped_timestamp:
                ctx.locked_wait_target_timestamp = clamp_preview.clamped_timestamp
            ctx.wait_interruption_notes = list(clamp_preview.notes)

    ctx.effective_narrator_directive = ctx.req.narrator_directive
    if ctx.req.narrative_mode == "advance" and ctx.locked_wait_minutes is not None:
        span_lbl = format_wait_duration_label(ctx.locked_wait_minutes)
        if ctx.wait_interruption_notes:
            prefix_cue = (
                f" Wait was interrupted after {span_lbl}: "
                if (orig_wait_minutes is None or ctx.locked_wait_minutes < orig_wait_minutes)
                else f" At the end of the wait ({span_lbl}): "
            )
            interruption_tail = prefix_cue + "; ".join(ctx.wait_interruption_notes)
        else:
            interruption_tail = ""
        if ctx.locked_wait_target_timestamp and parse_world_timestamp(parent_ts) is not None:
            ctx.effective_narrator_directive = (
                f"Depict the passage of time ({span_lbl}): clock advances from "
                f"{describe_world_timestamp(parent_ts)} to "
                f"{describe_world_timestamp(ctx.locked_wait_target_timestamp)}. "
                "Detail environmental shifts, ambient sounds, lighting cycles, weather, or routine ambience across this exact span without player character actions."
                + interruption_tail
            )
        else:
            ctx.effective_narrator_directive = (
                f"Depict the passage of time ({span_lbl}). "
                "Detail environmental shifts, ambient sounds, lighting cycles, weather, or routine ambience without player character actions."
                + interruption_tail
            )


async def prepare_turn_context(ctx: TurnExecutionContext) -> AsyncIterator[dict[str, Any]]:
    """Load branch context, validate commands/choices, and yield `choices_adjusted` if filtered."""
    _load_branch_participants_and_location(ctx)
    _populate_scene_visibility_and_entities(ctx)
    saw_narrator_line = _detect_auto_narrator_and_search(ctx)
    _resolve_deterministic_wait(ctx)

    if ctx.is_search_action and ctx.is_narrator:
        raise HTTPException(
            status_code=422,
            detail="/search cannot be executed in narrator modes.",
        )
    applied_choices = dict(ctx.req.character_choices)
    if applied_choices and ctx.is_narrator:
        raise HTTPException(
            status_code=422,
            detail="Director choices cannot be applied in narrator modes.",
        )

    next_depth = ctx.parent_turn.depth_index + 1
    prior_search_depths = dict(
        ctx.parent_turn.world_snapshot.location_search_last_turn_depth or {}
    )
    ctx.next_depth = next_depth
    ctx.prior_search_depths = prior_search_depths
    if ctx.is_search_action and not ctx.campaign.world_settings.unlock_lore:
        last_search_depth = prior_search_depths.get(ctx.active_location.id)
        if last_search_depth is not None and (next_depth - last_search_depth) < SEARCH_COOLDOWN_TURNS:
            remaining_cd = SEARCH_COOLDOWN_TURNS - (next_depth - last_search_depth)
            raise HTTPException(
                status_code=409,
                detail=f"Search is on cooldown in this room ({remaining_cd} turn{'s' if remaining_cd != 1 else ''} remaining).",
            )

    applied_choices, dropped_ids = filter_choices_to_present(
        applied_choices, ctx.present_char_ids
    )
    ctx.applied_choices = applied_choices
    if dropped_ids:
        yield {
            "event": "choices_adjusted",
            "data": {"dropped_character_ids": dropped_ids},
        }

    _validate_and_finalize_user_message(ctx, saw_narrator_line=saw_narrator_line)

    ctx.primary_is_present = bool(
        ctx.primary_character is not None and ctx.primary_character.id in ctx.present_char_ids
    )
    campaign_voice = ctx.campaign.world_settings.narrative_voice
    ctx.effective_narrative_voice = (
        "storyteller"
        if (
            campaign_voice == "first_person"
            and not ctx.is_narrator
            and not ctx.is_solo
            and not ctx.primary_is_present
        )
        else campaign_voice
    )
    ctx.effective_zone1_template = (
        ctx.effective_prompts.get("narrator_zone1_system")
        if (ctx.is_narrator or ctx.is_solo)
        else (
            ctx.effective_prompts.get("actor_zone1_storyteller_system")
            if ctx.effective_narrative_voice == "storyteller"
            else ctx.effective_prompts.get("actor_zone1_system")
        )
    )
    if ctx.primary_character is not None:
        parent_primary_state = ctx.parent_turn.character_states.get(
            ctx.primary_character.id, ctx.parent_turn.character_state
        )
        ctx.primary_true_loc_id = (
            parent_primary_state.current_location_id
            if parent_primary_state is not None
            and parent_primary_state.character_id == ctx.primary_character.id
            else ctx.active_location.id
        )
    else:
        ctx.primary_true_loc_id = ctx.active_location.id
    remote_enabled = bool(getattr(ctx.campaign.world_settings, "remote_comms_enabled", True))
    adj_threshold_map = partition_adjacent_threshold_mentions(ctx, ctx.participants)
    adj_allow_ids = set(adj_threshold_map.keys())
    eff_met_ids = (
        list(ctx.pov_discovered_state.met_character_ids)
        if (ctx.pov_discovered_state is not None and not ctx.campaign.world_settings.unlock_lore)
        else ctx.parent_turn.world_snapshot.met_character_ids
    )
    eligible_mention_chars = filter_eligible_mention_characters(
        ctx.participants,
        present_character_ids=ctx.present_char_ids,
        met_character_ids=eff_met_ids,
        parties=ctx.active_parties,
        character_states=ctx.parent_turn.character_states,
        unlock_lore=bool(ctx.campaign.world_settings.unlock_lore),
        always_allow_character_ids=adj_allow_ids,
    )
    ctx.decomposed_msg = decompose_user_message(
        ctx.effective_user_message,
        campaign_characters=eligible_mention_chars,
        present_character_ids=ctx.present_char_ids,
        allow_remote_mentions=remote_enabled,
        always_allow_character_ids=adj_allow_ids,
    )
    if not ctx.is_narrator and remote_enabled:
        remote_pool = [c for c in eligible_mention_chars if c.id not in adj_threshold_map]
        ctx.remote_comms_characters, ctx.remote_comms_overflow_names = resolve_remote_comms_targets(
            ctx.decomposed_msg,
            remote_pool,
            ctx.present_char_ids,
        )
    else:
        ctx.remote_comms_characters = []
        ctx.remote_comms_overflow_names = []
