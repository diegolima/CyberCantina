"""Phase 5 clerk Stage 5: memory extraction/compaction, Major Events, persistence, and vector indexing."""

from __future__ import annotations

import asyncio
import uuid

from app.config import settings
from app.db.turn_verbatim import build_turn_verbatim_index_specs
from app.engine.clerk.context import ClerkTurnContext
from app.engine.clerk.episodic import (
    compute_episodic_chunk_salience,
    compute_episodic_chunk_witnesses,
)
from app.engine.clerk.memories import (
    apply_extracted_character_memories,
    compact_character_memories,
)
from app.engine.movement import get_in_transit_character_ids
from app.engine.world_clock import extract_world_date_label
from app.schemas.character import CharacterJoinMetadata, CharacterRecord, MemoryShard
from app.schemas.persona import PersonaItemInstance, PersonaTurnStateSnapshot
from app.schemas.physical import (
    is_physical_state_established,
    normalize_physical_stance,
    resolve_post_turn_physical_state,
    sanitize_physical_context,
)
from app.schemas.turn import (
    EpisodicChunkRecord,
    ExtractedCharacterMemory,
    MajorEventRecord,
    PostTurnStateDelta,
    TurnNodeRecord,
)
from app.schemas.world import (
    normalize_and_validate_entity_tags,
    normalize_lore_event_timestamp,
    strip_legacy_major_event_date_prefix,
)
from app.schemas.character import normalize_item_key

_EPHEMERAL_COMPACTION_MIN_BATCH = 3
_EPHEMERAL_COMPACTION_FORCE_AGE_BUFFER = 20
_COMPACTED_SHARD_ACTIVE_CAP = 20
_COMPACTED_SHARD_TARGET_AFTER_CAP = 15


async def _run_and_apply_compaction_jobs(
    ctx: ClerkTurnContext,
    jobs: list[tuple[CharacterRecord, list[int], list[MemoryShard]]],
    modified_char_ids: set[str],
) -> None:
    if not jobs:
        return
    from app.schemas.character import merge_superseded_turn_ids

    if ctx.eff_dispatch == "parallel" and len(jobs) > 1:
        compacted_specs = await asyncio.gather(
            *(
                compact_character_memories(
                    aged_s,
                    ch,
                    profile=ctx.clerk_prof,
                    prompt_template=ctx.memory_compaction_prompt_template,
                )
                for ch, _idxs, aged_s in jobs
            )
        )
    else:
        compacted_specs = [
            await compact_character_memories(
                aged_s,
                ch,
                profile=ctx.clerk_prof,
                prompt_template=ctx.memory_compaction_prompt_template,
            )
            for ch, _idxs, aged_s in jobs
        ]

    for (ch, aged_indices, _aged_shards), compacted_spec in zip(
        jobs, compacted_specs, strict=True
    ):
        char_shards = ctx.raw_shards_by_char.get(ch.id, [])
        for idx in aged_indices:
            existing_shard = char_shards[idx]
            merged_sup = merge_superseded_turn_ids(
                existing_shard.superseded_at_turn_id,
                [*existing_shard.superseded_at_turn_ids, ctx.completed_turn.id],
            )
            char_shards[idx] = existing_shard.model_copy(
                update={
                    "superseded_at_turn_id": None,
                    "superseded_at_turn_ids": merged_sup,
                }
            )
        consolidated_shard = MemoryShard(
            id=f"mem_comp_{ch.id}_{ctx.completed_turn.id}_{uuid.uuid4().hex[:6]}",
            title=compacted_spec.title.strip()[:80],
            content=compacted_spec.content.strip(),
            keywords=list(dict.fromkeys(k.strip() for k in compacted_spec.keywords if k.strip()))[:6],
            emotional_weight=max(0.0, min(1.0, compacted_spec.emotional_weight)),
            origin="compacted",
            significance="consolidated",
            anchor_turn_id=ctx.completed_turn.id,
            created_at_depth=ctx.completed_turn.depth_index,
            superseded_at_turn_id=None,
        )
        char_shards.append(consolidated_shard)
        ctx.raw_shards_by_char[ch.id] = char_shards
        modified_char_ids.add(ch.id)


