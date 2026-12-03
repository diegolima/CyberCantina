"""Campaign turn execution pipeline, SSE streaming, and synchronous turn submission."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import uuid

from app.auth import get_current_user
from app.config import settings
from app.dependencies import (
    get_effective_agent_dispatch_mode,
    get_effective_persona_disclosure_mode,
    get_effective_user_model_settings,
    get_repo,
    resolve_effective_models,
)
from app.engine.affective_engine import (
    compute_provisional_cognition_preview,
    ensure_snapshot_care_state,
    materialize_snapshot_with_care,
)
from app.engine.llm_client import ContentFilterBlockedError
from app.engine.mentions import (
    decompose_user_message,
    extract_narrator_prose_guidance,
    merge_prose_guidance,
)
from app.engine.model_router import (
    ResolvedRouteExecution,
    StrictRoutingUnavailableError,
    build_primary_execution,
    build_recent_turns_excerpt,
    build_rule_execution,
    classify_routing_standalone,
    finalize_classification_or_sticky,
    find_rule_by_id,
    format_strict_routing_user_message,
    get_llm_scorable_rules,
    match_fast_trigger,
    profiles_match,
    resolve_fallback_rule,
    resolve_rule_profiles,
    resolve_sticky_carryover,
)
from app.engine.movement import (
    compute_non_secret_reachable_location_ids,
    format_recent_arrivals_cue,
    get_in_transit_character_ids,
    mask_movement_events_for_player,
)
from app.engine.parties import (
    is_party_slash_command,
    parse_party_slash_command,
    resolve_location_override_movement,
    synthesize_party_action_message,
    validate_party_action,
)
from app.engine.spatial_geometry import select_candidate_known_locations
from app.db.provider_store import ProviderStore
from app.db.repos.turns import resolve_effective_location_props
from app.engine.phase1_pre import run_phase1_pre_analysis, select_prioritized_known_entities
from app.engine.phase2_context import (
    append_pending_join_arrival_cues,
    assemble_four_zone_messages,
    merge_zone4_recalled_items,
    resolve_actor_context_ceiling,
    resolve_character_previous_state,
    resolve_effective_recall_prose_budget,
    resolve_phase2_turn_context,
    select_newly_discovered_hidden_props,
    select_newly_discovered_secret_edges,
)
from app.engine.prop_spawn import (
    generate_crit_auto_spawn_prop,
    is_crit_auto_spawn_eligible,
)
from app.schemas.world import LocationProp, is_edge_revealed
from app.engine.phase3_cognition import run_phase3_multi_cognition
from app.engine.phase4_prose import stream_phase4_prose
from app.engine.phase5_clerk import run_phase5_post_turn_clerk
from app.engine.telemetry import TurnTelemetryCollector, active_turn_telemetry
from app.providers.local_relay import (
    RelayRemoteError,
    RelayUnavailableError,
)
from app.schemas.auth import UserProfile
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
    format_item_names,
)
from app.schemas.party import PartyActionSpec
from app.schemas.persona import (
    PersonaRecord,
    PersonaTurnStateSnapshot,
)
from app.schemas.turn import (
    SEARCH_COOLDOWN_TURNS,
    CampaignStateBundle,
    MechanicsTrigger,
    Phase3ProgressEvent,
    Phase5ProgressEvent,
    PreTurnAnalysis,
    SpawnedLocationProp,
    TurnSubmitRequest,
    WorldStateSnapshot,
)
from app.security.log_sanitize import sanitize_log_value
from collections.abc import AsyncIterator
from dataclasses import dataclass
from fastapi import (
    Depends,
    HTTPException,
)
from fastapi.responses import StreamingResponse
from typing import Any
from app.routers.campaign_routes.schemas_and_gate import (
    _resolve_facade_attr,
    campaign_turn_gate,
    logger,
    router,
)

_SEARCH_SLASH_COMMANDS = ("/search", "/investigate", "/inspect")


def _parse_search_slash_command(message: str) -> tuple[bool, str | None]:
    """Parse `/search [focus]` (and `/investigate`, `/inspect`) in guaranteed O(n) time."""
    if not message or "\n" in message or "\r" in message:
        return False, None
    lower = message.lower()
    for cmd in _SEARCH_SLASH_COMMANDS:
        if lower == cmd:
            return True, None
        if lower.startswith(cmd) and message[len(cmd)].isspace():
            focus = message[len(cmd) :].strip()
            return True, (focus[:240] if focus else None)
    return False, None

# ------------------------------------------------------------------
# 4-Phase Turn Execution Pipeline (SSE Stream & Sync REST)
# ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _StreamPacketItem:
    event: str
    data: dict[str, Any]


@dataclass(frozen=True, slots=True)
class _StreamErrorItem:
    exception: BaseException


@dataclass(frozen=True, slots=True)
class _StreamDoneSentinel:
    pass


_PhaseQueueItem = _StreamPacketItem | _StreamErrorItem | _StreamDoneSentinel


_Phase4QueueItem = _PhaseQueueItem


_Phase5QueueItem = _PhaseQueueItem


async def _execute_turn_stream_events(
    campaign_id: str,
    req: TurnSubmitRequest,
    owner_id: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Serialize per-campaign turn execution through CampaignTurnGate until Phase 5 commits."""
    telemetry_tok = active_turn_telemetry.set(TurnTelemetryCollector())
    try:
        async with campaign_turn_gate.lock_for(campaign_id):
            async with contextlib.aclosing(
                _execute_turn_stream_events_unlocked(
                    campaign_id, req, owner_id=owner_id
                )
            ) as stream:
                async for packet in stream:
                    yield packet
    finally:
        active_turn_telemetry.reset(telemetry_tok)


def _assert_parent_turn_finalized(parent_turn: Any) -> None:
    """Reject advancing or branching from a turn whose Phase 5 state sync is still pending."""
    if parent_turn.telemetry and parent_turn.telemetry.phase5_pending:
        raise HTTPException(
            status_code=409,
            detail=(
                "The active turn is still awaiting state finalization (Phase 5). "
                "Retry State Sync before continuing or branching from it."
            ),
        )


