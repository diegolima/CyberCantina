"""Phase 2 turn context resolver and 4-zone prompt message assembler."""

from __future__ import annotations

from collections.abc import Sequence
from app.config import settings
from app.engine.mentions import (
    DecomposedUserMessage,
    decompose_user_message,
)
from app.engine.movement import (
    compute_non_secret_reachable_location_ids,
    format_recent_arrivals_cue,
    mask_movement_events_for_player,
)
from app.engine.telemetry import active_turn_telemetry
from app.schemas.character import (
    CharacterRecord,
    CognitionBlock,
)
from app.schemas.party import PartyRecord
from app.schemas.persona import (
    PersonaRecord,
    PersonaTurnStateSnapshot,
)
from app.schemas.telemetry import Phase4BudgetReport
from app.schemas.turn import (
    EpisodicChunkRecord,
    NarrativeVoice,
    PreTurnAnalysis,
    RecalledMemoryItem,
    TurnNodeRecord,
)
from app.schemas.world import (
    LocationNode,
    LocationProp,
    NeighborLocationView,
    WorldRecord,
    resolve_revealed_edge_pairs,
)
from typing import Any

from app.engine.context.item_lore import (
    resolve_phase2_item_lore_and_known_personas,
)
from app.engine.context.lore_scope import (
    _PROMPT_SAFETY_MARGIN_TOKENS,
    did_character_witness_chunk,
    estimate_messages_tokens,
    get_immediate_level1_container,
    logger,
    was_character_present_on_turn,
)
from app.engine.context.prompt_blocks import (
    format_zone3_working_window_entries,
    resolve_non_secret_reachable_ids,
)
from app.engine.context.remote_comms import elevate_and_recall_remote_context
from app.engine.context.threshold import (
    build_present_recall_scope,
    format_threshold_visitors_cue,
    project_extra_cast_states,
    resolve_phase2_threshold_context,
    select_zone3_working_window,
)
from app.engine.context.transit_cue import append_recent_fast_travel_cue
from app.engine.context.zone1_static import resolve_zone1_system_prompt
from app.engine.context.zone2_episodic import (
    TurnContextBundle,
    pack_recalled_items_to_budget,
    render_zone2_lod_episodic_summary,
)
from app.engine.context.zone4_ephemeral import (
    _project_snapshot_to_elapsed,
    build_zone4_ephemeral_tail_frame,
    resolve_character_previous_state,
)

def append_pending_join_arrival_cues(
    base_cue: str,
    *,
    leaf_turn: TurnNodeRecord,
    active_location: LocationNode,
    present_characters: Sequence[CharacterRecord] | None,
) -> str:
    """Append concise arrival lines for mid-campaign newcomers with arrival_cue_pending=True."""
    lines: list[str] = [base_cue.strip()] if base_cue and base_cue.strip() else []
    states = leaf_turn.character_states or {}
    for pc in present_characters or ():
        st = states.get(pc.id)
        if st is None or st.join_meta is None:
            continue
        if (
            st.join_meta.arrival_cue_pending
            and st.current_location_id == active_location.id
            and st.join_meta.join_location_id == active_location.id
        ):
            lines.append(
                f"{pc.name} has just arrived at {active_location.name} and has not witnessed earlier events here."
            )
    return "\n".join(lines)