async def _process_character_memories_and_compaction(
    ctx: ClerkTurnContext,
) -> tuple[list[ExtractedCharacterMemory], set[str], list[str]]:
    target_chars = [*ctx.scene_characters, *ctx.remote_comms_characters]
    all_extracted_memories = [
        mem
        for ch in target_chars
        for mem in (ctx.char_deltas[ch.id].new_memories if ch.id in ctx.char_deltas else [])
    ]
    modified_char_ids = apply_extracted_character_memories(
        extracted_memories=all_extracted_memories,
        present_characters=target_chars,
        default_character=ctx.character,
        raw_shards_by_char=ctx.raw_shards_by_char,
        valid_turn_ids=ctx.valid_turn_ids,
        completed_turn=ctx.completed_turn,
    )

    lifespan_limit = (
        ctx.ephemeral_lifespan_turns
        if ctx.ephemeral_lifespan_turns is not None
        else settings.memory_config.ephemeral_memory_lifespan_turns
    )
    compaction_jobs: list[tuple[CharacterRecord, list[int], list[MemoryShard]]] = []
    for ch in target_chars:
        char_shards = ctx.raw_shards_by_char.get(ch.id, [])
        aged_indices: list[int] = []
        aged_shards: list[MemoryShard] = []
        for idx, s in enumerate(char_shards):
            if (
                s.origin == "clerk_ephemeral"
                and ctx.repo._is_shard_active_on_branch(s, ctx.valid_turn_ids)
                and s.created_at_depth is not None
                and (ctx.completed_turn.depth_index - s.created_at_depth) >= lifespan_limit
            ):
                aged_indices.append(idx)
                aged_shards.append(s)
        if aged_shards and (
            len(aged_shards) >= _EPHEMERAL_COMPACTION_MIN_BATCH
            or max(ctx.completed_turn.depth_index - (s.created_at_depth or 0) for s in aged_shards)
            >= (lifespan_limit + _EPHEMERAL_COMPACTION_FORCE_AGE_BUFFER)
        ):
            compaction_jobs.append((ch, aged_indices, aged_shards))

    await _run_and_apply_compaction_jobs(ctx, compaction_jobs, modified_char_ids)

    recompaction_jobs: list[tuple[CharacterRecord, list[int], list[MemoryShard]]] = []
    for ch in target_chars:
        char_shards = ctx.raw_shards_by_char.get(ch.id, [])
        active_compacted = [
            (idx, s)
            for idx, s in enumerate(char_shards)
            if s.origin == "compacted" and ctx.repo._is_shard_active_on_branch(s, ctx.valid_turn_ids)
        ]
        if len(active_compacted) > _COMPACTED_SHARD_ACTIVE_CAP:
            active_compacted.sort(
                key=lambda pair: (
                    pair[1].created_at_depth if pair[1].created_at_depth is not None else -1,
                    pair[0],
                )
            )
            batch_count = max(5, len(active_compacted) - _COMPACTED_SHARD_TARGET_AFTER_CAP)
            batch_pairs = active_compacted[:batch_count]
            recompaction_jobs.append(
                (ch, [idx for idx, _s in batch_pairs], [s for _idx, s in batch_pairs])
            )

    await _run_and_apply_compaction_jobs(ctx, recompaction_jobs, modified_char_ids)
    if ctx.appointment_miss_memory_char_ids:
        modified_char_ids |= ctx.appointment_miss_memory_char_ids
    return (
        all_extracted_memories,
        modified_char_ids,
        [ch.id for ch, _idxs, _aged in compaction_jobs],
    )


