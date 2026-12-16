"""Triggered NPC and player persona item mini-lore and linked World Artifact injection."""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.engine.context.lore_scope import (
    _ITEM_SIGNAL_ADJECTIVES,
    _LORE_OVERLAP_STOPWORDS,
    _tag_matches_text,
    get_character_working_window,
    is_lore_substantively_in_working_window,
)
from app.engine.context.zone1_static import (
    DiscoveredPersonaView,
    _keys_for_subject,
    build_all_character_known_personas,
)
from app.engine.mentions import DecomposedUserMessage
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    ItemInstance,
    coerce_item_list,
    normalize_item_key,
)
from app.schemas.persona import (
    PersonaItemInstance,
    PersonaRecord,
    PersonaTurnStateSnapshot,
)
from app.schemas.turn import (
    EpisodicChunkRecord,
    PreTurnAnalysis,
    RecalledMemoryItem,
    TurnNodeRecord,
)
from app.schemas.world import LoreNode, WorldRecord


def _item_matches_turn_signal(
    item: ItemInstance | PersonaItemInstance,
    signal_lower: str,
    artifact_lore: LoreNode | None = None,
) -> bool:
    """Return True only when item name (or linked artifact title/tags) is explicitly referenced in turn signal."""
    if not signal_lower:
        return False

    clean_key = normalize_item_key(item.name)
    if clean_key and _tag_matches_text(clean_key, signal_lower):
        return True

    raw_tokens = re.findall(r"[a-z0-9]+", clean_key)
    distinctive_tokens = [
        tok
        for tok in raw_tokens
        if len(tok) >= 4
        and tok not in _ITEM_SIGNAL_ADJECTIVES
        and tok not in _LORE_OVERLAP_STOPWORDS
    ]
    if any(_tag_matches_text(tok, signal_lower) for tok in distinctive_tokens):
        return True

    if raw_tokens:
        head_noun = raw_tokens[-1]
        if (
            len(head_noun) >= 3
            and head_noun not in _ITEM_SIGNAL_ADJECTIVES
            and head_noun not in _LORE_OVERLAP_STOPWORDS
            and _tag_matches_text(head_noun, signal_lower)
        ):
            return True

    if artifact_lore is not None:
        if _tag_matches_text(artifact_lore.title, signal_lower):
            return True
        if any(_tag_matches_text(tag, signal_lower) for tag in artifact_lore.entity_tags):
            return True

    return False


def _persona_item_matches_turn_signal(
    item: PersonaItemInstance | ItemInstance,
    signal_lower: str,
    artifact_lore: LoreNode | None,
    revealed_keys: set[str],
) -> bool:
    if item.id in revealed_keys:
        return True
    if _item_matches_turn_signal(item, signal_lower, artifact_lore):
        return True
    if signal_lower:
        for kw in item.trigger_keywords:
            kw_clean = kw.strip().lower()
            if len(kw_clean) >= 3 and _tag_matches_text(kw_clean, signal_lower):
                return True
    return False


def resolve_same_turn_reveal_audience_ids(
    present_characters: Sequence[CharacterRecord],
    decomposed_message: DecomposedUserMessage | None,
) -> set[str]:
    """Return character IDs permitted to observe same-turn revealed_persona_keys."""
    if (
        decomposed_message is not None
        and not decomposed_message.public_text.strip()
        and decomposed_message.whispers_by_character_id
    ):
        return set(decomposed_message.whispers_by_character_id.keys())
    return {c.id for c in present_characters}


def _upsert_shared_artifact_lore(
    updated_shared: list[RecalledMemoryItem],
    *,
    artifact_lore: LoreNode,
    prov_title: str,
    shared_window: Sequence[TurnNodeRecord],
) -> list[RecalledMemoryItem]:
    if is_lore_substantively_in_working_window(artifact_lore.content, shared_window):
        return [m for m in updated_shared if m.id != artifact_lore.id]
    existing_idx = next(
        (i for i, m in enumerate(updated_shared) if m.id == artifact_lore.id),
        None,
    )
    if existing_idx is not None:
        updated_shared[existing_idx] = updated_shared[existing_idx].model_copy(
            update={"title": prov_title}
        )
        return updated_shared
    updated_shared.append(
        RecalledMemoryItem(
            id=artifact_lore.id,
            source_type="lore",
            title=prov_title,
            content=artifact_lore.content,
            score=1.0,
        )
    )
    return updated_shared