def _safe_recent_arrivals_cue(
    *,
    world: WorldRecord,
    leaf_turn: TurnNodeRecord,
    active_location: LocationNode,
    present_characters: Sequence[CharacterRecord],
    branch_turns: Sequence[TurnNodeRecord] = (),
) -> str:
    raw_events = (
        leaf_turn.post_turn.party_event_delta.movement_events
        if leaf_turn.post_turn and leaf_turn.post_turn.party_event_delta
        else ()
    )
    base_cue = ""
    if raw_events:
        rev_ids = set(leaf_turn.world_snapshot.revealed_edge_ids or ())
        rev_pairs = resolve_revealed_edge_pairs(world.edges, rev_ids)
        start_loc_id = next(
            (loc.id for loc in world.locations if loc.is_starting_location),
            world.locations[0].id if world.locations else active_location.id,
        )
        reachable = compute_non_secret_reachable_location_ids(
            world.locations,
            world.edges,
            start_location_id=start_loc_id,
            revealed_edge_ids=rev_ids,
            revealed_edge_pairs=rev_pairs,
            visited_location_ids=leaf_turn.world_snapshot.visited_location_ids or (),
            current_location_id=active_location.id,
        )
        masked = mask_movement_events_for_player(
            raw_events,
            edges=world.edges,
            revealed_edge_ids=rev_ids,
            revealed_edge_pairs=rev_pairs,
            non_secret_reachable_ids=reachable,
        )
        present_ids = {c.id for c in (present_characters or ())}
        co_located_parties = {
            p.id
            for p in (leaf_turn.world_snapshot.parties or ())
            if p.location_id == active_location.id
            and not (p.movement_plan is not None and p.movement_plan.in_transit)
        }
        filtered = [
            ev
            for ev in masked
            if (ev.unit_kind == "solo" and ev.character_id in present_ids)
            or (ev.unit_kind == "party" and ev.party_id in co_located_parties)
        ]
        base_cue = format_recent_arrivals_cue(
            filtered,
            location_names={loc.id: loc.name for loc in world.locations},
            active_location_id=active_location.id,
        )
    cue = append_pending_join_arrival_cues(
        base_cue, leaf_turn=leaf_turn, active_location=active_location, present_characters=present_characters
    )
    return append_recent_fast_travel_cue(cue, branch_turns=branch_turns)


