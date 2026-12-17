"""Extracted helper functions for turn execution context setup and Phase 1 prep."""

from __future__ import annotations

from typing import Any

from app.db.repos.campaign_bundled_helpers import is_character_retired_on_branch
from app.db.repos.fog_of_war import (
    collect_ancestor_container_ids,
    merge_discovered_states,
    resolve_pov_discovered_state_for_turn,
)
from app.db.repos.turns import resolve_effective_location_props
from app.engine.phase1_pre import (
    collect_adjacent_threshold_character_ids,
    collect_waiting_visitor_targets,
    get_blocked_visible_neighbors,
    parse_knock_slash_command,
    resolve_phase1_threshold_targets,
)
from app.engine.phase2_context import resolve_character_previous_state
from app.engine.spatial_access import collect_player_party_escort_access
from app.engine.world_clock import format_wait_duration_label
from app.routers.campaign_routes.turn_exec.types import TurnExecutionContext
from app.schemas.actor_identity import is_controlled_actor, resolve_turn_pov_actor_id
from app.schemas.character import (
    CharacterDiscoveredState,
    CharacterRecord,
    format_item_names,
)
from app.schemas.persona import PersonaItemInstance, PersonaRecord, PersonaTurnStateSnapshot
from app.schemas.turn import MechanicsTrigger, PreTurnAnalysis
from app.schemas.world import NeighborLocationView


def get_branch_retired_character_ids(
    repo: Any,
    campaign_id: str,
    valid_turn_ids: set[str],
) -> set[str]:
    """Return character IDs soft-retired on the active branch (`valid_turn_ids`)."""
    connect_fn = getattr(repo, "_connect", None)
    if not callable(connect_fn):
        return set()
    conn = connect_fn()
    try:
        rows = conn.execute(
            """
            SELECT character_id, retired_at_turn_id
            FROM campaign_characters
            WHERE campaign_id = ? AND COALESCE(is_retired, 0) = 1
            """,
            (campaign_id,),
        ).fetchall()
    except Exception:
        return set()
    finally:
        conn.close()
    return {
        str(row["character_id"])
        for row in rows
        if is_character_retired_on_branch(
            1, row["retired_at_turn_id"], valid_turn_ids
        )
    }


def resolve_pov_and_filter_participants(
    ctx: TurnExecutionContext,
    participant_ids: list[str],
) -> tuple[str | None, str | None, CharacterRecord | None, list[CharacterRecord]]:
    """Resolve persona/POV IDs and filter controlled/retired actors out of AI NPC participants."""
    persona_char_id = getattr(ctx.campaign, "persona_character_id", None) or None
    req_parent_id = getattr(getattr(ctx, "req", None), "parent_turn_id", None)
    active_leaf_id = getattr(ctx.campaign, "active_leaf_turn_id", None)
    branching_historical = bool(req_parent_id and active_leaf_id and req_parent_id != active_leaf_id)
    parent_pov = getattr(ctx.parent_turn, "pov_actor_id", None)
    camp_active_pov = getattr(ctx.campaign, "active_pov_actor_id", None)
    pov_actor_id = resolve_turn_pov_actor_id(
        parent_pov if branching_historical else camp_active_pov,
        persona_character_id=persona_char_id,
        fallback_active_pov_actor_id=camp_active_pov if branching_historical else parent_pov,
    )
    retired_ids = get_branch_retired_character_ids(
        ctx.repo, ctx.campaign.id, ctx.valid_turn_ids
    )
    is_persona_pov = not pov_actor_id or pov_actor_id == persona_char_id
    eff_persona_ctrl_id = persona_char_id if is_persona_pov else None

    pov_actor_record: CharacterRecord | None = (
        ctx.primary_character
        if (ctx.primary_character is not None and ctx.primary_character.id == pov_actor_id)
        else None
    )
    if pov_actor_id and pov_actor_record is None:
        try:
            pov_actor_record = ctx.repo.get_character(
                pov_actor_id, campaign_id=ctx.campaign.id, valid_turn_ids=ctx.valid_turn_ids
            )
        except KeyError:
            pov_actor_record = None

    participants: list[CharacterRecord] = []
    for cid in participant_ids:
        if cid in retired_ids:
            continue
        try:
            char_rec = ctx.repo.get_character(
                cid, campaign_id=ctx.campaign.id, valid_turn_ids=ctx.valid_turn_ids
            )
        except KeyError:
            continue
        if char_rec.id == pov_actor_id and pov_actor_record is None:
            pov_actor_record = char_rec
        if (is_persona_pov and char_rec.character_scope == "campaign_persona") or is_controlled_actor(
            char_rec.id,
            active_pov_actor_id=pov_actor_id,
            persona_character_id=eff_persona_ctrl_id,
        ):
            continue
        participants.append(char_rec)

    if (
        not participants
        and ctx.primary_character is not None
        and ctx.primary_character.id not in retired_ids
        and not (is_persona_pov and ctx.primary_character.character_scope == "campaign_persona")
        and not is_controlled_actor(
            ctx.primary_character.id,
            active_pov_actor_id=pov_actor_id,
            persona_character_id=eff_persona_ctrl_id,
        )
    ):
        participants = [ctx.primary_character]
    return persona_char_id, pov_actor_id, pov_actor_record, participants