def _append_char_recalled_if_missing(
    updated_per_char: dict[str, list[RecalledMemoryItem]],
    *,
    char_id: str,
    mem: RecalledMemoryItem,
) -> None:
    holder_list = updated_per_char.setdefault(char_id, [])
    if not any(m.id == mem.id for m in holder_list):
        holder_list.append(mem)


def _inject_npc_item_lore(
    *,
    branch_turns: list[TurnNodeRecord],
    episodic_chunks: list[EpisodicChunkRecord],
    present_characters: list[CharacterRecord],
    all_character_states: dict[str, CharacterStateSnapshot],
    world_artifacts_by_id: dict[str, LoreNode],
    signal_lower: str,
    shared_window: Sequence[TurnNodeRecord],
    updated_shared: list[RecalledMemoryItem],
    updated_per_char: dict[str, list[RecalledMemoryItem]],
    is_narrator: bool,
    working_memory_turns: int | None,
) -> list[RecalledMemoryItem]:
    if not signal_lower.strip():
        return updated_shared
    for c in present_characters:
        c_state = all_character_states.get(c.id)
        if c_state is None:
            continue
        c_window = get_character_working_window(
            branch_turns,
            episodic_chunks,
            character_id=c.id,
            is_narrator=False,
            working_memory_turns=working_memory_turns,
            join_meta=c_state.join_meta,
        )
        char_entries: list[tuple[str, ItemInstance]] = [
            *(("equipped", it) for it in coerce_item_list(list(c_state.equipped))),
            *(("inventory", it) for it in coerce_item_list(list(c_state.inventory))),
        ]
        for bucket_kind, item in char_entries:
            artifact_lore = (
                world_artifacts_by_id.get(item.lore_id) if item.lore_id else None
            )
            if not artifact_lore and not item.note.strip():
                continue
            if not _item_matches_turn_signal(item, signal_lower, artifact_lore):
                continue
            if artifact_lore is not None:
                if normalize_item_key(item.name) != artifact_lore.title.strip().lower():
                    prov_title = f"{artifact_lore.title} (held by {c.name} as '{item.name}')"
                else:
                    prov_title = f"{artifact_lore.title} (held by {c.name})"
                if not item.is_secret:
                    updated_shared = _upsert_shared_artifact_lore(
                        updated_shared,
                        artifact_lore=artifact_lore,
                        prov_title=prov_title,
                        shared_window=shared_window,
                    )
                elif not is_lore_substantively_in_working_window(artifact_lore.content, c_window):
                    _append_char_recalled_if_missing(
                        updated_per_char,
                        char_id=c.id,
                        mem=RecalledMemoryItem(
                            id=artifact_lore.id,
                            source_type="lore",
                            title=prov_title,
                            content=artifact_lore.content,
                            score=1.0,
                        ),
                    )
            clean_note = item.note.strip()
            if clean_note:
                eff_window = shared_window if is_narrator else c_window
                if not is_lore_substantively_in_working_window(clean_note, eff_window):
                    note_mem = RecalledMemoryItem(
                        id=f"item_lore:{c.id}:{item.id}",
                        source_type="item_lore",
                        title=f"{c.name}'s {item.name}",
                        content=clean_note,
                        score=1.0,
                    )
                    _append_char_recalled_if_missing(
                        updated_per_char, char_id=c.id, mem=note_mem
                    )
                    if (
                        is_narrator
                        and bucket_kind == "equipped"
                        and not any(m.id == note_mem.id for m in updated_shared)
                    ):
                        updated_shared.append(note_mem)
    return updated_shared