async def resolve_phase2_turn_context(
    *,
    repo: Any,
    campaign_id: str,
    world: WorldRecord,
    branch_turns: list[TurnNodeRecord],
    pre_turn: PreTurnAnalysis,
    user_message: str,
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    present_characters: list[CharacterRecord],
    character_name_map: dict[str, str],
    episodic_chunks: list[EpisodicChunkRecord],
    is_narrator: bool = False,
    narrative_mode: str | None = None,
    narrator_directive: str | None = None,
    working_memory_turns: int | None = None,
    actor_system_prompt_template: str | None = None,
    rag_top_k: int = 5,
    persona_snapshot: PersonaRecord | None = None,
    current_player_state: PersonaTurnStateSnapshot | None = None,
    decomposed_message: DecomposedUserMessage | None = None,
    recall_budget_cognition_tokens: int | None = None,
    recall_budget_prose_tokens: int | None = None,
    narrative_voice: NarrativeVoice = "first_person",
    recent_arrivals_cue: str | None = None,
    non_secret_reachable_location_ids: set[str] | None = None,
    remote_comms_characters: list[CharacterRecord] | None = None,
    remote_comms_medium: str = "",
    threshold_characters: list[CharacterRecord] | None = None,
    threshold_target_location_id: str | None = None,
    threshold_contact_mode: str = "none",
    threshold_empty_room: bool = False,
    wait_interruption_notes: Sequence[str] = (),
    active_pov_actor_id: str | None = None,
    persona_character_id: str | None = None,
    pov_actor_record: CharacterRecord | None = None,
) -> TurnContextBundle:
    """Phase 2: Scoped RAG & Context Resolution.
    Computes query embeddings once and partitions memory items between shared scene items
    and strictly epistemically-isolated per-character items.
    """
    decomp = (
        decomposed_message
        if decomposed_message is not None
        else decompose_user_message(user_message, present_characters)
    )
    leaf_turn = branch_turns[-1]
    join_metas = {
        c.id: leaf_turn.character_states[c.id].join_meta
        for c in present_characters
        if c.id in leaf_turn.character_states
        and leaf_turn.character_states[c.id].join_meta is not None
    }
    valid_branch_turn_ids = {t.id for t in branch_turns}
    char_ids = [c.id for c in present_characters]
    wm_limit = (
        working_memory_turns
        if working_memory_turns is not None
        else settings.memory_config.working_memory_turns
    )
    recent_turn_texts = [f"{t.user_message}\n{t.raw_prose}" for t in branch_turns[-wm_limit:]]
    effective_queries = list(pre_turn.memory_search_queries)
    if user_message and user_message.strip():
        effective_queries.append(user_message.strip())

    (
        character_witnessed_turn_ids,
        shared_wm_ids,
        exclude_turn_ids_by_char,
        episodic_chunk_spans,
        episodic_chunk_witnesses,
        turn_depth_by_id,
    ) = build_present_recall_scope(
        branch_turns=branch_turns,
        episodic_chunks=episodic_chunks,
        present_characters=present_characters,
        join_metas=join_metas,
        working_memory_turns=working_memory_turns,
        is_narrator=is_narrator,
    )

    imm_container = get_immediate_level1_container(active_location, world)
    recall_bundle = await repo.vector_store.search_memories_for_characters(
        queries=effective_queries,
        mentioned_entities=pre_turn.mentioned_entities,
        world_id=world.id,
        character_ids=char_ids,
        campaign_id=campaign_id,
        valid_branch_turn_ids=valid_branch_turn_ids,
        character_witnessed_turn_ids=character_witnessed_turn_ids,
        exclude_turn_ids=shared_wm_ids,
        exclude_turn_ids_by_char=exclude_turn_ids_by_char,
        episodic_chunk_spans=episodic_chunk_spans,
        episodic_chunk_witnesses=episodic_chunk_witnesses,
        turn_depth_by_id=turn_depth_by_id,
        recent_turn_texts=recent_turn_texts,
        use_dynamic_max=True,
        top_k=rag_top_k,
        exclude_location_id=active_location.id,
        exclude_container_id=imm_container.id if imm_container else None,
    )

    target_elapsed = leaf_turn.world_snapshot.campaign_elapsed_minutes
    all_character_states = {
        c.id: _project_snapshot_to_elapsed(
            resolve_character_previous_state(branch_turns, c, active_location.id),
            c,
            target_elapsed,
        )
        for c in present_characters
    }
    remote_chars = list(remote_comms_characters or [])
    project_extra_cast_states(
        resolved_all_states=all_character_states,
        branch_turns=branch_turns,
        remote_comms_characters=remote_chars,
        threshold_characters=None,
        fallback_location_id=active_location.id,
        target_elapsed_minutes=target_elapsed,
        is_narrator=is_narrator,
    )

    eff_pov_id = (active_pov_actor_id or "").strip() or (persona_character_id or "").strip() or (leaf_turn.pov_actor_id or "").strip() or None
    pov_state_for_ctx = (
        _project_snapshot_to_elapsed(resolve_character_previous_state(branch_turns, pov_actor_record, active_location.id), pov_actor_record, target_elapsed)
        if pov_actor_record is not None
        else (leaf_turn.character_states.get(eff_pov_id) if eff_pov_id else None)
    )
    shared_items, per_char_items, per_char_known = (
        resolve_phase2_item_lore_and_known_personas(
            world=world, branch_turns=branch_turns, episodic_chunks=episodic_chunks,
            present_characters=present_characters, all_character_states=all_character_states,
            pre_turn=pre_turn, user_message=user_message, narrator_directive=narrator_directive,
            shared_scene_items=recall_bundle.shared_scene_items,
            per_character_recalled_items=recall_bundle.by_character, is_narrator=is_narrator,
            working_memory_turns=working_memory_turns, persona_snapshot=persona_snapshot,
            current_player_state=current_player_state, decomposed_message=decomp,
            subject_actor_id=eff_pov_id, persona_character_id=persona_character_id,
            subject_character=pov_actor_record, subject_state=pov_state_for_ctx,
        )
    )

    shared_items, per_char_items = await elevate_and_recall_remote_context(
        repo=repo,
        world=world,
        campaign_id=campaign_id,
        branch_turns=branch_turns,
        episodic_chunks=episodic_chunks,
        present_characters=present_characters,
        remote_characters=remote_chars,
        decomposed=decomp,
        all_character_states=all_character_states,
        character_name_map=character_name_map,
        pre_turn=pre_turn,
        valid_branch_turn_ids=valid_branch_turn_ids,
        episodic_chunk_spans=episodic_chunk_spans,
        turn_depth_by_id=turn_depth_by_id,
        join_metas=join_metas,
        shared_items=shared_items,
        per_char_items=per_char_items,
        effective_queries=effective_queries,
        recent_turn_texts=recent_turn_texts,
        working_memory_turns=working_memory_turns,
        rag_top_k=rag_top_k,
        recall_budget_prose_tokens=recall_budget_prose_tokens,
        is_narrator=is_narrator,
    )

    eff_arrivals_cue = (
        recent_arrivals_cue if recent_arrivals_cue is not None else _safe_recent_arrivals_cue(
            world=world, leaf_turn=leaf_turn, active_location=active_location,
            present_characters=present_characters, branch_turns=branch_turns,
        )
    )

    eff_reachable_ids = non_secret_reachable_location_ids
    if eff_reachable_ids is None:
        eff_reachable_ids = resolve_non_secret_reachable_ids(
            world,
            revealed_edge_ids=leaf_turn.world_snapshot.revealed_edge_ids or (),
            visited_location_ids=leaf_turn.world_snapshot.visited_location_ids or (),
            active_location_id=active_location.id,
        )

    t_chars, visitors_cue = await resolve_phase2_threshold_context(
        repo=repo, world=world, campaign_id=campaign_id, branch_turns=branch_turns,
        episodic_chunks=episodic_chunks, active_location=active_location, neighbors=neighbors,
        present_characters=present_characters, threshold_characters=threshold_characters,
        decomposed=decomp, user_message=user_message, all_character_states=all_character_states,
        character_name_map=character_name_map, pre_turn=pre_turn,
        valid_branch_turn_ids=valid_branch_turn_ids, episodic_chunk_spans=episodic_chunk_spans,
        turn_depth_by_id=turn_depth_by_id, join_metas=join_metas, per_char_items=per_char_items,
        working_memory_turns=working_memory_turns, rag_top_k=rag_top_k,
        recall_budget_prose_tokens=recall_budget_prose_tokens, is_narrator=is_narrator,
        wait_interruption_notes=wait_interruption_notes,
    )

    return TurnContextBundle(
        world=world,
        branch_turns=branch_turns,
        leaf_turn=leaf_turn,
        active_location=active_location,
        neighbors=neighbors,
        present_characters=present_characters,
        pre_turn=pre_turn,
        user_message=user_message,
        episodic_chunks=episodic_chunks,
        shared_scene_items=shared_items,
        per_character_recalled_items=per_char_items,
        all_character_states=all_character_states,
        character_name_map=character_name_map,
        is_narrator=is_narrator,
        narrative_mode=narrative_mode,
        narrator_directive=narrator_directive,
        working_memory_turns=working_memory_turns,
        actor_system_prompt_template=actor_system_prompt_template,
        persona_snapshot=persona_snapshot,
        current_player_state=current_player_state,
        per_character_known_personas=per_char_known,
        decomposed_message=decomp,
        recall_budget_cognition_tokens=recall_budget_cognition_tokens,
        active_parties=list(leaf_turn.world_snapshot.parties or []),
        narrative_voice=narrative_voice,
        recent_arrivals_cue=eff_arrivals_cue,
        non_secret_reachable_location_ids=eff_reachable_ids,
        remote_comms_characters=remote_chars,
        remote_comms_medium=remote_comms_medium,
        threshold_characters=t_chars,
        threshold_visitors_cue=visitors_cue,
        threshold_target_location_id=threshold_target_location_id,
        threshold_contact_mode=threshold_contact_mode,
        threshold_empty_room=threshold_empty_room,
        wait_interruption_notes=list(wait_interruption_notes),
        active_pov_actor_id=active_pov_actor_id or getattr(leaf_turn, "pov_actor_id", None) or None,
        persona_character_id=persona_character_id,
        pov_actor_record=pov_actor_record,
    )