def compute_turn_setup_fow_state(
    ctx: TurnExecutionContext,
) -> tuple[list[str], list[str], list[str]]:
    """Compute effective POV FoW lists (or omniscient lists in GM Mode)."""
    _, pov_disc, _ = resolve_pov_discovered_state_for_turn(ctx.campaign, ctx.parent_turn)
    if ctx.location_changed:
        locs_by_id = {loc.id: loc for loc in ctx.world.locations}
        conts_by_id = {c.id: c for c in ctx.world.containers}
        ancestors = collect_ancestor_container_ids(
            ctx.active_location.id, locs_by_id, conts_by_id
        )
        pov_disc = merge_discovered_states(
            pov_disc,
            CharacterDiscoveredState(
                visited_location_ids=[ctx.active_location.id],
                visited_container_ids=ancestors,
            ),
        )
        if ctx.pov_actor_id and ctx.pov_actor_id in ctx.parent_turn.character_states:
            pov_st = ctx.parent_turn.character_states[ctx.pov_actor_id]
            ctx.parent_turn.character_states[ctx.pov_actor_id] = pov_st.model_copy(
                update={"discovered_state": pov_disc}
            )
    ctx.pov_discovered_state = pov_disc

    if ctx.campaign.world_settings.unlock_lore:
        ws = ctx.parent_turn.world_snapshot
        return (
            list(ws.revealed_edge_ids or []),
            list(ws.visited_location_ids or []),
            list(ws.met_character_ids or []),
        )
    return (
        list(pov_disc.revealed_edge_ids or []),
        list(pov_disc.visited_location_ids or []),
        list(pov_disc.met_character_ids or []),
    )


def collect_scene_and_world_entities(ctx: TurnExecutionContext) -> None:
    """Populate active_scene_entities and world_pool_entities on TurnExecutionContext."""
    world = ctx.world
    parent_turn = ctx.parent_turn
    active_location = ctx.active_location
    present_characters = ctx.present_characters

    active_scene_entities: list[str] = [c.name for c in present_characters]
    active_scene_entities.append(active_location.name)
    for loc_lore in active_location.lore_nodes:
        if loc_lore.category != "secret":
            active_scene_entities.extend(loc_lore.entity_tags)
    for visible_prop in resolve_effective_location_props(
        active_location, parent_turn.world_snapshot, include_hidden=False
    ):
        active_scene_entities.append(visible_prop.name)
    for c in present_characters:
        c_st = parent_turn.character_states.get(c.id, parent_turn.character_state)
        if c_st is not None and c_st.character_id == c.id:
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
    for chunk in ctx.episodic_chunks:
        world_pool_entities.extend(chunk.keywords)

    ctx.active_scene_entities = active_scene_entities
    ctx.world_pool_entities = world_pool_entities