def _inject_persona_item_lore(
    *,
    branch_turns: list[TurnNodeRecord],
    episodic_chunks: list[EpisodicChunkRecord],
    present_characters: list[CharacterRecord],
    all_character_states: dict[str, CharacterStateSnapshot],
    world_artifacts_by_id: dict[str, LoreNode],
    persona_snapshot: PersonaRecord | None,
    current_player_state: PersonaTurnStateSnapshot | None,
    signal_lower: str,
    revealed_keys: set[str],
    audience_ids: set[str],
    shared_window: Sequence[TurnNodeRecord],
    updated_shared: list[RecalledMemoryItem],
    updated_per_char: dict[str, list[RecalledMemoryItem]],
    is_narrator: bool,
    working_memory_turns: int | None,
    subject_actor_id: str | None = None,
    persona_character_id: str | None = None,
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
) -> list[RecalledMemoryItem]:
    if subject_character is not None and (
        persona_snapshot is None or subject_character.character_scope != "campaign_persona"
    ):
        player_items: list[PersonaItemInstance | ItemInstance] = (
            [*subject_state.equipped, *subject_state.inventory]
            if subject_state is not None
            else [*subject_character.equipped, *subject_character.inventory]
        )
        player_label = subject_character.name.strip() or "Player"
    elif current_player_state is not None:
        player_items = [*current_player_state.equipped, *current_player_state.inventory]
        player_label = (
            persona_snapshot.name.strip()
            if persona_snapshot and persona_snapshot.name and persona_snapshot.name.strip()
            else "Player"
        )
    elif persona_snapshot is not None:
        player_items = [*persona_snapshot.equipped, *persona_snapshot.inventory]
        player_label = persona_snapshot.name.strip() or "Player"
    else:
        return updated_shared

    if not player_items:
        return updated_shared

    is_omniscient_player_scene = is_narrator or len(present_characters) == 0

    char_windows: dict[str, Sequence[TurnNodeRecord]] = {}
    if not is_omniscient_player_scene:
        for c in present_characters:
            c_state = all_character_states.get(c.id)
            if c_state is None:
                continue
            char_windows[c.id] = get_character_working_window(
                branch_turns,
                episodic_chunks,
                character_id=c.id,
                is_narrator=False,
                working_memory_turns=working_memory_turns,
                join_meta=c_state.join_meta,
            )

    for item in player_items:
        artifact_lore = (
            world_artifacts_by_id.get(item.lore_id) if item.lore_id else None
        )
        clean_note = item.note.strip()
        if not artifact_lore and not clean_note:
            continue
        if not _persona_item_matches_turn_signal(
            item, signal_lower, artifact_lore, revealed_keys
        ):
            continue

        prov_title = ""
        if artifact_lore is not None:
            if normalize_item_key(item.name) != artifact_lore.title.strip().lower():
                prov_title = f"{artifact_lore.title} (held by {player_label} as '{item.name}')"
            else:
                prov_title = f"{artifact_lore.title} (held by {player_label})"

        if is_omniscient_player_scene:
            if artifact_lore is not None:
                updated_shared = _upsert_shared_artifact_lore(
                    updated_shared,
                    artifact_lore=artifact_lore,
                    prov_title=prov_title,
                    shared_window=shared_window,
                )
            if clean_note and not is_lore_substantively_in_working_window(
                clean_note, shared_window
            ):
                note_mem = RecalledMemoryItem(
                    id=f"item_lore:player:{item.id}",
                    source_type="item_lore",
                    title=f"{player_label}'s {item.name}",
                    content=clean_note,
                    score=1.0,
                )
                if not any(m.id == note_mem.id for m in updated_shared):
                    updated_shared.append(note_mem)
            continue

        # Non-omniscient NPC scene: isolate secret items strictly per knowledgeable NPC
        if not item.is_secret and artifact_lore is not None:
            updated_shared = _upsert_shared_artifact_lore(
                updated_shared,
                artifact_lore=artifact_lore,
                prov_title=prov_title,
                shared_window=shared_window,
            )

        for c in present_characters:
            c_state = all_character_states.get(c.id)
            if c_state is None:
                continue
            if item.is_secret:
                eff_keys = set(
                    _keys_for_subject(c_state, subject_actor_id=subject_actor_id, persona_character_id=persona_character_id)
                ) | (revealed_keys if c.id in audience_ids else set())
                if item.id not in eff_keys:
                    continue
            c_window = char_windows.get(c.id, shared_window)
            if item.is_secret and artifact_lore is not None and not is_lore_substantively_in_working_window(artifact_lore.content, c_window):
                _append_char_recalled_if_missing(
                    updated_per_char,
                    char_id=c.id,
                    mem=RecalledMemoryItem(
                        id=artifact_lore.id, source_type="lore", title=prov_title,
                        content=artifact_lore.content, score=1.0,
                    ),
                )
            if clean_note and not is_lore_substantively_in_working_window(
                clean_note, c_window
            ):
                _append_char_recalled_if_missing(
                    updated_per_char,
                    char_id=c.id,
                    mem=RecalledMemoryItem(
                        id=f"item_lore:player:{item.id}",
                        source_type="item_lore",
                        title=f"{player_label}'s {item.name}",
                        content=clean_note,
                        score=1.0,
                    ),
                )

    return updated_shared