async def _persist_major_event(ctx: ClerkTurnContext) -> MajorEventRecord | None:
    if ctx.world_delta.major_event is None:
        return None
    me_spec = ctx.world_delta.major_event
    date_label = extract_world_date_label(ctx.new_timestamp)
    event_timestamp = normalize_lore_event_timestamp(ctx.new_timestamp, strict=False) or (date_label or None)
    _, raw_ev_title = strip_legacy_major_event_date_prefix(
        me_spec.evocative_title.strip(),
        known_date_label=date_label,
    )
    clean_title = raw_ev_title.rstrip(". ").strip()[:120] or "Major World Event"
    me_summary = me_spec.summary.strip()[:2000]
    me_keywords = normalize_and_validate_entity_tags(
        [*(me_spec.keywords or []), ctx.active_location.name],
        strict=False,
        fallback_title=clean_title,
        fallback_content=me_summary,
    )
    if me_spec.scope == "world":
        created_lore = await ctx.repo.aadd_clerk_world_major_event_lore(
            campaign_id=ctx.campaign_id,
            world_id=ctx.world_id,
            turn_id=ctx.completed_turn.id,
            title=clean_title,
            content=me_summary,
            keywords=me_keywords,
            event_timestamp=event_timestamp,
        )
        return MajorEventRecord(
            id=f"me_{ctx.completed_turn.id}",
            turn_id=ctx.completed_turn.id,
            scope="world",
            date_label=date_label,
            title=created_lore.title,
            summary=created_lore.content,
            keywords=created_lore.entity_tags,
            lore_node_id=created_lore.id,
            location_id=ctx.active_location.id,
            location_name=ctx.active_location.name,
        )

    final_desc, _final_tags, applied_added, applied_removed = (
        ctx.repo.apply_clerk_location_mutation(
            campaign_id=ctx.campaign_id,
            turn_id=ctx.completed_turn.id,
            location=ctx.active_location,
            updated_description=me_spec.location_description_update,
            tags_added=me_spec.environmental_tags_added,
            tags_removed=me_spec.environmental_tags_removed,
        )
    )
    created_loc_lore = await ctx.repo.aadd_clerk_location_major_event_lore(
        campaign_id=ctx.campaign_id,
        world_id=ctx.world_id,
        turn_id=ctx.completed_turn.id,
        location_id=ctx.active_location.id,
        location_name=ctx.active_location.name,
        title=clean_title,
        content=me_summary,
        keywords=me_keywords,
        event_timestamp=event_timestamp,
    )
    return MajorEventRecord(
        id=f"me_{ctx.completed_turn.id}",
        turn_id=ctx.completed_turn.id,
        scope="location",
        date_label=date_label,
        title=created_loc_lore.title,
        summary=created_loc_lore.content,
        keywords=created_loc_lore.entity_tags,
        lore_node_id=created_loc_lore.id,
        location_id=ctx.active_location.id,
        location_name=ctx.active_location.name,
        previous_description=ctx.active_location.description,
        updated_description=final_desc,
        tags_added=applied_added,
        tags_removed=applied_removed,
    )