def build_narrator_pre_turn(ctx: TurnExecutionContext) -> None:
    """Populate deterministic PreTurnAnalysis for explicit/auto narrator turns."""
    if ctx.req.narrative_mode == "complication":
        subtext = "Introduce an unexpected external complication or inciting incident"
        queries = [ctx.active_location.name, "hazard", "threat", "complication"] + (
            [ctx.req.narrator_directive] if ctx.req.narrator_directive else []
        )
    elif ctx.req.narrative_mode == "advance":
        wait_mins = ctx.locked_wait_minutes or ctx.req.duration_minutes
        subtext = (
            f"Depict the passage of time ({format_wait_duration_label(wait_mins)})"
            if wait_mins
            else "Depict the passage of time and shifting ambient conditions"
        )
        queries = [ctx.active_location.name, "time", "routine"]
    else:
        subtext = (
            f"Narrator direction: {ctx.req.narrator_directive}"
            if ctx.req.narrator_directive
            else "Environmental narration without player character action"
        )
        queries = [ctx.active_location.name] + (
            [ctx.req.narrator_directive] if ctx.req.narrator_directive else []
        )
    ctx.pre_turn = PreTurnAnalysis(
        user_sentiment="objective, observational",
        subtext_interpretation=subtext,
        mentioned_entities=[ctx.active_location.name],
        memory_search_queries=queries,
        spatial_intent="stay",
        active_speaker_id="__narrator__",
        speaker_order=["__narrator__"],
        dice_mode="disabled",
        manual_dice_value=None,
        mechanics_check=MechanicsTrigger(requires_roll=False),
        character_rolls={},
        resolved_roll=None,
        locked_elapsed_minutes=ctx.locked_wait_minutes,
    )
    ctx.character = ctx.primary_character
    ctx.actor_id = "__narrator__"
    if ctx.primary_character is not None:
        ctx.prev_char_state = resolve_character_previous_state(
            ctx.branch_turns,
            ctx.primary_character,
            ctx.active_location.id if ctx.primary_is_present else ctx.primary_true_loc_id,
        )


def _resolve_pov_items_and_bypass(ctx: TurnExecutionContext) -> tuple[list[Any], tuple[Any, ...]]:
    pov_st = (
        ctx.parent_turn.character_states.get(ctx.pov_actor_id)
        if ctx.pov_actor_id
        else None
    )
    if pov_st is not None:
        items = [*pov_st.equipped, *pov_st.inventory]
        bypass = tuple(pov_st.bypass_blocked_links or ())
        if (
            not bypass
            and ctx.current_player_state is not None
            and ctx.pov_actor_id == ctx.persona_character_id
        ):
            bypass = tuple(ctx.current_player_state.player_bypass_blocked_links or ())
        return items, bypass
    if ctx.current_player_state is not None:
        return (
            [*ctx.current_player_state.equipped, *ctx.current_player_state.inventory],
            tuple(ctx.current_player_state.player_bypass_blocked_links or ()),
        )
    if ctx.persona_snapshot is not None:
        return [*ctx.persona_snapshot.equipped, *ctx.persona_snapshot.inventory], ()
    return [], ()


def build_phase1_kwargs(
    ctx: TurnExecutionContext,
    *,
    phase1_clerk_profile: Any,
    target_character: Any,
    present_chars: list[Any],
    char_states: dict[str, Any],
) -> dict[str, Any]:
    """Assemble keyword arguments for run_phase1_pre_analysis."""
    escort_items, escort_bypass_links = collect_player_party_escort_access(
        ctx.parent_turn.world_snapshot.parties,
        char_states,
        active_location_id=ctx.active_location.id,
        player_actor_id=ctx.pov_actor_id,
        persona_character_id=ctx.persona_character_id,
    )
    pov_items, pov_bypass = _resolve_pov_items_and_bypass(ctx)
    pov_st = (
        ctx.parent_turn.character_states.get(ctx.pov_actor_id)
        if ctx.pov_actor_id
        else None
    )
    eff_revealed_edges = (
        list(ctx.pov_discovered_state.revealed_edge_ids)
        if (ctx.pov_discovered_state is not None and not ctx.campaign.world_settings.unlock_lore)
        else ctx.parent_turn.world_snapshot.revealed_edge_ids
    )
    return dict(
        user_message=ctx.effective_user_message,
        character=target_character,
        active_location=ctx.active_location,
        neighbors=ctx.neighbors,
        known_entities=ctx.known_entities,
        dice_mode=ctx.req.dice_mode,
        manual_dice_override=ctx.req.manual_dice_override,
        present_characters=present_chars,
        previous_speaker_id=ctx.parent_turn.actor_id,
        character_states=char_states,
        profile=phase1_clerk_profile,
        prompt_template=ctx.effective_prompts.get("clerk_pre_turn_system"),
        character_choices=ctx.applied_choices,
        message_is_synthetic=ctx.message_is_synthetic,
        persona_snapshot=ctx.persona_snapshot,
        current_player_items=pov_items or None,
        disclosure_detection_mode=ctx.eff_disclosure_mode,
        decomposed_message=ctx.decomposed_msg,
        party_action=ctx.effective_party_action,
        is_search_action=ctx.is_search_action,
        search_focus=ctx.search_focus,
        other_known_locations=ctx.candidate_known_locations,
        recent_turns_excerpt=ctx.recent_turns_excerpt,
        scene_flags=ctx.active_scene_flags,
        routing_rules=ctx.phase1_routing_rules,
        remote_characters=ctx.remote_comms_characters,
        remote_overflow_names=ctx.remote_comms_overflow_names,
        edge_block_overrides=ctx.parent_turn.world_snapshot.edge_block_overrides,
        player_bypass_blocked_links=pov_bypass,
        escort_items=escort_items,
        escort_bypass_links=escort_bypass_links,
        subject_character=ctx.pov_actor_record,
        subject_state=pov_st,
        primary_target_id=ctx.pov_actor_id,
        waiting_visitors=collect_waiting_visitor_targets(
            participants=ctx.participants,
            present_character_ids=ctx.present_char_ids,
            character_states=ctx.parent_turn.character_states,
            parties=ctx.active_parties,
            active_location_id=ctx.active_location.id,
            neighbors=ctx.neighbors,
            world_edges=ctx.world.edges,
            revealed_edge_ids=eff_revealed_edges,
            unlock_lore=bool(ctx.campaign.world_settings.unlock_lore),
        ),
    )