def resolve_triggered_item_lore(
    *,
    world: WorldRecord,
    branch_turns: list[TurnNodeRecord],
    episodic_chunks: list[EpisodicChunkRecord],
    present_characters: list[CharacterRecord],
    all_character_states: dict[str, CharacterStateSnapshot],
    pre_turn: PreTurnAnalysis,
    user_message: str,
    narrator_directive: str | None,
    shared_scene_items: list[RecalledMemoryItem],
    per_character_recalled_items: dict[str, list[RecalledMemoryItem]],
    is_narrator: bool = False,
    working_memory_turns: int | None = None,
    persona_snapshot: PersonaRecord | None = None,
    current_player_state: PersonaTurnStateSnapshot | None = None,
    decomposed_message: DecomposedUserMessage | None = None,
    subject_actor_id: str | None = None,
    persona_character_id: str | None = None,
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
) -> tuple[list[RecalledMemoryItem], dict[str, list[RecalledMemoryItem]]]:
    """Conditionally inject relevant NPC and player item notes and linked artifact lore."""
    signal_parts = [
        user_message or "",
        narrator_directive or "",
        *(pre_turn.mentioned_entities if pre_turn else []),
        *(pre_turn.memory_search_queries if pre_turn else []),
    ]
    signal_lower = " ".join(p for p in signal_parts if p).lower()
    revealed_keys = set(pre_turn.revealed_persona_keys or []) if pre_turn else set()

    updated_shared = list(shared_scene_items)
    updated_per_char: dict[str, list[RecalledMemoryItem]] = {
        cid: list(items) for cid, items in per_character_recalled_items.items()
    }
    for c in present_characters:
        updated_per_char.setdefault(c.id, [])

    if not signal_lower.strip() and not revealed_keys:
        return updated_shared, updated_per_char

    world_artifacts_by_id: dict[str, LoreNode] = {
        ln.id: ln
        for ln in world.lore_nodes
        if ln.category == "artifact" and ln.location_id is None and ln.container_id is None
    }

    primary_speaker_id = (
        None
        if is_narrator
        else (
            pre_turn.active_speaker_id
            if pre_turn.active_speaker_id in {c.id for c in present_characters}
            else (present_characters[0].id if present_characters else None)
        )
    )
    shared_window = get_character_working_window(
        branch_turns,
        episodic_chunks,
        character_id=primary_speaker_id,
        is_narrator=is_narrator,
        working_memory_turns=working_memory_turns,
        join_meta=(
            all_character_states[primary_speaker_id].join_meta
            if primary_speaker_id and primary_speaker_id in all_character_states
            else None
        ),
    )

    if world_artifacts_by_id and shared_window:
        updated_shared = [
            m
            for m in updated_shared
            if not (
                m.id in world_artifacts_by_id
                and is_lore_substantively_in_working_window(m.content, shared_window)
            )
        ]

    updated_shared = _inject_npc_item_lore(
        branch_turns=branch_turns,
        episodic_chunks=episodic_chunks,
        present_characters=present_characters,
        all_character_states=all_character_states,
        world_artifacts_by_id=world_artifacts_by_id,
        signal_lower=signal_lower,
        shared_window=shared_window,
        updated_shared=updated_shared,
        updated_per_char=updated_per_char,
        is_narrator=is_narrator,
        working_memory_turns=working_memory_turns,
    )

    audience_ids = resolve_same_turn_reveal_audience_ids(
        present_characters, decomposed_message
    )
    updated_shared = _inject_persona_item_lore(
        branch_turns=branch_turns,
        episodic_chunks=episodic_chunks,
        present_characters=present_characters,
        all_character_states=all_character_states,
        world_artifacts_by_id=world_artifacts_by_id,
        persona_snapshot=persona_snapshot,
        current_player_state=current_player_state,
        signal_lower=signal_lower,
        revealed_keys=revealed_keys,
        audience_ids=audience_ids,
        shared_window=shared_window,
        updated_shared=updated_shared,
        updated_per_char=updated_per_char,
        is_narrator=is_narrator,
        working_memory_turns=working_memory_turns,
        subject_actor_id=subject_actor_id,
        persona_character_id=persona_character_id,
        subject_character=subject_character,
        subject_state=subject_state,
    )

    return updated_shared, updated_per_char


