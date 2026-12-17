"""Phase 2 remote_comms resolution, isolated recall, transit grounding, and Zone 4 rendering."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.config import settings
from app.engine.affective_engine import (
    compute_provisional_cognition_preview,
    describe_edge_stance,
    describe_trust_tier,
    ensure_snapshot_care_state,
)
from app.engine.context.item_directives import format_zone4_speaker_item_directives_block
from app.engine.context.lore_scope import (
    did_character_witness_turn_physically,
    get_character_working_window,
)
from app.engine.context.prompt_blocks import format_turn_exchange_for_character  # noqa: F401
from app.engine.context.zone2_episodic import elevate_compacted_episode_turns
from app.engine.context.zone4_ephemeral import (
    _project_snapshot_to_elapsed,
    resolve_character_previous_state,
)
from app.engine.mentions import (
    CharacterWhisper,
    DecomposedUserMessage,
    MAX_REMOTE_COMMS_TARGETS_PER_TURN,
)
from app.engine.parties import find_member_party
from app.schemas.character import (
    CharacterJoinMetadata,
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
)
from app.schemas.party import MovementPlan, PartyRecord
from app.schemas.persona import PersonaRecord
from app.schemas.turn import (
    EpisodicChunkRecord,
    PreTurnAnalysis,
    RecalledMemoryItem,
    TurnNodeRecord,
)
from app.schemas.world import LocationNode, WorldRecord


def resolve_remote_comms_targets(
    decomposed: DecomposedUserMessage | None,
    participants: Sequence[CharacterRecord],
    present_character_ids: set[str],
    *,
    max_targets: int = MAX_REMOTE_COMMS_TARGETS_PER_TURN,
) -> tuple[list[CharacterRecord], list[str]]:
    """Resolve capped unique off-site remote comms targets and overflow display names."""
    if decomposed is None or not decomposed.remote_whispers:
        return [], []
    participants_by_id = {
        c.id: c for c in participants if c.id and not c.id.startswith("__")
    }
    selected: list[CharacterRecord] = []
    overflow_names: list[str] = []
    seen_ids: set[str] = set()
    limit = max(0, int(max_targets))

    for rw in decomposed.remote_whispers:
        cid = rw.character_id
        if not cid or cid in present_character_ids or cid in seen_ids:
            continue
        char = participants_by_id.get(cid)
        if char is None:
            continue
        seen_ids.add(cid)
        if len(selected) < limit:
            selected.append(char)
        else:
            overflow_names.append(char.name)
    return selected, overflow_names


def _resolve_active_movement_plan(
    char_id: str,
    char_state: CharacterStateSnapshot | None,
    active_parties: Sequence[PartyRecord] | None,
) -> MovementPlan | None:
    party = find_member_party(active_parties or (), char_id)
    if party is not None and party.movement_plan is not None:
        return party.movement_plan
    if char_state is not None and char_state.movement_plan is not None:
        return char_state.movement_plan
    return None


def format_remote_location_label(
    char_id: str,
    char_state: CharacterStateSnapshot | None,
    active_parties: Sequence[PartyRecord] | None,
    world: WorldRecord | None,
    *,
    fallback_location: LocationNode | None = None,
) -> str:
    """Resolve an off-site character's current location or in-transit leg description."""
    loc_names = {loc.id: loc.name for loc in world.locations} if world is not None else {}
    if fallback_location is not None:
        loc_names.setdefault(fallback_location.id, fallback_location.name)

    plan = _resolve_active_movement_plan(char_id, char_state, active_parties)
    if plan is not None and plan.in_transit:
        if len(plan.waypoints) >= 2:
            origin_name = loc_names.get(plan.waypoints[0], plan.waypoints[0])
            dest_name = loc_names.get(plan.waypoints[1], plan.waypoints[1])
            return f"En route from {origin_name} to {dest_name}"
        if char_state is not None and char_state.current_location_id in loc_names:
            return f"En route (departed {loc_names[char_state.current_location_id]})"
        return "En route between locations"

    if char_state is not None and char_state.current_location_id in loc_names:
        return loc_names[char_state.current_location_id]
    party = find_member_party(active_parties or (), char_id)
    if party is not None and party.location_id in loc_names:
        return loc_names[party.location_id]
    return "Off-site"