def resolve_player_blocked_neighbors(ctx: TurnExecutionContext) -> list[NeighborLocationView]:
    """Return currently blocked visible adjacent exits considering player + escort access."""
    eff_ctrl_persona = (
        ctx.persona_character_id
        if (not ctx.pov_actor_id or ctx.pov_actor_id == ctx.persona_character_id)
        else None
    )
    escort_items, escort_bypass = collect_player_party_escort_access(
        ctx.active_parties,
        ctx.parent_turn.character_states,
        active_location_id=ctx.active_location.id,
        player_actor_id=ctx.pov_actor_id,
        persona_character_id=eff_ctrl_persona,
    )
    p_items, p_bypass = _resolve_pov_items_and_bypass(ctx)
    return get_blocked_visible_neighbors(
        ctx.neighbors,
        active_location_id=ctx.active_location.id,
        edge_block_overrides=ctx.parent_turn.world_snapshot.edge_block_overrides,
        player_items=p_items,
        player_bypass_blocked_links=p_bypass,
        escort_items=escort_items,
        escort_bypass_links=escort_bypass,
    )


def apply_knock_or_threshold_targeting(
    ctx: TurnExecutionContext,
    effective_user_message: str,
) -> tuple[str, bool]:
    """Handle `/knock` slash command and explicit `threshold_target_location_id` validation."""
    from fastapi import HTTPException

    blocked_nbs = resolve_player_blocked_neighbors(ctx)
    is_knock_cmd, knock_dest_id, knock_rem, knock_err = parse_knock_slash_command(
        effective_user_message,
        blocked_nbs,
        explicit_target_location_id=ctx.req.threshold_target_location_id,
    )
    if is_knock_cmd:
        if ctx.is_narrator:
            raise HTTPException(status_code=422, detail="/knock cannot be executed in narrator modes.")
        if knock_err is not None or knock_dest_id is None:
            raise HTTPException(status_code=422, detail=knock_err or "Invalid /knock target.")
        ctx.threshold_slash_target_location_id = knock_dest_id
        ctx.threshold_slash_message = knock_rem
        if knock_rem:
            return knock_rem, False
        dest_name = next((nb.destination.name for nb in blocked_nbs if nb.destination.id == knock_dest_id), knock_dest_id)
        return f"I knock at the door to {dest_name} and wait for an answer.", True

    req_tid = (ctx.req.threshold_target_location_id or "").strip()
    if req_tid:
        if ctx.is_narrator:
            raise HTTPException(status_code=422, detail="Threshold targeting is unavailable in narrator modes.")
        matched_nb = next((nb for nb in blocked_nbs if nb.destination.id == req_tid), None)
        if matched_nb is None:
            raise HTTPException(status_code=422, detail="Selected door/exit is not a currently blocked adjacent exit.")
        ctx.threshold_slash_target_location_id = matched_nb.destination.id
        if not effective_user_message:
            return f"I knock at the door to {matched_nb.destination.name} and wait for an answer.", True
    return effective_user_message, False