def _update_player_post_turn_state(
    ctx: ClerkTurnContext,
) -> tuple[str, str, list[PersonaItemInstance], set[str] | None]:
    if ctx.is_static_describe:
        resolved_player_stance = ctx.prev_player_stance
        resolved_player_context = ctx.prev_player_context
        player_reset_reason = None
    else:
        raw_player_stance = normalize_physical_stance(ctx.world_delta.player_physical_stance)
        raw_player_ctx = sanitize_physical_context(ctx.world_delta.player_physical_context)
        if (
            raw_player_stance == "unspecified"
            and not raw_player_ctx
            and is_physical_state_established(ctx.prev_player_stance, ctx.prev_player_context)
        ):
            raw_player_stance = ctx.prev_player_stance
            raw_player_ctx = ctx.prev_player_context
        resolved_player_stance, resolved_player_context, player_reset_reason = (
            resolve_post_turn_physical_state(
                ctx.prev_player_stance,
                ctx.prev_player_context,
                raw_player_stance,
                raw_player_ctx,
                location_changed=ctx.location_changed,
                time_elapsed_minutes=ctx.turn_elapsed,
            )
        )
    if player_reset_reason is not None:
        ctx.physical_reset_reasons["user"] = player_reset_reason

    if ctx.current_player_state is not None:
        ctx.current_player_state = ctx.current_player_state.model_copy(
            update={
                "turn_id": ctx.completed_turn.id,
                "physical_stance": resolved_player_stance,
                "physical_context": resolved_player_context,
            }
        )
    else:
        ctx.current_player_state = PersonaTurnStateSnapshot(
            turn_id=ctx.completed_turn.id,
            equipped=list(ctx.persona_snapshot.equipped) if ctx.persona_snapshot else [],
            inventory=list(ctx.persona_snapshot.inventory) if ctx.persona_snapshot else [],
            physical_stance=resolved_player_stance,
            physical_context=resolved_player_context,
        )

    added_player_items: list[PersonaItemInstance] = []
    removed_player_item_ids: set[str] = set()
    if not ctx.is_narrator_turn and not ctx.is_static_describe:
        out_ids = ctx.transferred_out_ids_by_holder.get("player", set())
        if out_ids:
            removed_player_item_ids = set(out_ids)
            next_eq = [
                it
                for it in ctx.current_player_state.equipped
                if "permanent" in it.flags or it.id not in out_ids
            ]
            next_inv = [
                it
                for it in ctx.current_player_state.inventory
                if "permanent" in it.flags or it.id not in out_ids
            ]
            ctx.current_player_state = ctx.current_player_state.model_copy(
                update={"equipped": next_eq, "inventory": next_inv}
            )

        for raw_transferred in ctx.transferred_in_items_by_holder.get("player", []):
            if isinstance(raw_transferred, PersonaItemInstance):
                added_player_items.append(raw_transferred)

    player_claimed_props = ctx.claimed_props_by_holder.get("player", [])
    for claimed_prop in player_claimed_props:
        added_player_items.append(
            PersonaItemInstance(
                id=claimed_prop.id,
                name=claimed_prop.name,
                note=claimed_prop.note,
                flags=list(claimed_prop.flags),
                lore_id=claimed_prop.lore_id,
                is_secret=False,
                trigger_keywords=[claimed_prop.name.lower()],
            )
        )

    if added_player_items:
        next_player_inv = list(ctx.current_player_state.inventory)
        for added_inst in added_player_items:
            added_key = normalize_item_key(added_inst.name)
            if all(
                it.id != added_inst.id and normalize_item_key(it.name) != added_key
                for it in [*ctx.current_player_state.equipped, *next_player_inv]
            ):
                next_player_inv.append(added_inst)
        ctx.current_player_state = ctx.current_player_state.model_copy(
            update={"inventory": next_player_inv}
        )

    return (
        resolved_player_stance,
        resolved_player_context,
        added_player_items,
        removed_player_item_ids or None,
    )