def extract_remote_whisper_queries(
    whisper: CharacterWhisper | None,
    known_entities: Sequence[str] = (),
) -> tuple[list[str], list[str]]:
    """Extract RAG search queries and entities strictly from a remote character's own whisper lines."""
    if whisper is None:
        return [], []
    raw_block = "\n".join(line.strip() for line in whisper.raw_lines if line and line.strip()).strip()
    if not raw_block:
        return [], []
    raw_lower = raw_block.lower()
    scoped_entities = [
        ent
        for ent in known_entities
        if ent and ent.strip() and ent.strip().lower() in raw_lower
    ][:8]
    queries = [raw_block[:400]]
    if scoped_entities:
        queries.append(" ".join(scoped_entities))
    return queries, scoped_entities


_did_character_witness_turn_physically = did_character_witness_turn_physically


async def recall_memories_for_remote_targets(
    *,
    repo: Any,
    world: WorldRecord,
    campaign_id: str,
    branch_turns: list[TurnNodeRecord],
    episodic_chunks: list[EpisodicChunkRecord],
    remote_characters: Sequence[CharacterRecord],
    decomposed: DecomposedUserMessage | None,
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
    """Run isolated per-target vector recall strictly scoped to each remote whisper."""
    if not remote_characters or decomposed is None:
        return {}
    results: dict[str, list[RecalledMemoryItem]] = {}
    for rc in remote_characters:
        rw = decomposed.whispers_by_character_id.get(rc.id)
        rem_queries, rem_entities = extract_remote_whisper_queries(
            rw, known_entities=pre_turn.mentioned_entities
        )
        if not rem_queries:
            results[rc.id] = []
            continue
        rc_state = all_character_states.get(rc.id)
        rc_join = rc_state.join_meta if rc_state is not None else None
        rem_loc_id = rc_state.current_location_id if rc_state is not None else None
        physical_witnessed_ids = {
            t.id
            for t in branch_turns
            if _did_character_witness_turn_physically(t, rc.id, rc_join)
        }
        wm_excluded_ids = {
            t.id
            for t in get_character_working_window(
                branch_turns,
                episodic_chunks,
                character_id=rc.id,
                is_narrator=False,
                working_memory_turns=working_memory_turns,
                join_meta=rc_join,
            )
        }
        recalled = await repo.vector_store.search_memories(
            queries=rem_queries,
            mentioned_entities=rem_entities,
            world_id=world.id,
            character_id=rc.id,
            campaign_id=campaign_id,
            valid_branch_turn_ids=valid_branch_turn_ids,
            exclude_location_id=rem_loc_id,
            character_present_turn_ids=physical_witnessed_ids,
            exclude_turn_ids=wm_excluded_ids,
            episodic_chunk_spans=episodic_chunk_spans,
            turn_depth_by_id=turn_depth_by_id,
            use_dynamic_max=True,
            top_k=rag_top_k,
        )
        results[rc.id] = elevate_compacted_episode_turns(
            recalled_items=recalled,
            episodic_chunks=episodic_chunks,
            branch_turns=branch_turns,
            queries=rem_queries,
            mentioned_entities=rem_entities,
            target_character_id=rc.id,
            present_characters=[rc],
            character_name_map=character_name_map,
            working_memory_turns=working_memory_turns,
            is_narrator=False,
            max_user_chars=elevate_user_chars,
            max_prose_chars=elevate_prose_chars,
            join_meta=rc_join,
        )
    return results


async def elevate_and_recall_remote_context(
    *,
    repo: Any,
    world: WorldRecord,
    campaign_id: str,
    branch_turns: list[TurnNodeRecord],
    episodic_chunks: list[EpisodicChunkRecord],
    present_characters: list[CharacterRecord],
    remote_characters: Sequence[CharacterRecord],
    decomposed: DecomposedUserMessage | None,
    all_character_states: dict[str, CharacterStateSnapshot],
    character_name_map: Mapping[str, str],
    pre_turn: PreTurnAnalysis,
    valid_branch_turn_ids: set[str],
    episodic_chunk_spans: Mapping[str, tuple[int, int]],
    turn_depth_by_id: Mapping[str, int],
    join_metas: Mapping[str, CharacterJoinMetadata],
    shared_items: list[RecalledMemoryItem],
    per_char_items: dict[str, list[RecalledMemoryItem]],
    effective_queries: Sequence[str],
    recent_turn_texts: Sequence[str],
    working_memory_turns: int | None,
    rag_top_k: int,
    recall_budget_prose_tokens: int | None,
    is_narrator: bool,
) -> tuple[list[RecalledMemoryItem], dict[str, list[RecalledMemoryItem]]]:
    """Run Phase D episode turn elevation and isolated per-target remote vector recall."""
    eff_prose_budget = (
        recall_budget_prose_tokens
        if recall_budget_prose_tokens is not None
        else settings.memory_config.recall_budget_prose_tokens
    )
    elevate_user_chars = 300 if eff_prose_budget >= 800 else 160
    elevate_prose_chars = 800 if eff_prose_budget >= 800 else 340

    next_shared = elevate_compacted_episode_turns(
        recalled_items=shared_items,
        episodic_chunks=episodic_chunks,
        branch_turns=branch_turns,
        queries=effective_queries,
        mentioned_entities=pre_turn.mentioned_entities,
        recent_turn_texts=recent_turn_texts,
        target_character_id=None,
        present_characters=present_characters,
        character_name_map=character_name_map,
        working_memory_turns=working_memory_turns,
        is_narrator=is_narrator,
        max_user_chars=elevate_user_chars,
        max_prose_chars=elevate_prose_chars,
    )
    next_per_char = {
        cid: elevate_compacted_episode_turns(
            recalled_items=items,
            episodic_chunks=episodic_chunks,
            branch_turns=branch_turns,
            queries=effective_queries,
            mentioned_entities=pre_turn.mentioned_entities,
            recent_turn_texts=recent_turn_texts,
            target_character_id=cid,
            present_characters=present_characters,
            character_name_map=character_name_map,
            working_memory_turns=working_memory_turns,
            is_narrator=is_narrator,
            max_user_chars=elevate_user_chars,
            max_prose_chars=elevate_prose_chars,
            join_meta=join_metas.get(cid),
        )
        for cid, items in per_char_items.items()
    }
    if remote_characters and not is_narrator:
        remote_recalled = await recall_memories_for_remote_targets(
            repo=repo,
            world=world,
            campaign_id=campaign_id,
            branch_turns=branch_turns,
            episodic_chunks=episodic_chunks,
            remote_characters=remote_characters,
            decomposed=decomposed,
            all_character_states=all_character_states,
            character_name_map=character_name_map,
            pre_turn=pre_turn,
            valid_branch_turn_ids=valid_branch_turn_ids,
            episodic_chunk_spans=episodic_chunk_spans,
            turn_depth_by_id=turn_depth_by_id,
            working_memory_turns=working_memory_turns,
            rag_top_k=rag_top_k,
            elevate_user_chars=elevate_user_chars,
            elevate_prose_chars=elevate_prose_chars,
        )
        for rcid, ritems in remote_recalled.items():
            next_per_char[rcid] = ritems
    return next_shared, next_per_char


def project_remote_character_states(
    *,
    branch_turns: list[TurnNodeRecord],
    remote_characters: Sequence[CharacterRecord],
    fallback_location_id: str,
    target_elapsed_minutes: int,
) -> dict[str, CharacterStateSnapshot]:
    """Resolve and project CARE snapshots for off-site remote comms participants."""
    projected: dict[str, CharacterStateSnapshot] = {}
    for rc in remote_characters:
        prev_st = resolve_character_previous_state(
            branch_turns, rc, fallback_location_id
        )
        projected[rc.id] = _project_snapshot_to_elapsed(
            prev_st, rc, target_elapsed_minutes
        )
    return projected


def build_zone4_remote_comms_block(
    *,
    remote_characters: Sequence[CharacterRecord] | None,
    remote_comms_medium: str = "",
    all_character_states: Mapping[str, CharacterStateSnapshot] | None,
    established_cognitions: Mapping[str, CognitionBlock] | None,
    pre_turn: PreTurnAnalysis,
    persona_snapshot: PersonaRecord | None,
    active_parties: Sequence[PartyRecord] | None,
    world: WorldRecord | None,
    campaign_elapsed_minutes: int,
    primary_target_id: str | None = None,
    player_label: str | None = None,
    include_item_directives: bool = True,
) -> str:
    """Render compact Zone 4 <remote_comms_participants> cards preserving Zone 1 KV cache."""
    if not remote_characters:
        return ""
    eff_primary = (primary_target_id or "").strip() or "user"
    medium_clean = " ".join((remote_comms_medium or "").split()).strip()
    medium_attr = f' medium="{medium_clean}"' if medium_clean else ""
    eff_player_label = (
        player_label.strip()
        if player_label and player_label.strip()
        else (
            persona_snapshot.name.strip()
            if persona_snapshot and persona_snapshot.name and persona_snapshot.name.strip()
            else "Player"
        )
    )
    entries: list[str] = []
    for rc in remote_characters:
        rc_state = (all_character_states or {}).get(rc.id)
        loc_label = format_remote_location_label(
            rc.id, rc_state, active_parties, world
        )
        style_str = (
            f"Style: {', '.join(rc.communication_style)}"
            if rc.communication_style
            else ""
        )
        anchors = "; ".join(
            f"[{v.context}] {v.snippet}" for v in rc.voice_anchors[:2]
        )
        voice_parts = [p for p in (style_str, f"Voice: {anchors}" if anchors else "") if p]
        voice_line = f"      {' | '.join(voice_parts)}\n" if voice_parts else ""

        care_line = ""
        if rc_state is not None:
            rc_care = ensure_snapshot_care_state(
                rc_state,
                rc.baseline_psyche,
                elapsed_minutes=campaign_elapsed_minutes,
                primary_target_id=eff_primary,
            )
            rc_cog = (established_cognitions or {}).get(rc.id)
            if rc_cog is not None and not rc_cog.skipped:
                rc_roll = pre_turn.character_rolls.get(rc.id)
                rc_care = compute_provisional_cognition_preview(
                    rc_care,
                    rc_cog.to_feeling_impulse(),
                    roll_outcome=rc_roll.outcome_tier if rc_roll else None,
                    composure_resilience=rc.baseline_psyche.temperament.composure_resilience,
                )
            p_edge = rc_care.relations.get(eff_primary) or rc_care.relations.get("user")
            stance_str = (
                f" | Stance toward {eff_player_label}: {describe_edge_stance(p_edge)} "
                f"(Trust: {describe_trust_tier(p_edge.trust)})"
                if p_edge is not None
                else ""
            )
            care_line = f"      Affective Demeanor: {rc_care.outward_demeanor}{stance_str}\n"

        cog_block = ""
        rc_cog = (established_cognitions or {}).get(rc.id)
        if rc_cog is not None and not rc_cog.skipped:
            rc_roll = pre_turn.character_rolls.get(rc.id)
            eff_tier = rc_cog.roll_outcome_tier or (rc_roll.outcome_tier if rc_roll else None)
            roll_attr = f' roll_outcome="{eff_tier}"' if eff_tier else ""
            cog_block = (
                f"      <remote_cognition{roll_attr}>\n"
                f"        <feeling>{rc_cog.feeling}</feeling>\n"
                f"        <want>{rc_cog.want}</want>\n"
                f"        <plan>\n{rc_cog.plan}\n        </plan>\n"
                f"      </remote_cognition>\n"
            )

        dir_block = (
            format_zone4_speaker_item_directives_block(
                rc_state.equipped if rc_state is not None else rc.equipped,
                rc_state.inventory if rc_state is not None else rc.inventory,
                character_id=rc.id, primary_target_id=eff_primary, indent="      ",
            )
            if include_item_directives
            else ""
        )
        entries.append(
            f'    <remote_participant character="{rc.name}" character_id="{rc.id}" location="{loc_label}">\n'
            f"      Tagline: {rc.tagline}\n"
            f"{voice_line}"
            f"{care_line}"
            f"{dir_block}"
            f"{cog_block}"
            f"    </remote_participant>"
        )

    channel_desc = medium_clean or "remote comms"
    return (
        f"\n  <remote_comms_participants{medium_attr}>\n"
        + "\n".join(entries)
        + f"\n    CHANNEL DIRECTIVE: Depict these off-site characters strictly through the {channel_desc} channel "
        "(voice, audio, text, or transmission). Do NOT move them into the room, do NOT describe their physical surroundings "
        "or cross-cut scenes, and do NOT narrate their private unspoken thoughts.\n"
        "  </remote_comms_participants>"
    )