def partition_adjacent_threshold_mentions(
    ctx: TurnExecutionContext,
    all_participants: list[Any],
) -> dict[str, str]:
    """Map `@character` candidates inside blocked neighbor rooms or waiting at threshold."""
    if ctx.is_narrator:
        return {}
    return collect_adjacent_threshold_character_ids(
        participants=all_participants,
        present_character_ids=ctx.present_char_ids,
        blocked_neighbors=resolve_player_blocked_neighbors(ctx),
        character_states=ctx.parent_turn.character_states,
        parties=ctx.active_parties,
        active_location_id=ctx.active_location.id,
        all_visible_neighbors=ctx.neighbors,
    )


def apply_post_phase1_threshold_resolution(ctx: TurnExecutionContext) -> None:
    """Resolve `ctx.threshold_*` fields and sync `ctx.pre_turn` after Phase 1."""
    if ctx.is_narrator:
        ctx.threshold_target_location_id = None
        ctx.threshold_contact_mode = "none"
        ctx.threshold_characters = []
        ctx.threshold_empty_room = False
        return
    thresh_res = resolve_phase1_threshold_targets(
        explicit_target_location_id=ctx.threshold_slash_target_location_id,
        phase1_target_location_id=ctx.pre_turn.threshold_target_location_id,
        blocked_neighbors=resolve_player_blocked_neighbors(ctx),
        participants=ctx.participants,
        present_character_ids=ctx.present_char_ids,
        character_states=ctx.parent_turn.character_states,
        parties=ctx.active_parties,
        decomposed_message=ctx.decomposed_msg,
        world_edges=ctx.world.edges,
        user_message=ctx.effective_user_message,
        active_location_id=ctx.active_location.id,
        all_visible_neighbors=ctx.neighbors,
    )
    ctx.threshold_target_location_id = thresh_res.target_location_id
    ctx.threshold_contact_mode = thresh_res.contact_mode
    ctx.threshold_characters = list(thresh_res.threshold_characters or [])
    ctx.threshold_empty_room = thresh_res.empty_room
    ctx.pre_turn.threshold_target_location_id = thresh_res.target_location_id
    ctx.pre_turn.threshold_contact_mode = thresh_res.contact_mode
    ctx.pre_turn.threshold_target_character_ids = [c.id for c in ctx.threshold_characters]


def build_player_state_fallback(
    repo: Any,
    *,
    turn_id: str,
    parent_turn: Any,
    persona_snapshot: PersonaRecord | None,
    pov_actor_id: str | None,
    persona_character_id: str | None,
    pov_actor_record: CharacterRecord | None,
) -> PersonaTurnStateSnapshot:
    """Resolve current player turn state or hydrate fallback from POV character snapshot."""
    is_non_persona_pov = bool(
        pov_actor_id and (persona_character_id is None or pov_actor_id != persona_character_id)
    )
    if not is_non_persona_pov:
        existing = repo.get_campaign_persona_turn_state(turn_id)
        if existing is not None:
            return existing
    eff_pov = pov_actor_id or persona_character_id
    pov_state = (
        parent_turn.character_states.get(eff_pov)
        if parent_turn is not None and eff_pov
        else None
    )
    use_pov_char = bool(
        pov_state is not None
        or ((persona_snapshot is None or is_non_persona_pov) and pov_actor_record is not None)
    )
    if use_pov_char:
        eq_src = (
            pov_state.equipped
            if pov_state is not None
            else (pov_actor_record.equipped if pov_actor_record is not None else ())
        )
        inv_src = (
            pov_state.inventory
            if pov_state is not None
            else (pov_actor_record.inventory if pov_actor_record is not None else ())
        )
        return PersonaTurnStateSnapshot(
            turn_id=turn_id,
            equipped=[PersonaItemInstance.model_validate(it.model_dump()) for it in eq_src],
            inventory=[PersonaItemInstance.model_validate(it.model_dump()) for it in inv_src],
            physical_stance=pov_state.physical_stance if pov_state is not None else "unspecified",
            physical_context=pov_state.physical_context if pov_state is not None else "",
            player_bypass_blocked_links=(
                list(pov_state.bypass_blocked_links) if pov_state is not None else []
            ),
        )
    return PersonaTurnStateSnapshot(
        turn_id=turn_id,
        equipped=list(persona_snapshot.equipped) if persona_snapshot is not None else [],
        inventory=list(persona_snapshot.inventory) if persona_snapshot is not None else [],
        physical_stance="unspecified",
        physical_context="",
    )