async def _index_turn_vectors_and_chunks(
    ctx: ClerkTurnContext,
    *,
    all_extracted_memories: list[ExtractedCharacterMemory],
    modified_char_ids: set[str],
    persisted_major_event: MajorEventRecord | None,
) -> None:
    primary_witness_id = (
        ctx.character.id
        if ctx.character is not None and any(c.id == ctx.character.id for c in ctx.scene_characters)
        else None
    )
    if ctx.world_delta.notable_event_summary and persisted_major_event is None:
        await ctx.repo.vector_store.aupsert_entry(
            entry_id=f"event_{ctx.completed_turn.id}",
            source_type="episodic_chunk",
            world_id=ctx.world_id,
            character_id=primary_witness_id,
            campaign_id=ctx.campaign_id,
            anchor_turn_id=ctx.completed_turn.id,
            title=f"Turn {ctx.completed_turn.depth_index} Event ({ctx.new_timestamp})",
            content=ctx.world_delta.notable_event_summary,
            keywords=ctx.completed_turn.pre_turn.mentioned_entities,
        )

    fallback_chars = [ctx.character] if ctx.character is not None else []
    participant_name_lookup = {
        c.id: c.name for c in (ctx.all_participants or ctx.scene_characters or fallback_chars)
    }
    speaker_label_tv = (
        "Narrator"
        if ctx.completed_turn.actor_id in ("__narrator__", "__solo__")
        else participant_name_lookup.get(
            ctx.completed_turn.actor_id,
            ctx.character.name if ctx.character is not None else "Narrator",
        )
    )
    verbatim_specs = build_turn_verbatim_index_specs(
        turn_id=ctx.completed_turn.id,
        depth_index=ctx.completed_turn.depth_index,
        actor_id=ctx.completed_turn.actor_id,
        speaker_label=speaker_label_tv,
        user_message=ctx.completed_turn.user_message,
        raw_prose=ctx.completed_turn.raw_prose,
        participant_names_by_id=participant_name_lookup,
        mentioned_entities=ctx.completed_turn.pre_turn.mentioned_entities,
        remote_comms_character_ids=[ch.id for ch in ctx.remote_comms_characters],
        remote_comms_recaps=ctx.remote_comms_recaps,
        remote_cognitions=ctx.completed_turn.cognitions,
    )
    for tv_spec in verbatim_specs:
        await ctx.repo.vector_store.aupsert_entry(
            entry_id=tv_spec.entry_id,
            source_type="turn_verbatim",
            world_id=ctx.world_id,
            character_id=tv_spec.character_id,
            campaign_id=ctx.campaign_id,
            anchor_turn_id=tv_spec.anchor_turn_id,
            title=tv_spec.title,
            content=tv_spec.content,
            keywords=tv_spec.keywords,
        )

    if ctx.needs_chunk_summary and ctx.summary_output is not None:
        chunk_join_metas: dict[str, CharacterJoinMetadata] = {}
        for t in ctx.chunk_slice:
            for cid, cst in (t.character_states or {}).items():
                if cst.join_meta is not None:
                    chunk_join_metas[cid] = cst.join_meta
        for cid, cst in ctx.updated_states_by_char.items():
            if cst.join_meta is not None:
                chunk_join_metas[cid] = cst.join_meta
        chunk_witnesses = compute_episodic_chunk_witnesses(
            ctx.chunk_slice,
            join_metas=chunk_join_metas,
        )
        chunk_salience = compute_episodic_chunk_salience(
            ctx.chunk_slice,
            extracted_memories=(
                all_extracted_memories
                if any(t.id == ctx.completed_turn.id for t in ctx.chunk_slice)
                else None
            ),
        )
        saved_chunk = await ctx.repo.asave_episodic_chunk(
            campaign_id=ctx.campaign_id,
            world_id=ctx.world_id,
            character_id=(
                ctx.character.id
                if ctx.character is not None and ctx.character.id in chunk_witnesses
                else None
            ),
            start_turn_depth=ctx.chunk_slice[0].depth_index,
            end_turn_depth=ctx.chunk_slice[-1].depth_index,
            leaf_turn_id=ctx.completed_turn.id,
            summary_text=ctx.summary_output.summary_text,
            title=ctx.summary_output.title,
            synopsis_text=ctx.summary_output.synopsis_text,
            keywords=ctx.summary_output.keywords,
            witness_character_ids=chunk_witnesses,
            salience_score=chunk_salience,
        )
        if isinstance(saved_chunk, EpisodicChunkRecord):
            ctx.existing_chunks.append(saved_chunk)

    for cid in modified_char_ids:
        await ctx.repo.aupdate_campaign_character_memories(
            campaign_id=ctx.campaign_id,
            character_id=cid,
            memory_shards=ctx.raw_shards_by_char[cid],
            preserve_other_branches=False,
        )


