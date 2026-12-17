"""Phase 2 & Zone 4 threshold visitor cues, isolated RAG recall, and door-outcome rendering."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.engine.affective_engine import (
    compute_provisional_cognition_preview,
    describe_edge_stance,
    describe_trust_tier,
    ensure_snapshot_care_state,
)
from app.engine.context.item_directives import format_zone4_speaker_item_directives_block
from app.engine.context.lore_scope import (
    did_character_witness_chunk,
    did_character_witness_turn,
    did_character_witness_turn_physically,
    get_character_working_window,
)
from app.engine.context.remote_comms import (
    extract_remote_whisper_queries,
    format_remote_location_label,
    project_remote_character_states,
)
from app.engine.context.zone2_episodic import elevate_compacted_episode_turns
from app.engine.movement import collect_waiting_threshold_visitors
from app.engine.spatial_access import resolve_actor_edge_access
from app.schemas.character import (
    CharacterJoinMetadata,
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
)
from app.schemas.party import PartyRecord
from app.schemas.persona import PersonaRecord
from app.schemas.spatial_links import DoorDecision
from app.schemas.turn import (
    EpisodicChunkRecord,
    PreTurnAnalysis,
    RecalledMemoryItem,
    SYNTHETIC_WAYPOINT_ACTORS,
    TurnNodeRecord,
)
from app.schemas.world import (
    LocationEdge,
    LocationNode,
    NeighborLocationView,
    WorldRecord,
    is_edge_revealed,
    resolve_revealed_edge_pairs,
)


def format_threshold_visitors_cue(
    *,
    world: WorldRecord | None,
    active_location: LocationNode,
    neighbors: Sequence[NeighborLocationView],
    parties: Sequence[PartyRecord] | None,
    character_states: Mapping[str, CharacterStateSnapshot] | None,
    character_name_map: Mapping[str, str],
    extra_notes: Sequence[str] = (),
    revealed_edge_ids: Sequence[str] | set[str] | None = None,
    unlock_lore: bool = False,
) -> str:
    """Render persistent Zone 4 <threshold_visitors> cue while units wait outside active_location."""
    loc_names = {loc.id: loc.name for loc in world.locations} if world is not None else {}
    loc_names.setdefault(active_location.id, active_location.name)
    visible_nb_ids = {nb.destination.id for nb in neighbors}
    if world is not None:
        rev_ids = set(revealed_edge_ids or ())
        rev_pairs = resolve_revealed_edge_pairs(world.edges, rev_ids)
        for edge in world.edges:
            if edge.to_location_id != active_location.id:
                continue
            if not edge.is_secret or unlock_lore or is_edge_revealed(
                edge.id, edge.from_location_id, edge.to_location_id, rev_ids, rev_pairs
            ):
                visible_nb_ids.add(edge.from_location_id)
    visitors = collect_waiting_threshold_visitors(
        parties=parties,
        character_states=character_states,
        character_names=character_name_map,
        location_names=loc_names,
        active_location_id=active_location.id,
        visible_neighbor_ids=visible_nb_ids,
    )
    extra_clean = [n.strip() for n in extra_notes if n and n.strip()]
    if not visitors and not extra_clean:
        return ""

    lines: list[str] = ["<threshold_visitors>"]
    for vis in visitors:
        purpose_str = f"; {vis.purpose}" if vis.purpose else ""
        lines.append(
            f"    - {vis.unit_name} (outside in {vis.staging_location_name}{purpose_str})"
        )
    for note in extra_clean:
        lines.append(f"    - Notice: {note}")
    lines.append(
        "    DIRECTIVE: These visitors are right outside the locked door. "
        "You may talk through the door, let them inside (one-time admission while keeping the door locked), "
        "or unlock the door."
    )
    lines.append("  </threshold_visitors>")
    return "\n".join(lines)


def _clamp_door_decision_with_capability(
    decision: DoorDecision | None,
    can_open: bool,
) -> DoorDecision | None:
    if decision is None:
        return None
    if not can_open and decision in ("admit_once", "unlock_door", "step_out"):
        return "talk_through_door"
    return decision


def can_npc_open_threshold_edge(
    *,
    npc_location_id: str,
    player_location_id: str,
    npc_state: CharacterStateSnapshot | None,
    edges: Sequence[LocationEdge],
    edge_block_overrides: Mapping[str, bool] | None,
) -> bool:
    """Evaluate reverse-edge access `(npc_location_id -> player_location_id)` for an occupant NPC."""
    if not npc_location_id or not player_location_id or npc_location_id == player_location_id:
        return True
    matching = [
        e
        for e in edges
        if e.from_location_id == npc_location_id and e.to_location_id == player_location_id
    ]
    if not matching:
        return False
    npc_items = (
        [*npc_state.equipped, *npc_state.inventory] if npc_state is not None else []
    )
    npc_bypass = (
        list(npc_state.movement_plan.bypass_blocked_links)
        if npc_state is not None and npc_state.movement_plan is not None
        else []
    )
    for edge in matching:
        res = resolve_actor_edge_access(
            npc_location_id,
            player_location_id,
            base_is_blocked=edge.is_blocked,
            edge_block_overrides=edge_block_overrides,
            actor_items=npc_items,
            actor_bypass_links=npc_bypass,
        )
        if res.traversable:
            return True
    return False


def _summarize_threshold_outcome_directive(
    *,
    threshold_characters: Sequence[CharacterRecord],
    established_cognitions: Mapping[str, CognitionBlock] | None,
    capability_by_id: Mapping[str, bool],
    target_loc_name: str,
) -> str:
    decisions: list[tuple[str, DoorDecision]] = []
    for ch in threshold_characters:
        cog = (established_cognitions or {}).get(ch.id)
        if cog is None or cog.skipped:
            continue
        eff = _clamp_door_decision_with_capability(
            cog.door_decision, capability_by_id.get(ch.id, True)
        )
        if eff is not None:
            decisions.append((ch.name, eff))

    if not decisions:
        return (
            "THRESHOLD DIRECTIVE: Depict the interaction across the locked barrier accurately "
            "without teleporting characters through locked doors or leaking unspoken private thoughts."
        )

    unlocked_by = [n for n, d in decisions if d == "unlock_door"]
    admitted_by = [n for n, d in decisions if d == "admit_once"]
    stepped_out = [n for n, d in decisions if d == "step_out"]
    talked = [n for n, d in decisions if d == "talk_through_door"]
    silent = [n for n, d in decisions if d == "ignore_silent"]

    parts: list[str] = []
    if unlocked_by:
        parts.append(
            f"{', '.join(unlocked_by)} unlocks/unbolts the door to {target_loc_name} so the scene can proceed across the opened threshold."
        )
    elif admitted_by:
        parts.append(
            f"{', '.join(admitted_by)} opens the door and admits the player inside {target_loc_name} (door closes/remains locked behind them)."
        )
    if stepped_out:
        parts.append(
            f"{', '.join(stepped_out)} steps out through the door to meet the player while keeping the room locked behind them."
        )
    if talked and not unlocked_by and not admitted_by:
        parts.append(f"{', '.join(talked)} responds verbally through the closed door without unlocking.")
    if silent:
        if len(silent) == len(decisions):
            parts.append(
                "ALL occupants chose ignore_silent: portray dead silence / no answer from behind the door. "
                "Do NOT expose their inner thoughts, presence, or hidden reactions in public prose."
            )
        else:
            parts.append(
                f"{', '.join(silent)} remains silent and unseen—do NOT reveal their unspoken thoughts or presence in prose."
            )
    return "THRESHOLD DIRECTIVE: " + " ".join(parts)


async def recall_memories_for_threshold_targets(
    *,
    repo: Any,
    world: WorldRecord,
    campaign_id: str,
    branch_turns: list[TurnNodeRecord],
    episodic_chunks: list[EpisodicChunkRecord],
    threshold_characters: Sequence[CharacterRecord],
    decomposed: Any,
    user_message: str,
    all_character_states: dict[str, CharacterStateSnapshot],
    character_name_map: Mapping[str, str],
    pre_turn: PreTurnAnalysis,
    valid_branch_turn_ids: set[str],
    episodic_chunk_spans: Mapping[str, tuple[int, int]],
    turn_depth_by_id: Mapping[str, int],
    working_memory_turns: int | None,
    rag_top_k: int,
    elevate_user_chars: int,
    elevate_prose_chars: int,
) -> dict[str, list[RecalledMemoryItem]]:
    """Run epistemically isolated vector recall per threshold participant."""
    if not threshold_characters:
        return {}
    results: dict[str, list[RecalledMemoryItem]] = {}
    fallback_queries = list(pre_turn.memory_search_queries)
    if user_message and user_message.strip():
        fallback_queries.append(user_message.strip()[:300])

    for tc in threshold_characters:
        rw = decomposed.whispers_by_character_id.get(tc.id) if decomposed else None
        t_queries, t_entities = extract_remote_whisper_queries(
            rw, known_entities=pre_turn.mentioned_entities
        )
        if not t_queries:
            t_queries = fallback_queries[:2]
            t_entities = list(pre_turn.mentioned_entities[:8])
        if not t_queries:
            results[tc.id] = []
            continue
        tc_state = all_character_states.get(tc.id)
        tc_join: CharacterJoinMetadata | None = tc_state.join_meta if tc_state is not None else None
        tc_loc_id = tc_state.current_location_id if tc_state is not None else None
        physical_witnessed_ids = {
            t.id
            for t in branch_turns
            if did_character_witness_turn_physically(t, tc.id, tc_join)
        }
        wm_excluded_ids = {
            t.id
            for t in get_character_working_window(
                branch_turns,
                episodic_chunks,
                character_id=tc.id,
                is_narrator=False,
                working_memory_turns=working_memory_turns,
                join_meta=tc_join,
            )
        }
        recalled = await repo.vector_store.search_memories(
            queries=t_queries,
            mentioned_entities=t_entities,
            world_id=world.id,
            character_id=tc.id,
            campaign_id=campaign_id,
            valid_branch_turn_ids=valid_branch_turn_ids,
            exclude_location_id=tc_loc_id,
            character_present_turn_ids=physical_witnessed_ids,
            exclude_turn_ids=wm_excluded_ids,
            episodic_chunk_spans=episodic_chunk_spans,
            turn_depth_by_id=turn_depth_by_id,
            use_dynamic_max=True,
            top_k=rag_top_k,
        )
        results[tc.id] = elevate_compacted_episode_turns(
            recalled_items=recalled,
            episodic_chunks=episodic_chunks,
            branch_turns=branch_turns,
            queries=t_queries,
            mentioned_entities=t_entities,
            target_character_id=tc.id,
            present_characters=[tc],
            character_name_map=character_name_map,
            working_memory_turns=working_memory_turns,
            is_narrator=False,
            max_user_chars=elevate_user_chars,
            max_prose_chars=elevate_prose_chars,
            join_meta=tc_join,
        )
    return results


def project_threshold_states(
    *,
    branch_turns: list[TurnNodeRecord],
    threshold_characters: Sequence[CharacterRecord],
    fallback_location_id: str,
    target_elapsed_minutes: int,
) -> dict[str, CharacterStateSnapshot]:
    """Resolve and project CARE snapshots for threshold-engaged participants."""
    return project_remote_character_states(
        branch_turns=branch_turns,
        remote_characters=threshold_characters,
        fallback_location_id=fallback_location_id,
        target_elapsed_minutes=target_elapsed_minutes,
    )


def _format_threshold_participant_entry(
    *,
    tc: CharacterRecord,
    tc_state: CharacterStateSnapshot | None,
    tc_cog: CognitionBlock | None,
    active_location_id: str,
    eff_target_id: str | None,
    active_parties: Sequence[PartyRecord] | None,
    world: WorldRecord | None,
    edges: Sequence[LocationEdge],
    overrides: Mapping[str, bool],
    world_snapshot: Any,
    pre_turn: PreTurnAnalysis,
    player_label: str,
    primary_target_id: str | None = None,
    include_item_directives: bool = True,
) -> tuple[str, bool]:
    eff_primary = (primary_target_id or "").strip() or "user"
    tc_loc_id = tc_state.current_location_id if tc_state is not None else (eff_target_id or active_location_id)
    loc_label = format_remote_location_label(tc.id, tc_state, active_parties, world)
    can_open = can_npc_open_threshold_edge(
        npc_location_id=tc_loc_id,
        player_location_id=active_location_id,
        npc_state=tc_state,
        edges=edges,
        edge_block_overrides=overrides,
    )
    care_line = ""
    if tc_state is not None:
        tc_care = ensure_snapshot_care_state(
            tc_state, tc.baseline_psyche, elapsed_minutes=world_snapshot.campaign_elapsed_minutes,
            primary_target_id=eff_primary,
        )
        if tc_cog is not None and not tc_cog.skipped:
            tc_roll = pre_turn.character_rolls.get(tc.id)
            tc_care = compute_provisional_cognition_preview(
                tc_care, tc_cog.to_feeling_impulse(),
                roll_outcome=tc_roll.outcome_tier if tc_roll else None,
                composure_resilience=tc.baseline_psyche.temperament.composure_resilience,
            )
        p_edge = tc_care.relations.get(eff_primary) or tc_care.relations.get("user")
        stance_str = (
            f" | Stance toward {player_label}: {describe_edge_stance(p_edge)} "
            f"(Trust: {describe_trust_tier(p_edge.trust)})"
            if p_edge is not None
            else ""
        )
        care_line = f"      Affective Demeanor: {tc_care.outward_demeanor}{stance_str}\n"

    cog_block = ""
    if tc_cog is not None and not tc_cog.skipped:
        eff_dec = _clamp_door_decision_with_capability(tc_cog.door_decision, can_open)
        dec_attr = f' door_decision="{eff_dec}"' if eff_dec else ""
        if eff_dec == "ignore_silent":
            cog_block = (
                f"      <threshold_cognition{dec_attr}>\n"
                "        (Character chose to stay completely silent—do NOT expose their thoughts or presence in prose.)\n"
                "      </threshold_cognition>\n"
            )
        else:
            cog_block = (
                f"      <threshold_cognition{dec_attr}>\n"
                f"        <feeling>{tc_cog.feeling}</feeling>\n"
                f"        <want>{tc_cog.want}</want>\n"
                f"        <plan>\n{tc_cog.plan}\n        </plan>\n"
                "      </threshold_cognition>\n"
            )

    dir_block = (
        format_zone4_speaker_item_directives_block(
            tc_state.equipped if tc_state is not None else tc.equipped,
            tc_state.inventory if tc_state is not None else tc.inventory,
            character_id=tc.id, primary_target_id=eff_primary, indent="      ",
        )
        if include_item_directives
        else ""
    )
    cap_label = "can_open_from_inside" if can_open else "locked_in_cannot_open"
    entry = (
        f'    <threshold_participant character="{tc.name}" character_id="{tc.id}" location="{loc_label}" access="{cap_label}">\n'
        f"      Tagline: {tc.tagline}\n"
        f"{care_line}"
        f"{dir_block}"
        f"{cog_block}"
        "    </threshold_participant>"
    )
    return entry, can_open


def select_zone3_working_window(
    *,
    branch_turns: list[TurnNodeRecord],
    episodic_chunks: list[EpisodicChunkRecord],
    present_characters: list[CharacterRecord] | None,
    zone_pov_char: CharacterRecord | None,
    character: CharacterRecord | None,
    is_narrator: bool,
    eff_is_solo: bool,
    narrative_voice: str | None,
    working_memory_turns: int | None,
    default_working_memory_turns: int,
) -> tuple[list[CharacterRecord], dict[str, CharacterJoinMetadata], list[TurnNodeRecord]]:
    """Select witnessed Zone 3 working-window turns for the active cast."""
    leaf_turn = branch_turns[-1]
    cast_for_meta = present_characters or ([zone_pov_char] if zone_pov_char is not None else [])
    join_metas = {
        c.id: leaf_turn.character_states[c.id].join_meta
        for c in cast_for_meta
        if c.id in leaf_turn.character_states and leaf_turn.character_states[c.id].join_meta is not None
    }
    max_summarized_depth = max((c.end_turn_depth for c in episodic_chunks), default=-1)
    storyteller_cast = present_characters or ([character] if character is not None else [])
    unsummarized = [
        t
        for t in branch_turns
        if t.depth_index > max_summarized_depth
        and t.actor_id not in SYNTHETIC_WAYPOINT_ACTORS
        and (
            is_narrator
            or eff_is_solo
            or (
                any(did_character_witness_turn(t, c.id, join_metas.get(c.id)) for c in storyteller_cast)
                if narrative_voice == "storyteller"
                else (zone_pov_char is not None and did_character_witness_turn(t, zone_pov_char.id, join_metas.get(zone_pov_char.id)))
            )
        )
    ]
    wm_limit = working_memory_turns if working_memory_turns is not None else default_working_memory_turns
    return cast_for_meta, join_metas, unsummarized[-wm_limit:]


def build_zone4_threshold_block(
    *,
    world: WorldRecord | None,
    active_location: LocationNode,
    neighbors: Sequence[NeighborLocationView],
    world_snapshot: Any,
    all_character_states: Mapping[str, CharacterStateSnapshot] | None,
    character_name_map: Mapping[str, str],
    active_parties: Sequence[PartyRecord] | None,
    persona_snapshot: PersonaRecord | None,
    pre_turn: PreTurnAnalysis,
    established_cognitions: Mapping[str, CognitionBlock] | None,
    threshold_characters: Sequence[CharacterRecord] | None = None,
    threshold_target_location_id: str | None = None,
    threshold_empty_room: bool = False,
    wait_interruption_notes: Sequence[str] = (),
    visitors_cue_override: str | None = None,
    is_narrator: bool = False,
    primary_target_id: str | None = None,
    persona_character_id: str | None = None,
    player_label: str | None = None,
    include_item_directives: bool = True,
) -> str:
    """Render combined Zone 4 <threshold_visitors> and active <threshold_contact> blocks."""
    visitors_block = (
        visitors_cue_override
        if visitors_cue_override is not None
        else format_threshold_visitors_cue(
            world=world,
            active_location=active_location,
            neighbors=neighbors,
            parties=active_parties,
            character_states=all_character_states,
            character_name_map=character_name_map,
            extra_notes=wait_interruption_notes,
            revealed_edge_ids=world_snapshot.revealed_edge_ids,
        )
    )
    visitors_section = f"\n  {visitors_block}" if visitors_block else ""

    if is_narrator:
        return visitors_section

    loc_names = {loc.id: loc.name for loc in world.locations} if world is not None else {}
    loc_names.setdefault(active_location.id, active_location.name)
    nb_by_dest = {nb.destination.id: nb for nb in neighbors}
    eff_target_id = threshold_target_location_id or pre_turn.threshold_target_location_id

    if threshold_empty_room and eff_target_id:
        tgt_name = loc_names.get(eff_target_id, eff_target_id)
        nb = nb_by_dest.get(eff_target_id)
        obs_str = ", ".join(nb.obstacles) if (nb and nb.obstacles) else "Locked Barrier"
        contact_section = (
            f'\n  <threshold_contact target_location="{tgt_name}" obstacles="{obs_str}">\n'
            f"    Status: EMPTY — Nobody is currently inside {tgt_name} to answer.\n"
            "    THRESHOLD DIRECTIVE: Narrate knocking/calling at the barrier and receiving no answer from the empty room.\n"
            "  </threshold_contact>"
        )
        return visitors_section + contact_section

    t_chars = list(threshold_characters or ())
    if not t_chars:
        return visitors_section

    eff_player_label = (
        player_label.strip()
        if player_label and player_label.strip()
        else (
            persona_snapshot.name.strip()
            if persona_snapshot and persona_snapshot.name and persona_snapshot.name.strip()
            else "Player"
        )
    )
    edges = world.edges if world is not None else ()
    overrides = getattr(world_snapshot, "edge_block_overrides", None) or {}
    capability_by_id: dict[str, bool] = {}
    entries: list[str] = []

    for tc in t_chars:
        entry, can_open = _format_threshold_participant_entry(
            tc=tc,
            tc_state=(all_character_states or {}).get(tc.id),
            tc_cog=(established_cognitions or {}).get(tc.id),
            active_location_id=active_location.id,
            eff_target_id=eff_target_id,
            active_parties=active_parties,
            world=world,
            edges=edges,
            overrides=overrides,
            world_snapshot=world_snapshot,
            pre_turn=pre_turn,
            player_label=eff_player_label,
            primary_target_id=primary_target_id,
            include_item_directives=include_item_directives and not is_narrator,
        )
        capability_by_id[tc.id] = can_open
        entries.append(entry)

    tgt_id_eff = eff_target_id or ""
    tgt_name = loc_names.get(tgt_id_eff, tgt_id_eff or "adjacent locked room")
    nb = nb_by_dest.get(tgt_id_eff)
    obs_str = ", ".join(nb.obstacles) if (nb and nb.obstacles) else "Locked Barrier"
    directive = _summarize_threshold_outcome_directive(
        threshold_characters=t_chars,
        established_cognitions=established_cognitions,
        capability_by_id=capability_by_id,
        target_loc_name=tgt_name,
    )
    contact_section = (
        f'\n  <threshold_contact target_location="{tgt_name}" obstacles="{obs_str}">\n'
        + "\n".join(entries)
        + f"\n    {directive}\n"
        "  </threshold_contact>"
    )
    return visitors_section + contact_section


async def resolve_phase2_threshold_context(
    *,
    repo: Any,
    world: WorldRecord,
    campaign_id: str,
    branch_turns: list[TurnNodeRecord],
    episodic_chunks: list[EpisodicChunkRecord],
    active_location: LocationNode,
    neighbors: Sequence[NeighborLocationView],
    present_characters: list[CharacterRecord],
    threshold_characters: Sequence[CharacterRecord] | None,
    decomposed: Any,
    user_message: str,
    all_character_states: dict[str, CharacterStateSnapshot],
    character_name_map: Mapping[str, str],
    pre_turn: PreTurnAnalysis,
    valid_branch_turn_ids: set[str],
    episodic_chunk_spans: Mapping[str, tuple[int, int]],
    turn_depth_by_id: Mapping[str, int],
    join_metas: Mapping[str, CharacterJoinMetadata],
    per_char_items: dict[str, list[RecalledMemoryItem]],
    working_memory_turns: int | None,
    rag_top_k: int,
    recall_budget_prose_tokens: int | None,
    is_narrator: bool,
    wait_interruption_notes: Sequence[str] = (),
) -> tuple[list[CharacterRecord], str]:
    """Project states, run isolated RAG recall for threshold characters, and build visitors cue."""
    leaf_turn = branch_turns[-1]
    t_chars = list(threshold_characters or ())
    if t_chars and not is_narrator:
        all_character_states.update(
            project_threshold_states(
                branch_turns=branch_turns,
                threshold_characters=t_chars,
                fallback_location_id=active_location.id,
                target_elapsed_minutes=leaf_turn.world_snapshot.campaign_elapsed_minutes,
            )
        )
        eff_prose_budget = recall_budget_prose_tokens or 800
        elevate_u = 300 if eff_prose_budget >= 800 else 160
        elevate_p = 800 if eff_prose_budget >= 800 else 340
        t_recalled = await recall_memories_for_threshold_targets(
            repo=repo,
            world=world,
            campaign_id=campaign_id,
            branch_turns=branch_turns,
            episodic_chunks=episodic_chunks,
            threshold_characters=t_chars,
            decomposed=decomposed,
            user_message=user_message,
            all_character_states=all_character_states,
            character_name_map=character_name_map,
            pre_turn=pre_turn,
            valid_branch_turn_ids=valid_branch_turn_ids,
            episodic_chunk_spans=episodic_chunk_spans,
            turn_depth_by_id=turn_depth_by_id,
            working_memory_turns=working_memory_turns,
            rag_top_k=rag_top_k,
            elevate_user_chars=elevate_u,
            elevate_prose_chars=elevate_p,
        )
        for tcid, titems in t_recalled.items():
            per_char_items[tcid] = titems

    visitors_cue = format_threshold_visitors_cue(
        world=world,
        active_location=active_location,
        neighbors=neighbors,
        parties=leaf_turn.world_snapshot.parties,
        character_states=leaf_turn.character_states,
        character_name_map=character_name_map,
        extra_notes=wait_interruption_notes,
        revealed_edge_ids=leaf_turn.world_snapshot.revealed_edge_ids,
    )
    return t_chars, visitors_cue


def format_search_and_background_blocks(
    *,
    is_search_action: bool,
    dormant_bundled_characters: Sequence[CharacterRecord] | None,
    prose_guidance: str | None = None,
    sanitize_prose_guidance_fn: Any = None,
) -> tuple[str, str, str]:
    """Build Zone 4 search directive, background locals, and prose guidance blocks."""
    search_directive_block = ""
    if is_search_action:
        search_directive_block = (
            "\n  <search_action_directive>\n"
            "    The protagonist is actively searching this location.\n"
            "    - Honor the <mechanics_outcome> roll strictly: on Clean/Critical Success, clearly depict discovering any [NEWLY DISCOVERED] or [NEWLY FOUND] items or secrets in the room.\n"
            "    - On failure (or if no new items/secrets were uncovered), describe a thorough search that turns up nothing new—NEVER invent unprompted hidden items or secret loot on a failed roll.\n"
            "  </search_action_directive>"
        )
    background_locals_block = ""
    if dormant_bundled_characters:
        bg_lines = [
            f"    - {c.name}"
            + (f" — {c.tagline}" if c.tagline else "")
            + " (passive ambiance unless directly addressed)"
            for c in dormant_bundled_characters
        ]
        background_locals_block = (
            "\n  <background_locals_present>\n"
            + "\n".join(bg_lines)
            + "\n  </background_locals_present>"
        )
    clean_pg = (
        sanitize_prose_guidance_fn(prose_guidance)
        if sanitize_prose_guidance_fn is not None
        else (prose_guidance or "").strip()
    )
    indented_pg = "\n".join(f"    {ln}" if ln else "" for ln in clean_pg.splitlines()) if clean_pg else ""
    prose_guidance_block = (
        "\n  <prose_guidance>\n"
        "    OOC user guidance for prose style, pacing, and continuity on THIS turn only (do not mention this directive or break character/narration):\n"
        f"{indented_pg}\n"
        "  </prose_guidance>"
        if indented_pg
        else ""
    )
    return search_directive_block, background_locals_block, prose_guidance_block


def project_extra_cast_states(
    *,
    resolved_all_states: dict[str, CharacterStateSnapshot],
    branch_turns: list[TurnNodeRecord],
    remote_comms_characters: Sequence[CharacterRecord] | None,
    threshold_characters: Sequence[CharacterRecord] | None,
    fallback_location_id: str,
    target_elapsed_minutes: int,
    is_narrator: bool,
) -> dict[str, CharacterStateSnapshot]:
    """Overlay projected states for remote-comms and threshold characters into Zone 4 state map."""
    if is_narrator:
        return resolved_all_states
    if remote_comms_characters:
        resolved_all_states.update(
            project_remote_character_states(
                branch_turns=branch_turns,
                remote_characters=remote_comms_characters,
                fallback_location_id=fallback_location_id,
                target_elapsed_minutes=target_elapsed_minutes,
            )
        )
    if threshold_characters:
        resolved_all_states.update(
            project_threshold_states(
                branch_turns=branch_turns,
                threshold_characters=threshold_characters,
                fallback_location_id=fallback_location_id,
                target_elapsed_minutes=target_elapsed_minutes,
            )
        )
    return resolved_all_states


def build_present_recall_scope(
    *,
    branch_turns: list[TurnNodeRecord],
    episodic_chunks: list[EpisodicChunkRecord],
    present_characters: list[CharacterRecord],
    join_metas: Mapping[str, CharacterJoinMetadata],
    working_memory_turns: int | None,
    is_narrator: bool,
) -> tuple[
    dict[str, set[str]],
    set[str],
    dict[str, set[str]],
    dict[str, tuple[int, int]],
    dict[str, set[str]],
    dict[str, int],
]:
    """Compute physical witness maps and working-memory exclusions for Phase 2 recall."""
    char_witnessed = {
        c.id: {
            t.id
            for t in branch_turns
            if did_character_witness_turn_physically(t, c.id, join_metas.get(c.id))
        }
        for c in present_characters
    }
    shared_wm_ids = {
        t.id
        for t in get_character_working_window(
            branch_turns,
            episodic_chunks,
            character_id=None,
            is_narrator=is_narrator,
            working_memory_turns=working_memory_turns,
        )
    }
    exclude_by_char = {
        c.id: {
            t.id
            for t in get_character_working_window(
                branch_turns,
                episodic_chunks,
                character_id=c.id,
                is_narrator=is_narrator,
                working_memory_turns=working_memory_turns,
                join_meta=join_metas.get(c.id),
            )
        }
        for c in present_characters
    }
    chunk_spans = {ec.id: (ec.start_turn_depth, ec.end_turn_depth) for ec in episodic_chunks}
    chunk_witnesses = {
        ec.id: {
            c.id
            for c in present_characters
            if did_character_witness_chunk(ec, c.id, branch_turns, join_metas.get(c.id))
        }
        for ec in episodic_chunks
    }
    depth_by_id = {t.id: t.depth_index for t in branch_turns}
    return char_witnessed, shared_wm_ids, exclude_by_char, chunk_spans, chunk_witnesses, depth_by_id