async def _execute_turn_stream_events_unlocked(
    campaign_id: str,
    req: TurnSubmitRequest,
    owner_id: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Orchestrate Phases 1, 2, 3, and 4 for a single turn, yielding structured events."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    campaign = repo.get_campaign(campaign_id, owner_id=owner_id)
    parent_id = req.parent_turn_id or campaign.active_leaf_turn_id
    if not parent_id:
        raise RuntimeError(f"Campaign '{campaign_id}' has no parent turn node")

    # Resolve parent branch chain (allows instantaneous swipe/branch from any node!)
    branch_turns = repo.get_branch_turn_chain(parent_id, campaign_id=campaign.id)
    if not branch_turns:
        raise KeyError(f"Turn '{parent_id}' not found in campaign '{campaign_id}'")
    valid_turn_ids = {t.id for t in branch_turns}
    parent_turn = branch_turns[-1]
    _assert_parent_turn_finalized(parent_turn)

    persona_snapshot: PersonaRecord | None = campaign.persona_snapshot
    current_player_state: PersonaTurnStateSnapshot | None = repo.get_campaign_persona_turn_state(parent_turn.id)
    if current_player_state is None:
        current_player_state = PersonaTurnStateSnapshot(
            turn_id=parent_turn.id,
            equipped=list(persona_snapshot.equipped) if persona_snapshot is not None else [],
            inventory=list(persona_snapshot.inventory) if persona_snapshot is not None else [],
            physical_stance="unspecified",
            physical_context="",
        )

    world = repo.get_world(
        campaign.world_id,
        valid_turn_ids=valid_turn_ids,
        campaign_id=campaign.id,
    )
    primary_character = repo.get_character(
        campaign.character_id, campaign_id=campaign.id, valid_turn_ids=valid_turn_ids
    )
    participant_ids = (
        list(parent_turn.character_states.keys())
        if parent_turn.character_states
        else [campaign.character_id]
    )
    participants: list[CharacterRecord] = []
    for cid in participant_ids:
        try:
            participants.append(
                repo.get_character(
                    cid, campaign_id=campaign.id, valid_turn_ids=valid_turn_ids
                )
            )
        except KeyError:
            continue
    if not participants:
        participants = [primary_character]
    participants_by_id = {c.id: c for c in participants}

    parent_active_loc_id = parent_turn.world_snapshot.active_location_id
    active_parties = list(parent_turn.world_snapshot.parties or [])
    if req.override_location_id and req.override_location_id != parent_active_loc_id:
        override_loc = repo.get_location(
            req.override_location_id, campaign_id=campaign.id
        )
        if override_loc.world_id == world.id:
            active_location = override_loc
            if active_location.created_at_turn_id:
                valid_turn_ids = set(valid_turn_ids) | {active_location.created_at_turn_id}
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
            )
            parent_turn.world_snapshot.active_location_id = active_location.id
            parent_turn.world_snapshot.parties = active_parties
            for cid, st in parent_turn.character_states.items():
                if cid in updated_char_locs:
                    st.current_location_id = updated_char_locs[cid]
                if cid in updated_override_plans:
                    st.movement_plan = updated_override_plans[cid]
            if parent_turn.character_state.character_id in updated_char_locs:
                parent_turn.character_state.current_location_id = updated_char_locs[
                    parent_turn.character_state.character_id
                ]
            if parent_turn.character_state.character_id in updated_override_plans:
                parent_turn.character_state.movement_plan = updated_override_plans[
                    parent_turn.character_state.character_id
                ]
        else:
            active_location = repo.get_location(
                parent_active_loc_id, campaign_id=campaign.id
            )
    else:
        active_location = repo.get_location(
            parent_active_loc_id, campaign_id=campaign.id
        )

    all_neighbors = repo.get_neighbor_locations(
        world.id,
        active_location.id,
        valid_turn_ids=valid_turn_ids,
        campaign_id=campaign.id,
    )
    prior_revealed_edge_ids = list(parent_turn.world_snapshot.revealed_edge_ids or [])
    revealed_edge_id_set, revealed_edge_pairs = repo._resolve_revealed_edge_state(
        world.id, prior_revealed_edge_ids
    )
    neighbors = [
        nb
        for nb in all_neighbors
        if not nb.is_secret
        or is_edge_revealed(
            nb.edge_id,
            active_location.id,
            nb.destination.id,
            revealed_edge_id_set,
            revealed_edge_pairs,
        )
    ]
    undiscovered_secret_neighbors = [
        nb
        for nb in all_neighbors
        if nb.is_secret
        and not is_edge_revealed(
            nb.edge_id,
            active_location.id,
            nb.destination.id,
            revealed_edge_id_set,
            revealed_edge_pairs,
        )
    ]
    episodic_chunks = repo.get_branch_episodic_chunks(campaign.id, valid_turn_ids)

    # Filter characters physically present in active_location (room-level spatial isolation)
    in_transit_ids = get_in_transit_character_ids(
        active_parties,
        parent_turn.character_states,
    )
    present_characters = [
        c
        for c in participants
        if c.id not in in_transit_ids
        and c.id in parent_turn.character_states
        and parent_turn.character_states[c.id].current_location_id == active_location.id
    ]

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
        visited_location_ids=parent_turn.world_snapshot.visited_location_ids or (),
        current_location_id=active_location.id,
    )
    eff_arrival_events = mask_movement_events_for_player(
        raw_arrival_events,
        edges=world.edges,
        revealed_edge_ids=revealed_edge_id_set,
        revealed_edge_pairs=revealed_edge_pairs,
        non_secret_reachable_ids=reachable_loc_ids,
    )
    present_char_id_set = {c.id for c in present_characters}
    present_npc_party_ids = {
        p.id
        for p in active_parties
        if p.location_id == active_location.id
        and not (p.movement_plan is not None and p.movement_plan.in_transit)
    }
    present_arrival_events = [
        ev
        for ev in eff_arrival_events
        if (ev.unit_kind == "solo" and ev.character_id in present_char_id_set)
        or (ev.unit_kind == "party" and ev.party_id in present_npc_party_ids)
    ]
    recent_arrivals_cue = format_recent_arrivals_cue(
        present_arrival_events,
        location_names={loc.id: loc.name for loc in world.locations},
        active_location_id=active_location.id,
    )
    recent_arrivals_cue = append_pending_join_arrival_cues(
        recent_arrivals_cue,
        leaf_turn=parent_turn,
        active_location=active_location,
        present_characters=present_characters,
    )

    # Collect secret-safe active-scene and world-pool entity candidates (prioritized once effective_user_message is resolved)
    active_scene_entities: list[str] = [c.name for c in present_characters]
    active_scene_entities.append(active_location.name)
    for loc_lore in active_location.lore_nodes:
        if loc_lore.category != "secret":
            active_scene_entities.extend(loc_lore.entity_tags)
    for visible_prop in resolve_effective_location_props(
        active_location,
        parent_turn.world_snapshot,
        include_hidden=False,
    ):
        active_scene_entities.append(visible_prop.name)
    for c in present_characters:
        c_st = parent_turn.character_states.get(c.id, parent_turn.character_state)
        if c_st.character_id == c.id:
            active_scene_entities.extend(format_item_names(c_st.equipped))
            active_scene_entities.extend(format_item_names(c_st.inventory))
        else:
            active_scene_entities.extend(format_item_names(c.equipped))
            active_scene_entities.extend(format_item_names(c.inventory))

    major_event_entities: list[str] = []
    other_world_lore_entities: list[str] = []
    for lore in world.lore_nodes:
        if lore.category == "secret":
            continue
        if lore.category == "history" and getattr(lore, "created_at_turn_id", None):
            major_event_entities.append(lore.title)
            major_event_entities.extend(lore.entity_tags)
        else:
            other_world_lore_entities.append(lore.title)
            other_world_lore_entities.extend(lore.entity_tags)
    active_scene_entities.extend(major_event_entities)

    world_pool_entities: list[str] = []
    for c in present_characters:
        for shard in c.memory_shards:
            world_pool_entities.extend(shard.keywords)
    for loc in world.locations:
        world_pool_entities.append(loc.name)
    world_pool_entities.extend(other_world_lore_entities)
    for loc in world.locations:
        if loc.id == active_location.id:
            continue
        for loc_lore in loc.lore_nodes:
            if loc_lore.category != "secret":
                world_pool_entities.extend(loc_lore.entity_tags)
    for cont in world.containers:
        world_pool_entities.append(cont.name)
        for cont_lore in cont.lore_nodes:
            if cont_lore.category != "secret":
                world_pool_entities.extend(cont_lore.entity_tags)
    for chunk in episodic_chunks:
        world_pool_entities.extend(chunk.keywords)

    # Resolve origin location prior to transition for LCA Zone 4 entry/exit cues
    origin_location_id: str | None = None
    if req.override_location_id and req.override_location_id != parent_active_loc_id:
        origin_location_id = parent_active_loc_id
    elif len(branch_turns) >= 2:
        origin_location_id = branch_turns[-2].world_snapshot.active_location_id

    eff_actor, eff_clerk, eff_wm_turns, eff_max_flags = get_effective_user_model_settings(owner_id)
    eff_models = resolve_effective_models(owner_id)
    base_actor = eff_actor
    base_clerk = eff_clerk
    eff_dispatch_mode = get_effective_agent_dispatch_mode(owner_id)
    eff_disclosure_mode = get_effective_persona_disclosure_mode(owner_id)
    effective_prompts = repo.resolve_effective_prompts(user_id=owner_id, campaign_id=campaign.id)

    effective_user_message, extracted_prose_guidance, narrator_guidance_lines = (
        extract_narrator_prose_guidance(req.user_message)
    )
    effective_prose_guidance = merge_prose_guidance(
        extracted_prose_guidance, req.prose_guidance
    )
    saw_narrator_line = len(narrator_guidance_lines) > 0
    is_search_action = bool(req.search_action)
    search_focus = (
        req.search_focus.strip()[:240]
        if (req.search_focus and req.search_focus.strip())
        else None
    )
    is_search_slash, parsed_search_focus = _parse_search_slash_command(effective_user_message)
    if not is_search_action and req.narrative_mode == "standard" and is_search_slash:
        is_search_action = True
        if not search_focus and parsed_search_focus:
            search_focus = parsed_search_focus

    applied_choices = dict(req.character_choices)

    # Defense-in-depth: Auto-detect narrator mode if client omitted narrative_mode or swiped a narrator turn
    if req.narrative_mode == "standard" and effective_user_message:
        lower_msg = effective_user_message.lower()
        if lower_msg.startswith("[describe the current scene"):
            req.narrative_mode = "describe"
        elif lower_msg.startswith("[advance the story") or (
            lower_msg.startswith("[") and ("wait for" in lower_msg or "minutes elapse" in lower_msg)
        ):
            req.narrative_mode = "advance"
            if not req.duration_minutes:
                for m in re.finditer(r"\d+", lower_msg):
                    if lower_msg[m.end() :].lstrip().startswith("minute"):
                        req.duration_minutes = int(m.group(0))
                        break
        elif lower_msg.startswith("[introduce a complication") or lower_msg.startswith("[introduce an unexpected complication"):
            req.narrative_mode = "complication"
            dir_match = re.search(r"^\[introduce a complication:(.*)\]$", effective_user_message, re.IGNORECASE)
            if dir_match and not req.narrator_directive:
                req.narrator_directive = dir_match.group(1).strip()
        elif lower_msg.startswith("[perception check") or lower_msg.startswith("[examine the scene"):
            # Backwards-compatibility for historical swipes/edits: normalize legacy perception cues into custom directive
            req.narrative_mode = "custom"
            dir_match = re.search(r"^\[perception check:(.*)\]$", effective_user_message, re.IGNORECASE)
            if dir_match:
                req.narrator_directive = dir_match.group(1).strip()
            else:
                req.narrator_directive = effective_user_message.replace("[", "").replace("]", "").strip()
        elif req.parent_turn_id and campaign.active_leaf_turn_id:
            try:
                active_leaf = repo.get_turn_node(campaign.active_leaf_turn_id)
                if (
                    active_leaf.parent_turn_id == req.parent_turn_id
                    and active_leaf.actor_id == "__narrator__"
                    and active_leaf.user_message.strip() == effective_user_message
                ):
                    req.narrative_mode = "custom"
                    req.narrator_directive = effective_user_message
            except KeyError:
                pass

    is_narrator = req.narrative_mode in ("describe", "advance", "complication", "custom")
    is_solo = (not is_narrator) and (len(present_characters) == 0)
    if is_search_action and is_narrator:
        raise HTTPException(
            status_code=422,
            detail="/search cannot be executed in narrator modes.",
        )
    if applied_choices and is_narrator:
        raise HTTPException(
            status_code=422,
            detail="Director choices cannot be applied in narrator modes.",
        )

    next_depth = parent_turn.depth_index + 1
    prior_search_depths = dict(parent_turn.world_snapshot.location_search_last_turn_depth or {})
    if is_search_action and not campaign.world_settings.unlock_lore:
        last_search_depth = prior_search_depths.get(active_location.id)
        if last_search_depth is not None and (next_depth - last_search_depth) < SEARCH_COOLDOWN_TURNS:
            remaining_cd = SEARCH_COOLDOWN_TURNS - (next_depth - last_search_depth)
            raise HTTPException(
                status_code=409,
                detail=f"Search is on cooldown in this room ({remaining_cd} turn{'s' if remaining_cd != 1 else ''} remaining).",
            )

    from app.engine.choices import DIRECTOR_CONTINUE_MESSAGE, filter_choices_to_present

    present_char_ids = {c.id for c in present_characters}
    applied_choices, dropped_ids = filter_choices_to_present(applied_choices, present_char_ids)
    if dropped_ids:
        yield {
            "event": "choices_adjusted",
            "data": {"dropped_character_ids": dropped_ids},
        }

    message_is_synthetic = False
    effective_party_action: PartyActionSpec | None = req.party_action
    if effective_party_action is not None:
        if is_narrator:
            raise HTTPException(
                status_code=422,
                detail="Party actions cannot be executed in narrator modes.",
            )
        try:
            effective_party_action = validate_party_action(
                effective_party_action,
                all_characters=participants,
                present_character_ids=present_char_ids,
                active_parties=active_parties,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail="Invalid party action for current room and party state.",
            ) from exc
        if not effective_user_message or is_party_slash_command(effective_user_message):
            effective_user_message = synthesize_party_action_message(
                effective_party_action, {c.id: c.name for c in participants}
            )
            message_is_synthetic = True
    elif is_party_slash_command(effective_user_message):
        if is_narrator:
            raise HTTPException(
                status_code=422,
                detail="Party slash commands cannot be executed in narrator modes.",
            )
        loc_names = {loc.id: loc.name for loc in world.locations}
        char_locs_map = {
            cid: st.current_location_id for cid, st in parent_turn.character_states.items()
        }
        parsed_pa, parse_err = parse_party_slash_command(
            effective_user_message,
            all_characters=participants,
            present_character_ids=present_char_ids,
            active_parties=active_parties,
            location_name_by_id=loc_names,
            char_locations=char_locs_map,
        )
        if parse_err is not None or parsed_pa is None:
            raise HTTPException(
                status_code=422,
                detail="Invalid /party command for current room and party state.",
            )
        try:
            effective_party_action = validate_party_action(
                parsed_pa,
                all_characters=participants,
                present_character_ids=present_char_ids,
                active_parties=active_parties,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail="Invalid /party command for current room and party state.",
            ) from exc
        effective_user_message = synthesize_party_action_message(
            effective_party_action, {c.id: c.name for c in participants}
        )
        message_is_synthetic = True
        is_solo = False

    if is_search_action and (
        not effective_user_message or _parse_search_slash_command(effective_user_message)[0]
    ):
        effective_user_message = (
            f"I carefully search around {search_focus}."
            if search_focus
            else f"I carefully search {active_location.name}."
        )
        message_is_synthetic = True

    if not effective_user_message:
        if applied_choices:
            effective_user_message = DIRECTOR_CONTINUE_MESSAGE
            message_is_synthetic = True
        elif req.narrative_mode == "describe":
            effective_user_message = "[Describe the current scene]"
        elif req.narrative_mode == "advance":
            if req.duration_minutes:
                effective_user_message = f"[Advance the story: wait for {req.duration_minutes} minutes]"
            elif req.narrator_directive:
                effective_user_message = f"[Advance the story: {req.narrator_directive}]"
            else:
                effective_user_message = "[Advance the story without player action]"
        elif req.narrative_mode == "complication":
            effective_user_message = (
                f"[Introduce a complication: {req.narrator_directive}]"
                if req.narrator_directive
                else "[Introduce an unexpected complication or external event]"
            )
        elif req.narrative_mode == "custom":
            effective_user_message = req.narrator_directive or "[Director request]"
        elif effective_prose_guidance or saw_narrator_line:
            raise HTTPException(
                status_code=422,
                detail="Add an action or dialogue alongside @narrator:, or use /narrate for a Narrator-only turn.",
            )
        else:
            raise HTTPException(status_code=400, detail="User message cannot be empty")

    # Decompose user message into public text vs character-directed whispers
    present_char_ids = {c.id for c in present_characters}
    primary_is_present = primary_character.id in present_char_ids
    campaign_voice = campaign.world_settings.narrative_voice
    effective_narrative_voice = (
        "storyteller"
        if (campaign_voice == "first_person" and not is_narrator and not is_solo and not primary_is_present)
        else campaign_voice
    )
    effective_zone1_template = (
        effective_prompts.get("narrator_zone1_system")
        if (is_narrator or is_solo)
        else (
            effective_prompts.get("actor_zone1_storyteller_system")
            if effective_narrative_voice == "storyteller"
            else effective_prompts.get("actor_zone1_system")
        )
    )
    parent_primary_state = parent_turn.character_states.get(
        primary_character.id, parent_turn.character_state
    )
    primary_true_loc_id = (
        parent_primary_state.current_location_id
        if parent_primary_state.character_id == primary_character.id
        else active_location.id
    )
    decomposed_msg = decompose_user_message(
        effective_user_message,
        campaign_characters=participants,
        present_character_ids=present_char_ids,
    )

    # Pre-Phase-1 Situational Model Routing Resolution
    routing_config = eff_models.model_routing
    location_changed = active_location.id != parent_active_loc_id
    recent_turns_excerpt = build_recent_turns_excerpt(branch_turns)
    active_scene_flags = list(parent_turn.world_snapshot.scene_flags or [])
    route_exec: ResolvedRouteExecution | None = None
    phase1_routing_rules = []

    if not routing_config.enabled:
        kill_warning: str | None = None
        if req.route_override_rule_id and req.route_override_rule_id != "primary":
            kill_warning = "Situational Model Routing is disabled; using Primary model."
        elif campaign.world_settings.routing_mode == "pinned":
            kill_warning = (
                "Situational Model Routing is disabled; pinned campaign rule was ignored."
            )
        route_exec = build_primary_execution(
            base_actor,
            base_clerk,
            source="turn_override" if req.route_override_rule_id else "primary",
            warning=kill_warning,
        )
    elif req.route_override_rule_id:
        if req.route_override_rule_id == "primary":
            route_exec = build_primary_execution(
                base_actor,
                base_clerk,
                source="turn_override",
                reason="Manual per-turn override to Primary model.",
            )
        else:
            ov_rule = find_rule_by_id(routing_config.rules, req.route_override_rule_id)
            if ov_rule is not None and ov_rule.enabled:
                route_exec = build_rule_execution(
                    ov_rule,
                    default_actor=base_actor,
                    default_clerk=base_clerk,
                    source="turn_override",
                    confidence=1.0,
                    reason=f"Manual per-turn override to '{ov_rule.name}'.",
                    sticky_cooldown_remaining=0,
                )
            else:
                route_exec = build_primary_execution(
                    base_actor,
                    base_clerk,
                    source="turn_override",
                    warning="Requested override rule was not found or disabled; using Primary model.",
                )
    elif campaign.world_settings.routing_mode == "off":
        route_exec = build_primary_execution(base_actor, base_clerk, source="primary")
    elif campaign.world_settings.routing_mode == "pinned":
        pinned_rule = find_rule_by_id(
            routing_config.rules, campaign.world_settings.pinned_routing_rule_id
        )
        if pinned_rule is not None and pinned_rule.enabled:
            route_exec = build_rule_execution(
                pinned_rule,
                default_actor=base_actor,
                default_clerk=base_clerk,
                source="campaign_pinned",
                confidence=1.0,
                reason=f"Pinned campaign route '{pinned_rule.name}'.",
                sticky_cooldown_remaining=0,
            )
        else:
            route_exec = build_primary_execution(
                base_actor,
                base_clerk,
                source="primary",
                warning="Pinned campaign routing rule was not found or disabled; using Primary model.",
            )
    elif not any(r.enabled for r in routing_config.rules):
        route_exec = build_primary_execution(base_actor, base_clerk, source="primary")
    else:
        fast_match = match_fast_trigger(
            routing_config.rules,
            user_message=effective_user_message,
            narrative_mode=req.narrative_mode,
        )
        sticky_guard = resolve_sticky_carryover(
            routing_config.rules,
            parent_turn.routing,
            location_changed=location_changed,
            release_sticky_route=req.release_sticky_route,
        )
        if fast_match is not None and not (
            sticky_guard is not None
            and sticky_guard[0].strict_no_primary_fallback
            and not fast_match[0].strict_no_primary_fallback
        ):
            matched_rule, fast_reason = fast_match
            route_exec = build_rule_execution(
                matched_rule,
                default_actor=base_actor,
                default_clerk=base_clerk,
                source="fast_trigger",
                confidence=1.0,
                reason=fast_reason,
                sticky_cooldown_remaining=matched_rule.cooldown_turns,
            )
        else:
            scorable_rules = get_llm_scorable_rules(routing_config.rules)
            if not scorable_rules:
                route_exec = finalize_classification_or_sticky(
                    routing_config=routing_config,
                    scores=[],
                    classification_source="primary",
                    default_actor=base_actor,
                    default_clerk=base_clerk,
                    parent_routing=parent_turn.routing,
                    location_changed=location_changed,
                    release_sticky_route=req.release_sticky_route,
                )
            elif routing_config.classifier_profile is not None or is_narrator:
                classifier_prof = routing_config.classifier_profile or base_clerk
                try:
                    scores, _lat_ms, clf_warning = await classify_routing_standalone(
                        user_message=effective_user_message,
                        rules=scorable_rules,
                        classifier_profile=classifier_prof,
                        recent_turns_excerpt=recent_turns_excerpt,
                        scene_flags=active_scene_flags,
                        location_name=active_location.name,
                        narrative_mode=req.narrative_mode,
                        prompt_template=effective_prompts.get("routing_classifier_system"),
                    )
                    route_exec = finalize_classification_or_sticky(
                        routing_config=routing_config,
                        scores=scores,
                        classification_source="classifier_standalone",
                        default_actor=base_actor,
                        default_clerk=base_clerk,
                        parent_routing=parent_turn.routing,
                        location_changed=location_changed,
                        release_sticky_route=req.release_sticky_route,
                        classifier_warning=clf_warning,
                    )
                except ContentFilterBlockedError:
                    fb_exec = resolve_fallback_rule(
                        routing_config,
                        default_actor=base_actor,
                        default_clerk=base_clerk,
                        fallback_reason="classifier_content_filter",
                    )
                    if fb_exec is None:
                        raise
                    route_exec = fb_exec
            else:
                phase1_routing_rules = scorable_rules

    phase1_clerk_profile = route_exec.clerk_profile if route_exec is not None else base_clerk

    # PHASE 1: Auxiliary Pre-Turn Analysis, Multi-Character Speaker Orchestration & RNG Mechanics
    known_entities = select_prioritized_known_entities(
        user_message=effective_user_message,
        recent_turn_texts=[f"{t.user_message}\n{t.raw_prose}" for t in branch_turns[-3:]],
        active_scene_entities=active_scene_entities,
        world_pool_entities=world_pool_entities,
    )
    candidate_known_locations = select_candidate_known_locations(
        world,
        active_location.id,
        neighbors,
        visited_location_ids=parent_turn.world_snapshot.visited_location_ids or [],
        revealed_edge_ids=revealed_edge_id_set,
        gm_unlocked=bool(campaign.world_settings.unlock_lore),
        user_message=effective_user_message,
    )
    async def _run_phase1_with_fallback(p1_kwargs: dict[str, Any]) -> PreTurnAnalysis:
        nonlocal route_exec
        try:
            return await _resolve_facade_attr(
                "run_phase1_pre_analysis", run_phase1_pre_analysis
            )(**p1_kwargs)
        except ContentFilterBlockedError:
            fb_exec = resolve_fallback_rule(
                routing_config,
                default_actor=base_actor,
                default_clerk=base_clerk,
                fallback_reason="phase1_content_filter",
                force_clerk_swap=True,
            )
            if fb_exec is None or profiles_match(
                fb_exec.clerk_profile, phase1_clerk_profile
            ):
                raise
            route_exec = fb_exec
            p1_kwargs["profile"] = fb_exec.clerk_profile
            p1_kwargs["routing_rules"] = []
            return await _resolve_facade_attr(
                "run_phase1_pre_analysis", run_phase1_pre_analysis
            )(**p1_kwargs)

    if is_narrator:
        if req.narrative_mode == "complication":
            subtext = "Introduce an unexpected external complication or inciting incident"
            queries = [active_location.name, "hazard", "threat", "complication"] + (
                [req.narrator_directive] if req.narrator_directive else []
            )
        elif req.narrative_mode == "advance":
            subtext = (
                f"Depict the passage of time ({req.duration_minutes} minutes)"
                if req.duration_minutes
                else "Depict the passage of time and shifting ambient conditions"
            )
            queries = [active_location.name, "time", "routine"]
        else:
            subtext = (
                f"Narrator direction: {req.narrator_directive}"
                if req.narrator_directive
                else "Environmental narration without player character action"
            )
            queries = [active_location.name] + ([req.narrator_directive] if req.narrator_directive else [])

        # In narrator mode, dice are never rolled under any circumstance
        pre_turn = PreTurnAnalysis(
            user_sentiment="objective, observational",
            subtext_interpretation=subtext,
            mentioned_entities=[active_location.name],
            memory_search_queries=queries,
            spatial_intent="stay",
            active_speaker_id="__narrator__",
            speaker_order=["__narrator__"],
            dice_mode="disabled",
            manual_dice_value=None,
            mechanics_check=MechanicsTrigger(requires_roll=False),
            character_rolls={},
            resolved_roll=None,
        )
        character = primary_character
        actor_id = "__narrator__"
        prev_char_state = resolve_character_previous_state(
            branch_turns,
            primary_character,
            active_location.id if primary_is_present else primary_true_loc_id,
        )
    elif is_solo:
        p1_kwargs = dict(
            user_message=effective_user_message,
            character=primary_character,
            active_location=active_location,
            neighbors=neighbors,
            known_entities=known_entities,
            dice_mode=req.dice_mode,
            manual_dice_override=req.manual_dice_override,
            present_characters=[],
            previous_speaker_id=parent_turn.actor_id,
            character_states={},
            profile=phase1_clerk_profile,
            prompt_template=effective_prompts.get("clerk_pre_turn_system"),
            character_choices=applied_choices,
            message_is_synthetic=message_is_synthetic,
            persona_snapshot=persona_snapshot,
            current_player_items=(current_player_state.equipped + current_player_state.inventory) if current_player_state else None,
            disclosure_detection_mode=eff_disclosure_mode,
            decomposed_message=decomposed_msg,
            party_action=effective_party_action,
            is_search_action=is_search_action,
            search_focus=search_focus,
            other_known_locations=candidate_known_locations,
            recent_turns_excerpt=recent_turns_excerpt,
            scene_flags=active_scene_flags,
            routing_rules=phase1_routing_rules,
        )
        pre_turn = await _run_phase1_with_fallback(p1_kwargs)
        character = primary_character
        actor_id = "__solo__"
        prev_char_state = resolve_character_previous_state(
            branch_turns,
            primary_character,
            primary_true_loc_id,
        )
    else:
        char_states_for_p1 = {
            c.id: resolve_character_previous_state(branch_turns, c, active_location.id)
            for c in present_characters
        }
        p1_kwargs = dict(
            user_message=effective_user_message,
            character=present_characters[0],
            active_location=active_location,
            neighbors=neighbors,
            known_entities=known_entities,
            dice_mode=req.dice_mode,
            manual_dice_override=req.manual_dice_override,
            present_characters=present_characters,
            previous_speaker_id=parent_turn.actor_id,
            character_states=char_states_for_p1,
            profile=phase1_clerk_profile,
            prompt_template=effective_prompts.get("clerk_pre_turn_system"),
            character_choices=applied_choices,
            message_is_synthetic=message_is_synthetic,
            persona_snapshot=persona_snapshot,
            current_player_items=(current_player_state.equipped + current_player_state.inventory) if current_player_state else None,
            disclosure_detection_mode=eff_disclosure_mode,
            decomposed_message=decomposed_msg,
            party_action=effective_party_action,
            is_search_action=is_search_action,
            search_focus=search_focus,
            other_known_locations=candidate_known_locations,
            recent_turns_excerpt=recent_turns_excerpt,
            scene_flags=active_scene_flags,
            routing_rules=phase1_routing_rules,
        )
        pre_turn = await _run_phase1_with_fallback(p1_kwargs)
        # Resolve active speaker selected by Phase 1 from characters present in the room
        character = (
            participants_by_id.get(pre_turn.active_speaker_id or "")
            if pre_turn.active_speaker_id in present_char_ids
            else None
        ) or present_characters[0]
        actor_id = character.id
        prev_char_state = resolve_character_previous_state(
            branch_turns,
            character,
            active_location.id,
        )

    if effective_prose_guidance:
        pre_turn.prose_guidance = effective_prose_guidance

    if route_exec is None:
        route_exec = finalize_classification_or_sticky(
            routing_config=routing_config,
            scores=pre_turn.routing_scores,
            classification_source="classifier_phase1",
            default_actor=base_actor,
            default_clerk=base_clerk,
            parent_routing=parent_turn.routing,
            location_changed=location_changed,
            release_sticky_route=req.release_sticky_route,
        )

    eff_actor = route_exec.actor_profile
    eff_clerk = route_exec.clerk_profile
    routing_prompt_addendum = route_exec.prompt_addendum
    if (
        routing_config.enabled
        or route_exec.decision.source != "primary"
        or route_exec.decision.warning is not None
    ):
        yield {"event": "routing_decision", "data": route_exec.decision.model_dump()}

    # Evaluate same-turn discovery of secret passages right after Phase 1
    newly_discovered_edges = select_newly_discovered_secret_edges(
        undiscovered_secret_neighbors,
        user_message=effective_user_message,
        pre_turn=pre_turn,
        dice_mode="auto" if is_narrator else req.dice_mode,
        narrator_directive=req.narrator_directive if is_narrator else None,
    )
    newly_discovered_edge_ids = {nb.edge_id for nb in newly_discovered_edges}
    if newly_discovered_edges:
        neighbors = [*neighbors, *newly_discovered_edges]
        discovered_dest_ids = {nb.destination.id for nb in newly_discovered_edges}
        newly_discovered_pair_ids: list[str] = list(newly_discovered_edge_ids)
        for edge in world.edges:
            if edge.id in newly_discovered_edge_ids:
                newly_discovered_pair_ids.append(edge.id)
            elif (
                edge.from_location_id in discovered_dest_ids
                and edge.to_location_id == active_location.id
                and edge.is_secret
            ):
                newly_discovered_pair_ids.append(edge.id)
        initial_revealed_edge_ids = list(
            dict.fromkeys([*prior_revealed_edge_ids, *newly_discovered_pair_ids])
        )
    else:
        initial_revealed_edge_ids = prior_revealed_edge_ids

    # Resolve tracked location props, discovery reveals, and pre-Phase-4 Crit auto-spawn
    effective_unclaimed_props = resolve_effective_location_props(
        active_location,
        parent_turn.world_snapshot,
        include_hidden=True,
    )
    unrevealed_hidden_props = [p for p in effective_unclaimed_props if p.is_hidden]
    newly_revealed_props = select_newly_discovered_hidden_props(
        unrevealed_hidden_props,
        user_message=effective_user_message,
        pre_turn=pre_turn,
    )
    newly_revealed_prop_ids = {p.id for p in newly_revealed_props}
    initial_revealed_prop_ids = list(
        dict.fromkeys([*(parent_turn.world_snapshot.revealed_prop_ids or []), *newly_revealed_prop_ids])
    )
    initial_spawned_props = list(parent_turn.world_snapshot.spawned_props or [])
    initial_auto_spawned_locs = list(parent_turn.world_snapshot.auto_spawned_prop_location_ids or [])
    newly_spawned_prop_ids: set[str] = set()
    spawned_crit_prop: SpawnedLocationProp | None = None
    if is_crit_auto_spawn_eligible(
        world_settings=campaign.world_settings,
        pre_turn=pre_turn,
        effective_unclaimed_props=effective_unclaimed_props,
        world_snapshot=parent_turn.world_snapshot,
        active_location_id=active_location.id,
    ):
        spawned_crit_prop = await generate_crit_auto_spawn_prop(
            active_location=active_location,
            world=world,
            recent_turns=branch_turns,
            search_focus=search_focus,
            profile=eff_clerk,
        )
        initial_spawned_props.append(spawned_crit_prop)
        initial_auto_spawned_locs = list(dict.fromkeys([*initial_auto_spawned_locs, active_location.id]))
        newly_spawned_prop_ids.add(spawned_crit_prop.id)

    visible_location_props: list[LocationProp] = [
        p.model_copy(update={"is_hidden": False})
        for p in effective_unclaimed_props
        if not p.is_hidden or p.id in newly_revealed_prop_ids
    ]
    if spawned_crit_prop is not None:
        visible_location_props.append(
            LocationProp(
                id=spawned_crit_prop.id,
                name=spawned_crit_prop.name,
                note=spawned_crit_prop.note,
                flags=list(spawned_crit_prop.flags),
                lore_id=spawned_crit_prop.lore_id,
                is_hidden=False,
                auto_spawned=True,
            )
        )

    initial_search_depths = dict(prior_search_depths)
    if is_search_action:
        initial_search_depths[active_location.id] = next_depth

    # PHASE 2: Scoped RAG & Context Resolution
    provider_store = getattr(repo, "providers", None) or (
        ProviderStore(repo.db_path) if getattr(repo, "db_path", None) else None
    )
    actor_ctx_ceiling, actor_reserved_out = resolve_actor_context_ceiling(
        eff_actor, provider_store=provider_store
    )
    eff_recall_prose_budget = resolve_effective_recall_prose_budget(
        eff_models.recall_budget_prose_tokens,
        has_user_override=eff_models.has_recall_prose_override,
        actor_context_ceiling=actor_ctx_ceiling,
    )
    context_bundle = await resolve_phase2_turn_context(
        repo=repo,
        campaign_id=campaign.id,
        world=world,
        branch_turns=branch_turns,
        pre_turn=pre_turn,
        user_message=effective_user_message,
        active_location=active_location,
        neighbors=neighbors,
        present_characters=present_characters,
        character_name_map={c.id: c.name for c in participants},
        episodic_chunks=episodic_chunks,
        is_narrator=is_narrator,
        narrative_mode=req.narrative_mode if is_narrator else None,
        narrator_directive=req.narrator_directive if is_narrator else None,
        working_memory_turns=eff_wm_turns,
        actor_system_prompt_template=effective_zone1_template,
        rag_top_k=settings.memory_config.rag_top_k,
        persona_snapshot=persona_snapshot,
        current_player_state=current_player_state,
        decomposed_message=decomposed_msg,
        recall_budget_cognition_tokens=eff_models.recall_budget_cognition_tokens,
        recall_budget_prose_tokens=eff_recall_prose_budget,
        narrative_voice=effective_narrative_voice,
        recent_arrivals_cue=recent_arrivals_cue,
        non_secret_reachable_location_ids=reachable_loc_ids,
    )

    recall_owner_id = (
        primary_character.id
        if (effective_narrative_voice == "first_person" and primary_is_present)
        else character.id
    )
    owner_char_items = (
        context_bundle.per_character_recalled_items.get(recall_owner_id, [])
        if recall_owner_id in present_char_ids
        else []
    )
    recalled_items = merge_zone4_recalled_items(
        context_bundle.shared_scene_items,
        owner_char_items,
    )

    yield {
        "event": "phase1_complete",
        "data": {
            "pre_turn": pre_turn.model_dump(),
            "recalled_items": [m.model_dump() for m in recalled_items],
        },
    }

    # PHASE 3: Per-Character Multi-Cognition Swarm
    established_cognitions: dict[str, CognitionBlock] = {}
    for p3_attempt in range(2):
        p3_queue: asyncio.Queue[_PhaseQueueItem] = asyncio.Queue()

        async def _phase3_progress_cb(
            ev: Phase3ProgressEvent, q: asyncio.Queue[_PhaseQueueItem] = p3_queue
        ) -> None:
            await q.put(_StreamPacketItem(event=ev.event, data=ev.model_dump()))

        async def _run_phase3_worker(
            q: asyncio.Queue[_PhaseQueueItem] = p3_queue,
            clerk_prof=eff_clerk,
        ) -> None:
            try:
                cogs = await _resolve_facade_attr(
                    "run_phase3_multi_cognition", run_phase3_multi_cognition
                )(
                    context=context_bundle,
                    profile=clerk_prof,
                    dispatch_mode=eff_dispatch_mode,
                    cognition_system_template=effective_prompts.get(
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
            if p3_attempt == 0 and not route_exec.decision.fallback_triggered:
                fb_exec = resolve_fallback_rule(
                    routing_config,
                    default_actor=base_actor,
                    default_clerk=base_clerk,
                    fallback_reason="phase3_content_filter",
                    force_clerk_swap=True,
                )
                if fb_exec is not None and not profiles_match(
                    fb_exec.clerk_profile, eff_clerk
                ):
                    route_exec = fb_exec
                    eff_actor = fb_exec.actor_profile
                    eff_clerk = fb_exec.clerk_profile
                    routing_prompt_addendum = fb_exec.prompt_addendum
                    actor_ctx_ceiling, actor_reserved_out = resolve_actor_context_ceiling(
                        eff_actor, provider_store=provider_store
                    )
                    yield {
                        "event": "routing_decision",
                        "data": route_exec.decision.model_dump(),
                    }
                    continue
            raise
        finally:
            if not p3_task.done():
                p3_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await p3_task

    # PHASE 4: Narrative Prose Generation & Streaming
    def _assemble_p4_messages(
        ctx_ceiling: int | None, reserved_out: int, addendum: str
    ) -> list[dict[str, str]]:
        return assemble_four_zone_messages(
            world=world,
            character=character,
            branch_turns=branch_turns,
            episodic_chunks=episodic_chunks,
            active_location=active_location,
            neighbors=neighbors,
            origin_location_id=origin_location_id,
            recalled_items=recalled_items,
            pre_turn=pre_turn,
            user_message=effective_user_message,
            present_characters=present_characters,
            character_name_map={c.id: c.name for c in participants},
            working_memory_turns=eff_wm_turns,
            actor_system_prompt_template=effective_zone1_template,
            is_narrator=is_narrator,
            is_solo=is_solo,
            narrative_mode=req.narrative_mode if is_narrator else None,
            narrator_directive=req.narrator_directive if is_narrator else None,
            established_cognitions=established_cognitions,
            persona_snapshot=persona_snapshot,
            current_player_state=current_player_state,
            decomposed_message=decomposed_msg,
            max_context_tokens=ctx_ceiling,
            reserved_output_tokens=reserved_out,
            min_working_memory_turns=eff_models.min_working_memory_turns,
            lod_summary_chunks=eff_models.lod_summary_chunks,
            lod_importance_bonus=eff_models.lod_importance_bonus,
            zone2_budget_share_pct=eff_models.zone2_budget_share_pct,
            recall_budget_prose_tokens=eff_recall_prose_budget,
            active_parties=active_parties,
            newly_discovered_edge_ids=newly_discovered_edge_ids,
            visible_location_props=visible_location_props,
            newly_revealed_prop_ids=newly_revealed_prop_ids,
            newly_spawned_prop_ids=newly_spawned_prop_ids,
            narrative_voice=effective_narrative_voice,
            pov_character=(
                primary_character
                if (effective_narrative_voice == "first_person" and primary_is_present)
                else None
            ),
            routing_prompt_addendum=addendum,
            recent_arrivals_cue=context_bundle.recent_arrivals_cue,
            non_secret_reachable_location_ids=reachable_loc_ids,
            prose_guidance=effective_prose_guidance,
        )

    messages = _assemble_p4_messages(actor_ctx_ceiling, actor_reserved_out, routing_prompt_addendum)

    is_sentinel_scene = is_narrator or is_solo
    primary_cognition = (
        established_cognitions.get(character.id)
        if not is_sentinel_scene and character.id in established_cognitions
        else CognitionBlock(
            recall=f"Observing {active_location.name}",
            feeling="Objective / Detached" if is_sentinel_scene else prev_char_state.mood_label,
            valence=0.0 if is_sentinel_scene else prev_char_state.valence,
            arousal=0.0 if is_sentinel_scene else prev_char_state.arousal,
            want="Depict environment and world state neutrally" if is_sentinel_scene else prev_char_state.active_want,
            plan=req.narrator_directive or "Describe scene" if is_sentinel_scene else prev_char_state.active_plan,
            skipped=is_sentinel_scene,
        )
    )
    final_cognition = primary_cognition
    final_prose = ""

    emitted_any_prose = False
    cognition_emitted_to_sse = False
    for p4_attempt in range(2):
        try:
            async for item in _resolve_facade_attr("stream_phase4_prose", stream_phase4_prose)(
                messages=messages,
                user_message=effective_user_message,
                character=character,
                previous_state=prev_char_state,
                active_location=active_location,
                neighbors=neighbors,
                recalled_items=recalled_items,
                pre_turn=pre_turn,
                present_characters=present_characters,
                all_character_states=context_bundle.all_character_states,
                established_cognitions=established_cognitions,
                profile=eff_actor,
                is_narrator=is_narrator,
                is_solo=is_solo,
                narrative_mode=req.narrative_mode if is_narrator else None,
                narrator_directive=req.narrator_directive if is_narrator else None,
                persona_snapshot=persona_snapshot,
                current_player_state=current_player_state,
                decomposed_message=decomposed_msg,
            ):
                if item["event"] == "actor_finished":
                    final_cognition = CognitionBlock.model_validate(item["data"]["cognition"])
                    final_prose = item["data"]["raw_prose"]
                elif item["event"] == "cognition_complete":
                    if not cognition_emitted_to_sse:
                        cognition_emitted_to_sse = True
                        yield item
                else:
                    if item["event"] == "prose_delta" and str(item.get("data", {}).get("delta") or ""):
                        emitted_any_prose = True
                    yield item
            break
        except ContentFilterBlockedError:
            if (
                p4_attempt == 0
                and not emitted_any_prose
                and not route_exec.decision.fallback_triggered
            ):
                fb_exec = resolve_fallback_rule(
                    routing_config,
                    default_actor=base_actor,
                    default_clerk=base_clerk,
                    fallback_reason="actor_content_filter",
                )
                if fb_exec is not None and not profiles_match(
                    fb_exec.actor_profile, eff_actor
                ):
                    route_exec = fb_exec
                    eff_actor = fb_exec.actor_profile
                    eff_clerk = fb_exec.clerk_profile
                    fb_ctx_ceiling, fb_reserved_out = resolve_actor_context_ceiling(
                        eff_actor, provider_store=provider_store
                    )
                    messages = _assemble_p4_messages(
                        fb_ctx_ceiling, fb_reserved_out, fb_exec.prompt_addendum
                    )
                    yield {"event": "routing_decision", "data": route_exec.decision.model_dump()}
                    continue
            raise

    # Persist initial Turn Node prior to Phase 5 Post-Turn Clerk
    new_turn_id = f"turn_{uuid.uuid4().hex[:10]}"
    new_depth = parent_turn.depth_index + 1
    parent_elapsed = parent_turn.world_snapshot.campaign_elapsed_minutes
    initial_world_snapshot = WorldStateSnapshot(
        turn_id=new_turn_id,
        world_timestamp=parent_turn.world_snapshot.world_timestamp,
        campaign_elapsed_minutes=parent_elapsed,
        active_location_id=active_location.id,
        scene_flags=parent_turn.world_snapshot.scene_flags,
        revealed_edge_ids=initial_revealed_edge_ids,
        revealed_prop_ids=initial_revealed_prop_ids,
        claimed_prop_ids=list(parent_turn.world_snapshot.claimed_prop_ids or []),
        spawned_props=initial_spawned_props,
        location_search_last_turn_depth=initial_search_depths,
        auto_spawned_prop_location_ids=initial_auto_spawned_locs,
        parties=active_parties,
    )
    base_primary_state = context_bundle.all_character_states.get(character.id) or prev_char_state
    base_primary_care = ensure_snapshot_care_state(
        base_primary_state,
        character.baseline_psyche,
        elapsed_minutes=parent_elapsed,
    )
    if not is_sentinel_scene and not final_cognition.skipped:
        primary_roll = pre_turn.character_rolls.get(character.id) or (
            pre_turn.resolved_roll
            if pre_turn.resolved_roll and pre_turn.resolved_roll.character_id in (None, character.id)
            else None
        )
        provisional_primary_care = compute_provisional_cognition_preview(
            base_primary_care,
            final_cognition.to_feeling_impulse(),
            roll_outcome=primary_roll.outcome_tier if primary_roll else None,
            composure_resilience=character.baseline_psyche.temperament.composure_resilience,
        )
    else:
        provisional_primary_care = base_primary_care

    initial_char_loc_id = (
        active_location.id if character.id in present_char_ids else primary_true_loc_id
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
        character_id=character.id,
        current_location_id=initial_char_loc_id,
        mood_label=(
            base_primary_state.mood_label
            if is_sentinel_scene
            else (final_cognition.feeling[:80] or provisional_primary_care.short_mood_label)
        ),
        valence=base_primary_state.valence if is_sentinel_scene else provisional_primary_care.valence,
        arousal=base_primary_state.arousal if is_sentinel_scene else provisional_primary_care.arousal,
        active_want=base_primary_state.active_want if is_sentinel_scene else (final_cognition.want or base_primary_state.active_want),
        active_plan=base_primary_state.active_plan if is_sentinel_scene else (final_cognition.plan or base_primary_state.active_plan),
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
    )

    # Seed all participant character states so UI doesn't drop co-present character state
    extra_character_states = []
    canonical_extra_states = []
    for p in participants:
        if p.id != character.id and p.id in context_bundle.all_character_states:
            raw_extra = context_bundle.all_character_states[p.id]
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
            cog = established_cognitions.get(p.id)
            if cog and not cog.skipped and not is_narrator:
                p_roll = pre_turn.character_rolls.get(p.id)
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

    telemetry_collector = active_turn_telemetry.get()
    provisional_telemetry = (
        telemetry_collector.build_snapshot(phase5_pending=True)
        if telemetry_collector is not None
        else None
    )

    saved_turn = repo.save_turn_node(
        turn_id=new_turn_id,
        campaign_id=campaign.id,
        parent_turn_id=parent_turn.id,
        depth_index=new_depth,
        user_message=effective_user_message,
        actor_id=actor_id,
        raw_prose=final_prose,
        cognition=final_cognition,
        cognitions=established_cognitions,
        cognition_character_names={c.id: c.name for c in participants},
        pre_turn=pre_turn,
        whispers=decomposed_msg.whispers,
        world_snapshot=initial_world_snapshot,
        character_state=initial_char_state,
        extra_character_states=extra_character_states,
        recalled_items=recalled_items,
        telemetry=provisional_telemetry,
        routing=route_exec.decision,
    )

    masked_saved_turn = repo.mask_turn_node_for_player(
        campaign,
        saved_turn,
        branch_turns=[*branch_turns, saved_turn],
    )
    yield {"event": "turn_saved", "data": masked_saved_turn.model_dump()}

    # PHASE 5: Post-Turn Global Clerk + Per-Character State Agents & Arbitration
    p5_queue: asyncio.Queue[_PhaseQueueItem] = asyncio.Queue()

    async def _phase5_progress_cb(ev: Phase5ProgressEvent) -> None:
        await p5_queue.put(_StreamPacketItem(event=ev.event, data=ev.model_dump()))

    async def _run_phase5_worker() -> None:
        try:
            p5_kwargs: dict[str, Any] = dict(
                repo=repo,
                campaign_id=campaign.id,
                world_id=world.id,
                character=character,
                completed_turn=saved_turn,
                active_location=active_location,
                neighbors=neighbors,
                present_characters=present_characters,
                all_participants=participants,
                profile=eff_clerk,
                dispatch_mode=eff_dispatch_mode,
                working_memory_turns=eff_wm_turns,
                max_scene_flags=eff_max_flags,
                post_turn_prompt_template=effective_prompts.get("clerk_post_turn_system"),
                character_post_turn_prompt_template=effective_prompts.get("character_post_turn_system"),
                arbitration_prompt_template=effective_prompts.get("clerk_arbitration_system"),
                summary_prompt_template=effective_prompts.get("clerk_episodic_summary_system"),
                persona_snapshot=persona_snapshot,
                current_player_state=current_player_state,
                newly_discovered_edge_ids=newly_discovered_edge_ids,
                on_progress=_phase5_progress_cb,
            )
            phase5_runner = _resolve_facade_attr(
                "run_phase5_post_turn_clerk", run_phase5_post_turn_clerk
            )
            try:
                updated_turn, _chunks = await phase5_runner(**p5_kwargs)
            except ContentFilterBlockedError:
                if route_exec.decision.fallback_triggered:
                    raise
                fb_exec = resolve_fallback_rule(
                    routing_config,
                    default_actor=base_actor,
                    default_clerk=base_clerk,
                    fallback_reason="phase5_content_filter",
                    force_clerk_swap=True,
                )
                if fb_exec is None or profiles_match(fb_exec.clerk_profile, eff_clerk):
                    raise
                p5_kwargs["profile"] = fb_exec.clerk_profile
                updated_turn, _chunks = await phase5_runner(**p5_kwargs)
            if telemetry_collector is not None:
                final_telemetry = telemetry_collector.build_snapshot(phase5_pending=False)
                repo.update_turn_telemetry(saved_turn.id, final_telemetry)
                updated_turn = updated_turn.model_copy(update={"telemetry": final_telemetry})
            state_delta = repo.get_campaign_turn_delta(campaign.id)
            complete_payload = {
                "turn": state_delta.turn.model_dump(),
                "state_delta": state_delta.model_dump(),
            }
            await p5_queue.put(_StreamPacketItem(event="phase5_complete", data=complete_payload))
        except BaseException as exc:
            if not isinstance(exc, asyncio.CancelledError):
                try:
                    failed_telemetry = (
                        telemetry_collector.build_snapshot(phase5_pending=True)
                        if telemetry_collector is not None
                        else None
                    )
                    repo.restore_turn_canonical_states(
                        turn_id=saved_turn.id,
                        character_states=[canonical_primary_state, *canonical_extra_states],
                        telemetry=failed_telemetry,
                    )
                except Exception:
                    logger.exception(
                        "Failed to restore canonical states after Phase 5 error on turn '%s'",
                        sanitize_log_value(saved_turn.id),
                    )
            await p5_queue.put(_StreamErrorItem(exception=exc))
        finally:
            await p5_queue.put(_StreamDoneSentinel())

    worker_task = asyncio.create_task(_run_phase5_worker())
    try:
        while True:
            item = await p5_queue.get()
            if isinstance(item, _StreamDoneSentinel):
                break
            if isinstance(item, _StreamErrorItem):
                raise item.exception
            yield {"event": item.event, "data": item.data}
    finally:
        # Shield worker so client disconnect cannot abort SQLite transaction mid-commit
        if not worker_task.done():
            await asyncio.shield(worker_task)


_RELAY_ERROR_MESSAGES = {
    "webgpu_unsupported": "WebGPU is not supported or enabled in this browser. Switch to Local Ollama or a cloud provider in Profile > Models.",
    "cors_or_network_error": "Could not connect to the provider from your browser. Verify network access, HTTPS/Mixed Content, and CORS configuration.",
    "browser_credential_missing": "No credential is saved in this browser for the selected provider. Open Profile > Providers to re-enter your API key or token.",
    "model_not_found": "The selected local model is not installed in Ollama. Pull the model or select an installed one in Profile > Models.",
    "inference_failed": "Local browser model execution failed. Check browser GPU memory or Ollama logs.",
}


@router.post("/api/campaigns/{campaign_id}/turns/stream")
async def stream_campaign_turn(
    campaign_id: str,
    req: TurnSubmitRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> StreamingResponse:
    """SSE endpoint streaming Phase 1, Phase 3 (<cognition> + prose), and Phase 4 updates."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        campaign = repo.get_campaign(campaign_id, owner_id=current_user.id)
        parent_id = req.parent_turn_id or campaign.active_leaf_turn_id
        if parent_id:
            parent_turn = repo.get_turn_node(parent_id)
            if parent_turn.campaign_id == campaign.id:
                _assert_parent_turn_finalized(parent_turn)
    except KeyError:
        pass

    async def _sse_generator() -> AsyncIterator[str]:
        try:
            async for packet in _execute_turn_stream_events(
                campaign_id, req, owner_id=current_user.id
            ):
                ev_name = packet["event"]
                payload = json.dumps(packet["data"])
                yield f"event: {ev_name}\ndata: {payload}\n\n"
        except StrictRoutingUnavailableError as exc:
            logger.warning(
                "Strict routing unavailable for campaign '%s' rule '%s' (%s)",
                sanitize_log_value(campaign_id),
                sanitize_log_value(exc.rule_id),
                sanitize_log_value(exc.reason_code),
            )
            err_payload = json.dumps(
                {"error": format_strict_routing_user_message(exc.rule_name, exc.reason_code)}
            )
            yield f"event: error\ndata: {err_payload}\n\n"
        except ContentFilterBlockedError:
            logger.warning(
                "Provider content filter blocked turn stream for campaign '%s'",
                sanitize_log_value(campaign_id),
            )
            err_payload = json.dumps(
                {
                    "error": (
                        "The selected model's safety filter blocked this turn. "
                        "Configure a fallback rule in Model Routing or retry with another model."
                    )
                }
            )
            yield f"event: error\ndata: {err_payload}\n\n"
        except RelayUnavailableError:
            logger.warning("Turn stream relay offline for campaign '%s'", sanitize_log_value(campaign_id))
            err_payload = json.dumps(
                {
                    "error": (
                        "Browser inference relay is not connected. Keep this browser tab open "
                        "and check your Local Ollama or WebGPU provider in Profile."
                    )
                }
            )
            yield f"event: error\ndata: {err_payload}\n\n"
        except RelayRemoteError as exc:
            logger.warning(
                "Turn stream browser driver error (%s) for campaign '%s'",
                sanitize_log_value(exc.code),
                sanitize_log_value(campaign_id),
            )
            msg = _RELAY_ERROR_MESSAGES.get(exc.code, _RELAY_ERROR_MESSAGES["inference_failed"])
            err_payload = json.dumps({"error": msg})
            yield f"event: error\ndata: {err_payload}\n\n"
        except HTTPException as exc:
            logger.warning(
                "Turn stream HTTP validation (%d) for campaign '%s'",
                exc.status_code,
                sanitize_log_value(campaign_id),
            )
            detail_msg = (
                exc.detail
                if exc.status_code == 409 and isinstance(exc.detail, str)
                else "Invalid turn or party command request."
            )
            err_payload = json.dumps({"error": detail_msg})
            yield f"event: error\ndata: {err_payload}\n\n"
        except KeyError as exc:
            logger.warning(
                "Turn stream target missing for campaign '%s': %s",
                sanitize_log_value(campaign_id),
                sanitize_log_value(exc),
            )
            err_payload = json.dumps({"error": "Campaign or required entity not found."})
            yield f"event: error\ndata: {err_payload}\n\n"
        except ValueError as exc:
            logger.warning(
                "Turn stream validation failed for campaign '%s': %s",
                sanitize_log_value(campaign_id),
                sanitize_log_value(exc),
            )
            err_payload = json.dumps({"error": "Invalid turn request."})
            yield f"event: error\ndata: {err_payload}\n\n"
        except asyncio.CancelledError:
            # Client cancelled/aborted mid-stream before turn_saved: exit cleanly.
            return
        except Exception:
            logger.exception("Turn stream failed for campaign '%s'", sanitize_log_value(campaign_id))
            err_payload = json.dumps({"error": "An internal error occurred while streaming the turn."})
            yield f"event: error\ndata: {err_payload}\n\n"

    return StreamingResponse(
        _sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/campaigns/{campaign_id}/turns", response_model=CampaignStateBundle)
async def submit_campaign_turn_sync(
    campaign_id: str,
    req: TurnSubmitRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Execute all 4 phases synchronously and return the updated CampaignStateBundle."""
    try:
        async for _packet in _execute_turn_stream_events(
            campaign_id, req, owner_id=current_user.id
        ):
            pass
        return _resolve_facade_attr("get_repo", get_repo)().get_campaign_state_bundle(
            campaign_id, owner_id=current_user.id
        )
    except StrictRoutingUnavailableError as exc:
        logger.warning(
            "Sync turn strict routing unavailable for campaign '%s' rule '%s' (%s)",
            sanitize_log_value(campaign_id),
            sanitize_log_value(exc.rule_id),
            sanitize_log_value(exc.reason_code),
        )
        raise HTTPException(
            status_code=503,
            detail=format_strict_routing_user_message(exc.rule_name, exc.reason_code),
        ) from exc
    except ContentFilterBlockedError as exc:
        raise HTTPException(
            status_code=422,
            detail="The selected model's safety filter blocked this turn.",
        ) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/api/campaigns/{campaign_id}/turns/{turn_id}/retry-phase5",
    response_model=CampaignStateBundle,
)
async def retry_turn_phase5(
    campaign_id: str,
    turn_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Retry Phase 5 post-turn Clerk reconciliation for a saved turn whose finalization failed."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    telemetry_tok = active_turn_telemetry.set(TurnTelemetryCollector())
    try:
        async with campaign_turn_gate.lock_for(campaign_id):
            try:
                campaign = repo.get_campaign(campaign_id, owner_id=current_user.id)
                saved_turn = repo.get_turn_node(turn_id)
            except KeyError as exc:
                raise HTTPException(status_code=404, detail="Campaign or turn not found.") from exc

            if saved_turn.campaign_id != campaign.id:
                raise HTTPException(status_code=404, detail="Turn not found in campaign.")

            if campaign.active_leaf_turn_id != saved_turn.id:
                raise HTTPException(
                    status_code=409,
                    detail="State Sync can only be retried on the active leaf turn.",
                )

            # Idempotent guard: already finalized turns return current bundle without re-running Clerk
            is_pending = bool(saved_turn.telemetry and saved_turn.telemetry.phase5_pending)
            if saved_turn.post_turn is not None and not is_pending:
                return repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)

            branch_turns = repo.get_branch_turn_chain(saved_turn.id, campaign_id=campaign.id)
            if not branch_turns:
                raise HTTPException(status_code=404, detail="Turn branch not found.")
            valid_turn_ids = {t.id for t in branch_turns}
            parent_turn = branch_turns[-2] if len(branch_turns) >= 2 else None

            world = repo.get_world(
                campaign.world_id,
                valid_turn_ids=valid_turn_ids,
                campaign_id=campaign.id,
            )
            primary_character = repo.get_character(
                campaign.character_id,
                campaign_id=campaign.id,
                valid_turn_ids=valid_turn_ids,
            )
            retry_state_ids = list(
                dict.fromkeys(
                    [
                        *(saved_turn.character_states.keys() if saved_turn.character_states else ()),
                        *(
                            parent_turn.character_states.keys()
                            if parent_turn is not None and parent_turn.character_states
                            else ()
                        ),
                    ]
                )
            )
            participant_ids = retry_state_ids or [campaign.character_id]
            participants: list[CharacterRecord] = []
            for cid in participant_ids:
                try:
                    participants.append(
                        repo.get_character(
                            cid,
                            campaign_id=campaign.id,
                            valid_turn_ids=valid_turn_ids,
                        )
                    )
                except KeyError:
                    continue
            if not participants:
                participants = [primary_character]
            participants_by_id = {c.id: c for c in participants}

            active_location = repo.get_location(
                saved_turn.world_snapshot.active_location_id,
                campaign_id=campaign.id,
            )
            all_neighbors = repo.get_neighbor_locations(
                world.id,
                active_location.id,
                valid_turn_ids=valid_turn_ids,
                campaign_id=campaign.id,
            )
            revealed_edge_id_set, revealed_edge_pairs = repo._resolve_revealed_edge_state(
                world.id,
                list(saved_turn.world_snapshot.revealed_edge_ids or []),
            )
            neighbors = [
                nb
                for nb in all_neighbors
                if not nb.is_secret
                or is_edge_revealed(
                    nb.edge_id,
                    active_location.id,
                    nb.destination.id,
                    revealed_edge_id_set,
                    revealed_edge_pairs,
                )
            ]
            newly_discovered_edge_ids: set[str] = set()
            if parent_turn is not None:
                prior_edges = set(parent_turn.world_snapshot.revealed_edge_ids or [])
                newly_discovered_edge_ids = set(
                    saved_turn.world_snapshot.revealed_edge_ids or []
                ) - prior_edges

            if saved_turn.actor_id == "__solo__":
                present_characters: list[CharacterRecord] = []
            else:
                retry_in_transit_ids = get_in_transit_character_ids(
                    saved_turn.world_snapshot.parties,
                    saved_turn.character_states,
                )
                present_characters = [
                    c
                    for c in participants
                    if c.id not in retry_in_transit_ids
                    and (
                        saved_turn.character_states.get(c.id)
                        or (parent_turn.character_states.get(c.id) if parent_turn else None)
                    )
                    is not None
                    and (
                        saved_turn.character_states.get(c.id)
                        or parent_turn.character_states.get(c.id)
                    ).current_location_id
                    == active_location.id
                ]

            if saved_turn.actor_id in ("__narrator__", "__solo__", "__arrival__"):
                character = primary_character
            else:
                character = participants_by_id.get(saved_turn.actor_id) or primary_character

            persona_snapshot: PersonaRecord | None = campaign.persona_snapshot
            state_source_turn_id = parent_turn.id if parent_turn is not None else saved_turn.id
            current_player_state: PersonaTurnStateSnapshot | None = repo.get_campaign_persona_turn_state(
                state_source_turn_id
            )
            if current_player_state is None:
                current_player_state = PersonaTurnStateSnapshot(
                    turn_id=state_source_turn_id,
                    equipped=list(persona_snapshot.equipped) if persona_snapshot is not None else [],
                    inventory=list(persona_snapshot.inventory) if persona_snapshot is not None else [],
                    physical_stance="unspecified",
                    physical_context="",
                )

            _eff_actor, eff_clerk, eff_wm_turns, eff_max_flags = (
                get_effective_user_model_settings(current_user.id)
            )
            eff_models = resolve_effective_models(current_user.id)
            if saved_turn.routing and saved_turn.routing.clerk_swapped:
                routed_rule = (
                    find_rule_by_id(
                        eff_models.model_routing.rules, saved_turn.routing.rule_id
                    )
                    if eff_models.model_routing.enabled
                    else None
                )
                if routed_rule is not None and routed_rule.enabled:
                    try:
                        _r_actor, routed_clerk, _swapped, avail_warn = resolve_rule_profiles(
                            routed_rule,
                            default_actor=eff_models.actor,
                            default_clerk=eff_clerk,
                        )
                        if avail_warn is None:
                            eff_clerk = routed_clerk
                    except StrictRoutingUnavailableError as exc:
                        logger.warning(
                            "Phase 5 retry strict routing unavailable for campaign '%s' rule '%s' (%s)",
                            sanitize_log_value(campaign.id),
                            sanitize_log_value(exc.rule_id),
                            sanitize_log_value(exc.reason_code),
                        )
                        raise HTTPException(
                            status_code=503,
                            detail=format_strict_routing_user_message(exc.rule_name, exc.reason_code),
                        ) from exc
                else:
                    logger.warning(
                        "Phase 5 retry for turn '%s': routing disabled or rule '%s' missing; falling back to Primary Clerk.",
                        sanitize_log_value(saved_turn.id),
                        sanitize_log_value(saved_turn.routing.rule_id or ""),
                    )
            eff_dispatch_mode = get_effective_agent_dispatch_mode(current_user.id)
            effective_prompts = repo.resolve_effective_prompts(
                user_id=current_user.id,
                campaign_id=campaign.id,
            )

            p5_retry_kwargs: dict[str, Any] = dict(
                repo=repo,
                campaign_id=campaign.id,
                world_id=world.id,
                character=character,
                completed_turn=saved_turn,
                active_location=active_location,
                neighbors=neighbors,
                present_characters=present_characters,
                all_participants=participants,
                profile=eff_clerk,
                dispatch_mode=eff_dispatch_mode,
                working_memory_turns=eff_wm_turns,
                max_scene_flags=eff_max_flags,
                post_turn_prompt_template=effective_prompts.get("clerk_post_turn_system"),
                character_post_turn_prompt_template=effective_prompts.get(
                    "character_post_turn_system"
                ),
                arbitration_prompt_template=effective_prompts.get("clerk_arbitration_system"),
                summary_prompt_template=effective_prompts.get(
                    "clerk_episodic_summary_system"
                ),
                persona_snapshot=persona_snapshot,
                current_player_state=current_player_state,
                newly_discovered_edge_ids=newly_discovered_edge_ids,
            )
            phase5_runner = _resolve_facade_attr(
                "run_phase5_post_turn_clerk", run_phase5_post_turn_clerk
            )
            try:
                try:
                    await phase5_runner(**p5_retry_kwargs)
                except ContentFilterBlockedError:
                    fb_exec = resolve_fallback_rule(
                        eff_models.model_routing,
                        default_actor=eff_models.actor,
                        default_clerk=eff_clerk,
                        fallback_reason="phase5_content_filter",
                        force_clerk_swap=True,
                    )
                    if fb_exec is None or profiles_match(fb_exec.clerk_profile, eff_clerk):
                        raise
                    p5_retry_kwargs["profile"] = fb_exec.clerk_profile
                    await phase5_runner(**p5_retry_kwargs)
            except Exception as exc:
                logger.warning(
                    "Phase 5 retry failed for campaign '%s' turn '%s'",
                    sanitize_log_value(campaign_id),
                    sanitize_log_value(turn_id),
                )
                raise HTTPException(
                    status_code=502,
                    detail="Post-turn state finalization failed. Please retry.",
                ) from exc

            telemetry_collector = active_turn_telemetry.get()
            if telemetry_collector is not None:
                final_telemetry = telemetry_collector.merge_retry_into(
                    saved_turn.telemetry, phase5_pending=False
                )
                repo.update_turn_telemetry(saved_turn.id, final_telemetry)

            return repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)
    finally:
        active_turn_telemetry.reset(telemetry_tok)