def assemble_four_zone_messages(
    *,
    world: WorldRecord,
    character: CharacterRecord | None,
    branch_turns: list[TurnNodeRecord],
    episodic_chunks: list[EpisodicChunkRecord],
    active_location: LocationNode,
    neighbors: list[NeighborLocationView],
    recalled_items: list[RecalledMemoryItem],
    pre_turn: PreTurnAnalysis,
    user_message: str,
    present_characters: list[CharacterRecord] | None = None,
    character_name_map: dict[str, str] | None = None,
    working_memory_turns: int | None = None,
    actor_system_prompt_template: str | None = None,
    is_narrator: bool = False,
    is_solo: bool = False,
    narrative_mode: str | None = None,
    narrator_directive: str | None = None,
    established_cognition: CognitionBlock | None = None,
    established_cognitions: dict[str, CognitionBlock] | None = None,
    persona_snapshot: PersonaRecord | None = None,
    current_player_state: PersonaTurnStateSnapshot | None = None,
    decomposed_message: DecomposedUserMessage | None = None,
    origin_location_id: str | None = None,
    max_context_tokens: int | None = None,
    reserved_output_tokens: int = 0,
    min_working_memory_turns: int | None = None,
    lod_summary_chunks: int | None = None,
    lod_importance_bonus: int | None = None,
    zone2_budget_share_pct: int | None = None,
    recall_budget_prose_tokens: int | None = None,
    active_parties: list[PartyRecord] | None = None,
    budget_report_out: list[Phase4BudgetReport] | None = None,
    newly_discovered_edge_ids: set[str] | None = None,
    visible_location_props: list[LocationProp] | None = None,
    newly_revealed_prop_ids: set[str] | None = None,
    newly_spawned_prop_ids: set[str] | None = None,
    narrative_voice: NarrativeVoice | None = None,
    pov_character: CharacterRecord | None = None,
    routing_prompt_addendum: str = "",
    recent_arrivals_cue: str | None = None,
    non_secret_reachable_location_ids: set[str] | None = None,
    prose_guidance: str | None = None,
    remote_comms_characters: list[CharacterRecord] | None = None,
    remote_comms_medium: str = "",
    dormant_bundled_characters: Sequence[CharacterRecord] | None = None,
    threshold_characters: list[CharacterRecord] | None = None,
    threshold_target_location_id: str | None = None,
    threshold_empty_room: bool = False,
    wait_interruption_notes: Sequence[str] = (),
    threshold_visitors_cue: str | None = None,
    active_pov_actor_id: str | None = None,
    persona_character_id: str | None = None,
    pov_actor_record: CharacterRecord | None = None,
) -> list[dict[str, str]]:
    """Construct the complete 4-Zone OpenAI messages array for the Main Actor Model."""
    zone_pov_char = pov_character or character
    eff_is_solo = bool(
        is_solo
        or (not is_narrator and present_characters is not None and len(present_characters) == 0)
    )
    zone1_prompt = resolve_zone1_system_prompt(
        world,
        character=character,
        zone_pov_char=zone_pov_char,
        present_characters=present_characters,
        is_narrator=is_narrator,
        eff_is_solo=eff_is_solo,
        narrative_voice=narrative_voice,
        actor_system_prompt_template=actor_system_prompt_template,
        persona_snapshot=persona_snapshot,
        subject_character=pov_actor_record,
    )
    zone1_msg = {
        "role": "system",
        "content": zone1_prompt,
    }

    # Determine where Working Memory (Zone 3) starts, filtering to turns witnessed by present cast
    leaf_turn = branch_turns[-1]
    cast_for_meta, join_metas, working_window = select_zone3_working_window(
        branch_turns=branch_turns, episodic_chunks=episodic_chunks,
        present_characters=present_characters, zone_pov_char=zone_pov_char,
        character=character, is_narrator=is_narrator, eff_is_solo=eff_is_solo,
        narrative_voice=narrative_voice, working_memory_turns=working_memory_turns,
        default_working_memory_turns=settings.memory_config.working_memory_turns,
    )

    # Zone 3: Verbatim recent turns (with old <cognition> stripped to preserve context window)
    name_lookup = dict(character_name_map or {})
    zone3_turn_entries = format_zone3_working_window_entries(
        working_window=working_window,
        present_characters=present_characters,
        zone_pov_char=zone_pov_char,
        character=character,
        character_name_map=name_lookup,
        narrative_voice=narrative_voice,
        is_narrator=is_narrator,
        eff_is_solo=eff_is_solo,
        was_present_fn=was_character_present_on_turn,
    )

    # Zone 4: Ephemeral Turn Frame + latest user message at the very tail
    target_elapsed = leaf_turn.world_snapshot.campaign_elapsed_minutes
    char_state = (
        _project_snapshot_to_elapsed(
            resolve_character_previous_state(branch_turns, zone_pov_char, active_location.id),
            zone_pov_char,
            target_elapsed,
        )
        if zone_pov_char is not None
        else None
    )
    resolved_all_states = (
        {}
        if (eff_is_solo or (not present_characters and zone_pov_char is None))
        else {
            c.id: _project_snapshot_to_elapsed(
                resolve_character_previous_state(branch_turns, c, active_location.id),
                c,
                target_elapsed,
            )
            for c in (present_characters or ([zone_pov_char] if zone_pov_char is not None else []))
        }
    )
    project_extra_cast_states(
        resolved_all_states=resolved_all_states,
        branch_turns=branch_turns,
        remote_comms_characters=remote_comms_characters,
        threshold_characters=threshold_characters,
        fallback_location_id=active_location.id,
        target_elapsed_minutes=target_elapsed,
        is_narrator=is_narrator,
    )
    eff_recall_prose_budget = (
        recall_budget_prose_tokens
        if recall_budget_prose_tokens is not None
        else settings.memory_config.recall_budget_prose_tokens
    )
    packed_recalled_items = (
        pack_recalled_items_to_budget(recalled_items, eff_recall_prose_budget)
        if recalled_items
        else []
    )

    eff_arrivals_cue = (
        recent_arrivals_cue if recent_arrivals_cue is not None else _safe_recent_arrivals_cue(
            world=world, leaf_turn=leaf_turn, active_location=active_location,
            present_characters=present_characters, branch_turns=branch_turns,
        )
    )
    eff_visitors_cue = (
        threshold_visitors_cue
        if threshold_visitors_cue is not None
        else format_threshold_visitors_cue(
            world=world, active_location=active_location, neighbors=neighbors,
            parties=active_parties if active_parties is not None else leaf_turn.world_snapshot.parties,
            character_states=leaf_turn.character_states, character_name_map=name_lookup,
            extra_notes=wait_interruption_notes,
            revealed_edge_ids=leaf_turn.world_snapshot.revealed_edge_ids,
        )
    )
    zone4_content = build_zone4_ephemeral_tail_frame(
        user_message=user_message,
        character=zone_pov_char,
        world_snapshot=leaf_turn.world_snapshot,
        character_state=char_state,
        active_location=active_location,
        neighbors=neighbors,
        recalled_items=packed_recalled_items,
        pre_turn=pre_turn,
        present_characters=[] if eff_is_solo else present_characters,
        all_character_states=resolved_all_states,
        character_name_map=name_lookup,
        is_narrator=is_narrator,
        is_solo=eff_is_solo,
        narrative_mode=narrative_mode,
        narrator_directive=narrator_directive,
        established_cognition=established_cognition,
        established_cognitions=established_cognitions,
        persona_snapshot=persona_snapshot,
        current_player_state=current_player_state,
        decomposed_message=decomposed_message,
        world=world,
        origin_location_id=origin_location_id,
        active_parties=(
            list(active_parties)
            if active_parties is not None
            else list(leaf_turn.world_snapshot.parties or [])
        ),
        newly_discovered_edge_ids=newly_discovered_edge_ids,
        visible_location_props=visible_location_props,
        newly_revealed_prop_ids=newly_revealed_prop_ids,
        newly_spawned_prop_ids=newly_spawned_prop_ids,
        narrative_voice=narrative_voice,
        routing_prompt_addendum=routing_prompt_addendum,
        recent_arrivals_cue=eff_arrivals_cue,
        non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        prose_guidance=prose_guidance,
        remote_comms_characters=remote_comms_characters,
        remote_comms_medium=remote_comms_medium,
        dormant_bundled_characters=dormant_bundled_characters,
        threshold_characters=threshold_characters,
        threshold_target_location_id=threshold_target_location_id,
        threshold_empty_room=threshold_empty_room,
        wait_interruption_notes=wait_interruption_notes,
        threshold_visitors_cue=eff_visitors_cue,
        primary_target_id=active_pov_actor_id or (leaf_turn.pov_actor_id or None) or persona_character_id,
        persona_character_id=persona_character_id, subject_character=pov_actor_record,
        subject_state=leaf_turn.character_states.get(pov_actor_record.id) if pov_actor_record else None,
    )
    zone4_msg = {"role": "user", "content": zone4_content}

    # Zone 2 Sealed-Episode LOD Cascade + Zone 3 Floor Protection:
    # 1. Render Zone 2 using LOD tiers (newest/salient chunks in 'summary', older chunks in 1-line 'synopsis').
    # 2. Protect at least `min_working_memory_turns` in Zone 3 before cascading Zone 2 LOD (summary -> synopsis -> dropped).
    # 3. Only trim Zone 3 below `min_working_memory_turns` if Zone 2 is completely dropped and budget is still exceeded.
    eff_min_wm = (
        min_working_memory_turns
        if min_working_memory_turns is not None
        else settings.memory_config.min_working_memory_turns
    )
    eff_lod_chunks = (
        lod_summary_chunks
        if lod_summary_chunks is not None
        else settings.memory_config.lod_summary_chunks
    )
    eff_lod_bonus = (
        lod_importance_bonus
        if lod_importance_bonus is not None
        else settings.memory_config.lod_importance_bonus
    )
    eff_z2_share_pct = (
        zone2_budget_share_pct
        if zone2_budget_share_pct is not None
        else settings.memory_config.zone2_budget_share_pct
    )

    if not is_narrator and not eff_is_solo and cast_for_meta:
        active_chunks = [
            ch
            for ch in episodic_chunks
            if any(
                did_character_witness_chunk(
                    ch, c.id, branch_turns, join_metas.get(c.id)
                )
                for c in cast_for_meta
            )
        ]
    else:
        active_chunks = list(episodic_chunks)
    zone2, initial_lod_tiers = render_zone2_lod_episodic_summary(
        active_chunks,
        lod_summary_chunks=eff_lod_chunks,
        lod_importance_bonus=eff_lod_bonus,
    )
    lod_tiers = dict(initial_lod_tiers)
    total_zone3_available = len(zone3_turn_entries)
    total_zone2_available = len(active_chunks)
    zone1_tokens = estimate_messages_tokens([zone1_msg])
    zone4_tokens = estimate_messages_tokens([zone4_msg])
    turn_costs = [estimate_messages_tokens(entry) for entry in zone3_turn_entries]
    zone3_tokens = sum(turn_costs)
    zone2_tokens = (
        estimate_messages_tokens([{"role": "system", "content": zone2}])
        if zone2
        else 0
    )
    dropped_zone3 = 0
    dropped_zone2 = 0
    downgraded_zone2 = 0
    trimmed_below_min_wm = False
    base_exceeds_budget = False
    estimated_cropped_tokens = 0
    input_budget: int | None = None

    if max_context_tokens is not None and max_context_tokens > 0:
        input_budget = max(
            0,
            int(max_context_tokens)
            - max(0, int(reserved_output_tokens))
            - _PROMPT_SAFETY_MARGIN_TOKENS,
        )
        base_tokens = zone1_tokens + zone4_tokens

        remaining_history_budget = max(0, input_budget - base_tokens)
        z2_share_cap = int(remaining_history_budget * (eff_z2_share_pct / 100.0))

        # Guaranteed Zone 3 budget is at least (100 - eff_z2_share_pct)% of remaining_history_budget,
        # plus any unused portion of Zone 2's share cap.
        guaranteed_z3_budget = max(
            0, remaining_history_budget - min(zone2_tokens, z2_share_cap)
        )
        protected_floor_count = 0
        protected_z3_tokens = 0
        for cost in reversed(turn_costs):
            if protected_floor_count >= max(1, eff_min_wm):
                break
            if protected_z3_tokens + cost <= guaranteed_z3_budget:
                protected_floor_count += 1
                protected_z3_tokens += cost
            else:
                break

        # If Zone 2 exceeds its share cap while total prompt exceeds budget, cascade Zone 2 LOD first
        if (
            active_chunks
            and zone2_tokens > z2_share_cap
            and (base_tokens + zone2_tokens + zone3_tokens) > input_budget
        ):
            zone2, lod_tiers = render_zone2_lod_episodic_summary(
                active_chunks,
                budget_tokens=z2_share_cap,
                lod_summary_chunks=eff_lod_chunks,
                lod_importance_bonus=eff_lod_bonus,
            )
            zone2_tokens = (
                estimate_messages_tokens([{"role": "system", "content": zone2}])
                if zone2
                else 0
            )

        # Step 1: Trim oldest Zone 3 turns ONLY down to protected_floor_count
        while (
            len(zone3_turn_entries) > protected_floor_count
            and (base_tokens + zone2_tokens + zone3_tokens) > input_budget
        ):
            zone3_turn_entries.pop(0)
            zone3_tokens -= turn_costs.pop(0)
            dropped_zone3 += 1

        # Step 2: If still over budget, cascade Zone 2 LOD (summary -> synopsis -> dropped)
        if active_chunks and (base_tokens + zone2_tokens + zone3_tokens) > input_budget:
            allowed_z2 = max(0, input_budget - base_tokens - zone3_tokens)
            zone2, lod_tiers = render_zone2_lod_episodic_summary(
                active_chunks,
                budget_tokens=allowed_z2,
                lod_summary_chunks=eff_lod_chunks,
                lod_importance_bonus=eff_lod_bonus,
            )
            zone2_tokens = (
                estimate_messages_tokens([{"role": "system", "content": zone2}])
                if zone2
                else 0
            )

        # Step 3: Last-resort trim below protected_floor_count only if Zone 2 is empty and budget is still exceeded
        while zone3_turn_entries and (base_tokens + zone2_tokens + zone3_tokens) > input_budget:
            zone3_turn_entries.pop(0)
            zone3_tokens -= turn_costs.pop(0)
            dropped_zone3 += 1
            trimmed_below_min_wm = True

        # Also flag trimmed_below_min_wm if we had enough turns to meet eff_min_wm but ended up below it due to budget
        if (
            total_zone3_available >= max(1, eff_min_wm)
            and len(zone3_turn_entries) < max(1, eff_min_wm)
            and dropped_zone3 > 0
        ):
            trimmed_below_min_wm = True

        dropped_zone2 = sum(1 for t in lod_tiers.values() if t == "dropped")
        downgraded_zone2 = sum(
            1
            for cid, init_tier in initial_lod_tiers.items()
            if init_tier == "summary" and lod_tiers.get(cid) == "synopsis"
        )

        if dropped_zone3 or dropped_zone2:
            logger.warning(
                "Actor prompt exceeded context budget (%d ctx - %d output - %d margin = %d input tok); "
                "trimmed %d oldest Zone 3 turn(s) and dropped %d oldest Zone 2 chunk(s) via LOD cascade to protect Zone 1.",
                max_context_tokens,
                max(0, int(reserved_output_tokens)),
                _PROMPT_SAFETY_MARGIN_TOKENS,
                input_budget,
                dropped_zone3,
                dropped_zone2,
            )
        if (base_tokens + zone2_tokens) > input_budget:
            base_exceeds_budget = True
            estimated_cropped_tokens = max(0, (base_tokens + zone2_tokens) - input_budget)
            logger.warning(
                "Zone 1 + Zone 4 alone (~%d tok) exceed Actor input budget (%d tok); "
                "increase Actor context_size or switch to Fast & Concise preset.",
                base_tokens + zone2_tokens,
                input_budget,
            )

    report = Phase4BudgetReport(
        context_ceiling=int(max_context_tokens) if max_context_tokens and max_context_tokens > 0 else None,
        reserved_output_tokens=max(0, int(reserved_output_tokens)),
        safety_margin_tokens=_PROMPT_SAFETY_MARGIN_TOKENS,
        input_budget=input_budget,
        zone1_tokens=zone1_tokens,
        zone2_tokens=zone2_tokens,
        zone3_tokens=zone3_tokens,
        zone4_tokens=zone4_tokens,
        total_zone3_turns_available=total_zone3_available,
        dropped_zone3_turns=dropped_zone3,
        trimmed_below_min_wm=trimmed_below_min_wm,
        total_zone2_chunks_available=total_zone2_available,
        downgraded_zone2_chunks=downgraded_zone2,
        dropped_zone2_chunks=dropped_zone2,
        base_exceeds_budget=base_exceeds_budget,
        estimated_cropped_tokens=estimated_cropped_tokens,
    )
    if budget_report_out is not None:
        budget_report_out.append(report)
    collector = active_turn_telemetry.get()
    if collector is not None:
        collector.set_phase4_budget(report)

    messages: list[dict[str, str]] = [zone1_msg]
    if zone2:
        messages.append({"role": "system", "content": zone2})
    for entry in zone3_turn_entries:
        messages.extend(entry)
    messages.append(zone4_msg)
    return messages