async def persist_and_index_turn_post_clerk(
    ctx: ClerkTurnContext,
) -> tuple[TurnNodeRecord, list[EpisodicChunkRecord]]:
    """Process memories, Major Events, composite delta persistence, and sequential indexing."""
    all_extracted_memories, modified_char_ids, compacted_char_ids = (
        await _process_character_memories_and_compaction(ctx)
    )
    speaker_delta = ctx.char_deltas.get(ctx.character.id) if ctx.character is not None else None
    speaker_user_rel_note = None
    if speaker_delta is not None:
        speaker_user_rel_note = speaker_delta.stance_updates.get("user") or next(
            (
                ev.note
                for ev in speaker_delta.relational_events
                if ev.target.strip().lower() in ("user", "player") and ev.note.strip()
            ),
            None,
        )

    persisted_major_event = await _persist_major_event(ctx)
    (
        resolved_player_stance,
        resolved_player_context,
        claimed_player_items,
        removed_player_item_ids,
    ) = _update_player_post_turn_state(ctx)
    world_delta = ctx.world_delta
    moved_or_traveled = ctx.min_travel_minutes > 0 or ctx.moved_neighbor is not None

    composite_post_turn = PostTurnStateDelta(
        elapsed_minutes=(ctx.turn_elapsed if moved_or_traveled else world_delta.elapsed_minutes),
        new_world_timestamp=(
            ctx.new_timestamp
            if (moved_or_traveled and ctx.turn_elapsed >= ctx.min_travel_minutes)
            else world_delta.new_world_timestamp
        ),
        entered_location_name=world_delta.entered_location_name,
        transition_type=world_delta.transition_type,
        target_location_id=world_delta.target_location_id,
        improvised_location=world_delta.improvised_location,
        improvised_link=world_delta.improvised_link,
        traversed_location_ids=ctx.traversed_location_ids,
        notable_event_summary=world_delta.notable_event_summary,
        scene_flags_updated=world_delta.scene_flags_updated,
        scene_flags_removed=world_delta.scene_flags_removed,
        inventory_added=(
            [*speaker_delta.items_equipped, *speaker_delta.items_obtained]
            if speaker_delta is not None
            else []
        ),
        inventory_removed=(
            [*speaker_delta.items_removed, *speaker_delta.items_consumed]
            if speaker_delta is not None
            else []
        ),
        relationship_shift_note=speaker_user_rel_note,
        character_memories=all_extracted_memories,
        character_deltas=ctx.char_deltas,
        arbitration_notes=ctx.arbitration_notes,
        character_names={
            ch.id: ch.name for ch in [*ctx.scene_characters, *ctx.remote_comms_characters]
        },
        remote_comms_recaps=dict(ctx.remote_comms_recaps),
        arbitration_rulings=ctx.arbitration_rulings,
        compacted_character_ids=compacted_char_ids,
        first_visit_cards=ctx.first_visit_cards,
        first_visit_media=ctx.first_visit_media,
        party_event_delta=ctx.party_event_delta,
        revealed_secret_lore_ids=ctx.newly_revealed_ids,
        claimed_props=ctx.validated_claimed_props,
        item_transfers=ctx.validated_item_transfers,
        dropped_item_props=ctx.dropped_item_props,
        major_event=persisted_major_event,
        player_physical_stance=resolved_player_stance,
        player_physical_context=resolved_player_context,
        previous_player_physical_stance=ctx.prev_player_stance,
        previous_player_physical_context=ctx.prev_player_context,
        physical_state_reset_reasons=ctx.physical_reset_reasons,
        objective_transitions=ctx.objective_transitions,
    )

    primary_char_state = (
        ctx.updated_states_by_char.get(ctx.character.id)
        if ctx.character is not None
        else None
    ) or ctx.completed_turn.character_state
    extra_char_states = [
        st
        for cid, st in ctx.updated_states_by_char.items()
        if primary_char_state is None or cid != primary_char_state.character_id
    ]
    in_transit_post = get_in_transit_character_ids(
        ctx.updated_world_snapshot.parties,
        ctx.updated_states_by_char,
    )
    colocated_post = [
        cid
        for cid, st in ctx.updated_states_by_char.items()
        if cid not in in_transit_post and st.current_location_id == ctx.new_location_id
    ]
    merged_met = list(
        dict.fromkeys(
            [
                *(ctx.completed_turn.world_snapshot.met_character_ids or ()),
                *(ctx.updated_world_snapshot.met_character_ids or ()),
                *colocated_post,
            ]
        )
    )
    ctx.updated_world_snapshot = ctx.updated_world_snapshot.model_copy(
        update={"met_character_ids": merged_met}
    )

    updated_turn = ctx.repo.update_turn_post_clerk(
        turn_id=ctx.completed_turn.id,
        post_turn=composite_post_turn,
        updated_world_snapshot=ctx.updated_world_snapshot,
        updated_character_state=primary_char_state,
        extra_character_states=extra_char_states,
        updated_persona_turn_state=ctx.current_player_state,
        claimed_player_items=claimed_player_items,
        removed_player_item_ids=removed_player_item_ids,
        appointment_history_rows=ctx.appointment_history_rows or None,
    )

    await _index_turn_vectors_and_chunks(
        ctx,
        all_extracted_memories=all_extracted_memories,
        modified_char_ids=modified_char_ids,
        persisted_major_event=persisted_major_event,
    )
    return updated_turn, ctx.existing_chunks