def resolve_phase2_item_lore_and_known_personas(
    *,
    world: WorldRecord,
    branch_turns: list[TurnNodeRecord],
    episodic_chunks: list[EpisodicChunkRecord],
    present_characters: list[CharacterRecord],
    all_character_states: dict[str, CharacterStateSnapshot],
    pre_turn: PreTurnAnalysis,
    user_message: str,
    narrator_directive: str | None,
    shared_scene_items: list[RecalledMemoryItem],
    per_character_recalled_items: dict[str, list[RecalledMemoryItem]],
    is_narrator: bool = False,
    working_memory_turns: int | None = None,
    persona_snapshot: PersonaRecord | None = None,
    current_player_state: PersonaTurnStateSnapshot | None = None,
    decomposed_message: DecomposedUserMessage | None = None,
    subject_actor_id: str | None = None,
    persona_character_id: str | None = None,
    subject_character: CharacterRecord | None = None,
    subject_state: CharacterStateSnapshot | None = None,
) -> tuple[
    list[RecalledMemoryItem],
    dict[str, list[RecalledMemoryItem]],
    dict[str, DiscoveredPersonaView],
]:
    """Resolve triggered item lore and whisper-scoped same-turn known persona views."""
    shared_items, per_char_items = resolve_triggered_item_lore(
        world=world,
        branch_turns=branch_turns,
        episodic_chunks=episodic_chunks,
        present_characters=present_characters,
        all_character_states=all_character_states,
        pre_turn=pre_turn,
        user_message=user_message,
        narrator_directive=narrator_directive,
        shared_scene_items=shared_scene_items,
        per_character_recalled_items=per_character_recalled_items,
        is_narrator=is_narrator,
        working_memory_turns=working_memory_turns,
        persona_snapshot=persona_snapshot,
        current_player_state=current_player_state,
        decomposed_message=decomposed_message,
        subject_actor_id=subject_actor_id,
        persona_character_id=persona_character_id,
        subject_character=subject_character,
        subject_state=subject_state,
    )
    revealed_keys = list(pre_turn.revealed_persona_keys or []) if pre_turn else []
    if revealed_keys and (persona_snapshot is not None or subject_character is not None):
        audience_ids = resolve_same_turn_reveal_audience_ids(
            present_characters, decomposed_message
        )
        effective_states: dict[str, CharacterStateSnapshot] = {}
        for cid, cst in all_character_states.items():
            if cid not in audience_ids:
                effective_states[cid] = cst
                continue
            upd: dict[str, object] = {}
            if subject_actor_id:
                disc = dict(cst.actor_disclosures or {})
                disc[subject_actor_id] = list(
                    dict.fromkeys([*disc.get(subject_actor_id, ()), *revealed_keys])
                )
                upd["actor_disclosures"] = disc
            if not subject_actor_id or not persona_character_id or subject_actor_id == persona_character_id:
                upd["unlocked_persona_keys"] = list(
                    dict.fromkeys([*cst.unlocked_persona_keys, *revealed_keys])
                )
            effective_states[cid] = cst.model_copy(update=upd) if upd else cst
    else:
        effective_states = all_character_states

    per_char_known = build_all_character_known_personas(
        persona_snapshot=persona_snapshot,
        current_player_state=current_player_state,
        all_character_states=effective_states,
        subject_actor_id=subject_actor_id,
        persona_character_id=persona_character_id,
        subject_character=subject_character,
        subject_state=subject_state,
    )
    return shared_items, per_char_items, per_char_known
