"""Zone 2 LOD episodic memory rendering, vector recall packing, and compacted turn elevation."""

from __future__ import annotations

from app.config import settings
from app.db.turn_verbatim import extract_turn_id_from_vector_entry_id
from app.db.vector_store import (
    build_short_memory_content,
    extract_context_activations,
)
from app.engine.mentions import (
    DecomposedUserMessage,
    build_full_whisper_roster,
    sanitize_history_for_episodic_summary,
)
from app.engine.world_clock import describe_world_timestamp
from app.schemas.character import (
    CharacterJoinMetadata,
    CharacterObjective,
    CharacterRecord,
    CharacterStateSnapshot,
)
from app.schemas.party import PartyRecord
from app.schemas.persona import (
    PersonaRecord,
    PersonaTurnStateSnapshot,
)
from app.schemas.turn import (
    EpisodicChunkRecord,
    NarrativeVoice,
    PreTurnAnalysis,
    RecalledMemoryItem,
    TurnNodeRecord,
)
from app.schemas.world import (
    LocationNode,
    NeighborLocationView,
    WorldRecord,
)
from collections.abc import (
    Mapping,
    Sequence,
)
from typing import Literal
from dataclasses import (
    dataclass,
    field,
)

from app.engine.context.prompt_blocks import (
    format_turn_exchange_for_character,
    select_best_chunk_turn_match,
)
from app.engine.context.lore_scope import (
    did_character_witness_chunk,
    did_character_witness_turn,
    estimate_messages_tokens,
    estimate_text_tokens,
    was_character_present_on_turn,
)
from app.engine.context.zone1_static import DiscoveredPersonaView

@dataclass(frozen=True)
class TurnContextBundle:
    """Consolidated turn context payload resolved during Phase 2."""

    world: WorldRecord
    branch_turns: list[TurnNodeRecord]
    leaf_turn: TurnNodeRecord
    active_location: LocationNode
    neighbors: list[NeighborLocationView]
    present_characters: list[CharacterRecord]
    pre_turn: PreTurnAnalysis
    user_message: str
    episodic_chunks: list[EpisodicChunkRecord]
    shared_scene_items: list[RecalledMemoryItem]
    per_character_recalled_items: dict[str, list[RecalledMemoryItem]]
    all_character_states: dict[str, CharacterStateSnapshot]
    character_name_map: dict[str, str]
    is_narrator: bool = False
    narrative_mode: str | None = None
    narrator_directive: str | None = None
    working_memory_turns: int | None = None
    actor_system_prompt_template: str | None = None
    persona_snapshot: PersonaRecord | None = None
    current_player_state: PersonaTurnStateSnapshot | None = None
    per_character_known_personas: dict[str, DiscoveredPersonaView] = field(default_factory=dict)
    decomposed_message: DecomposedUserMessage | None = None
    recall_budget_cognition_tokens: int | None = None
    active_parties: list[PartyRecord] = field(default_factory=list)
    narrative_voice: NarrativeVoice = "first_person"
    recent_arrivals_cue: str = ""
    non_secret_reachable_location_ids: set[str] | None = None
    remote_comms_characters: list[CharacterRecord] = field(default_factory=list)
    remote_comms_medium: str = ""
    threshold_characters: list[CharacterRecord] = field(default_factory=list)
    threshold_visitors_cue: str = ""
    threshold_target_location_id: str | None = None
    threshold_contact_mode: str = "none"
    threshold_empty_room: bool = False
    wait_interruption_notes: list[str] = field(default_factory=list)
    active_pov_actor_id: str | None = None
    persona_character_id: str | None = None
    pov_actor_record: CharacterRecord | None = None


def _chunk_synopsis_fallback(chunk: EpisodicChunkRecord) -> str:
    """Return the chunk's 1-line synopsis_text, or derive one from summary_text for legacy chunks."""
    if chunk.synopsis_text and chunk.synopsis_text.strip():
        return chunk.synopsis_text.strip()
    first_sent = chunk.summary_text.strip().split(". ")[0].strip()
    if first_sent and not first_sent.endswith((".", "!", "?")):
        first_sent += "."
    return first_sent[:200] if first_sent else chunk.summary_text.strip()[:200]


def render_zone2_lod_episodic_summary(
    chunks: Sequence[EpisodicChunkRecord],
    *,
    budget_tokens: int | None = None,
    lod_summary_chunks: int | None = None,
    lod_importance_bonus: int | None = None,
) -> tuple[str | None, dict[str, Literal["summary", "synopsis", "dropped"]]]:
    """Zone 2: Sealed-Episode Level-of-Detail (LOD) cascade (summary -> synopsis -> dropped).

    Preserves shared campaign storyline prefix for KV-cache efficiency across characters.
    """
    if not chunks:
        return None, {}

    eff_summary_cap = (
        lod_summary_chunks
        if lod_summary_chunks is not None
        else settings.memory_config.lod_summary_chunks
    )
    eff_bonus = (
        lod_importance_bonus
        if lod_importance_bonus is not None
        else settings.memory_config.lod_importance_bonus
    )

    ordered = sorted(chunks, key=lambda c: (c.start_turn_depth, c.end_turn_depth))
    total = len(ordered)

    # Calculate effective age with salience bonus (salience_score >= 8 stays in summary longer)
    scored_ages: list[tuple[int, int, str]] = []
    for idx, c in enumerate(ordered):
        pos_from_end = (total - 1) - idx
        bonus = eff_bonus if getattr(c, "salience_score", 5) >= 8 else 0
        eff_age = max(0, pos_from_end - bonus)
        scored_ages.append((eff_age, pos_from_end, c.id))

    scored_ages.sort(key=lambda t: (t[0], t[1]))
    summary_winner_ids = {cid for _ea, _pos, cid in scored_ages[: max(0, eff_summary_cap)]}

    tiers: dict[str, Literal["summary", "synopsis", "dropped"]] = {
        c.id: ("summary" if c.id in summary_winner_ids else "synopsis")
        for c in ordered
    }

    def _render_from_tiers() -> str | None:
        lines: list[str] = []
        for c in ordered:
            tier = tiers[c.id]
            if tier == "dropped":
                continue
            if tier == "summary":
                lines.append(
                    f"[Episode Turns {c.start_turn_depth}–{c.end_turn_depth}]: {c.summary_text}"
                )
            else:
                lines.append(
                    f"[Episode Turns {c.start_turn_depth}–{c.end_turn_depth} (Synopsis)]: {_chunk_synopsis_fallback(c)}"
                )
        if not lines:
            return None
        return "=== STORY SO FAR (EPISODIC MEMORY) ===\n" + "\n".join(lines)

    rendered = _render_from_tiers()
    if budget_tokens is not None and rendered is not None:
        if budget_tokens <= 0:
            for c in ordered:
                tiers[c.id] = "dropped"
            return None, tiers

        def _cost(txt: str | None) -> int:
            if not txt:
                return 0
            return estimate_messages_tokens([{"role": "system", "content": txt}])

        # Pass 1: Demote lowest-salience oldest 'summary' -> 'synopsis' first, protecting high-salience (>= 8) longest
        demote_order = sorted(
            enumerate(ordered),
            key=lambda pair: (getattr(pair[1], "salience_score", 5) >= 8, pair[0]),
        )
        for _idx, c in demote_order:
            if _cost(rendered) <= budget_tokens:
                break
            if tiers[c.id] == "summary":
                tiers[c.id] = "synopsis"
                rendered = _render_from_tiers()

        # Pass 2: Drop lowest-salience oldest chunks first while protecting high-salience (>= 8) & newest 2 chunks
        protected_recent_ids = {c.id for c in ordered[-2:]} if len(ordered) > 2 else set()
        drop_order = sorted(
            ordered,
            key=lambda c: (
                c.id in protected_recent_ids,
                getattr(c, "salience_score", 5) >= 8,
                getattr(c, "salience_score", 5),
                c.end_turn_depth,
            ),
        )
        for c in drop_order:
            if _cost(rendered) <= budget_tokens:
                break
            if tiers[c.id] != "dropped":
                tiers[c.id] = "dropped"
                rendered = _render_from_tiers()

    return rendered, tiers


def build_zone2_episodic_summary(
    chunks: list[EpisodicChunkRecord],
    *,
    budget_tokens: int | None = None,
    lod_summary_chunks: int | None = None,
    lod_importance_bonus: int | None = None,
) -> str | None:
    """Zone 2: Semi-static episodic summary block with LOD degradation."""
    rendered, _tiers = render_zone2_lod_episodic_summary(
        chunks,
        budget_tokens=budget_tokens,
        lod_summary_chunks=lod_summary_chunks,
        lod_importance_bonus=lod_importance_bonus,
    )
    return rendered


def resolve_effective_recall_prose_budget(
    configured_budget: int,
    *,
    has_user_override: bool = False,
    actor_context_ceiling: int | None = None,
) -> int:
    """Auto-scale Zone 4 recalled prose token budget by actor context window unless user-overridden."""
    base = max(0, int(configured_budget))
    if has_user_override or actor_context_ceiling is None:
        return base
    if actor_context_ceiling >= 64_000:
        return max(base, 1200)
    if actor_context_ceiling >= 32_000:
        return max(base, 900)
    return base


def _clip_text_to_token_cap(prefix: str, text: str, max_tokens: int) -> str:
    """Truncate text on a word boundary so prefix + truncated text fits within max_tokens."""
    if max_tokens <= 0:
        return ""
    if estimate_text_tokens(f"{prefix}{text}") <= max_tokens:
        return text
    if not text:
        return ""

    lo = 0
    hi = len(text)
    best = ""
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = text[:mid].rstrip()
        if candidate and mid < len(text) and not text[mid].isspace():
            last_space = candidate.rfind(" ")
            if last_space > max(12, mid // 2):
                candidate = candidate[:last_space].rstrip()
        probe = f"{prefix}{candidate}..." if candidate else f"{prefix}..."
        if estimate_text_tokens(probe) <= max_tokens:
            best = f"{candidate}..." if candidate else ""
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def pack_recalled_items_to_budget(
    items: Sequence[RecalledMemoryItem],
    token_budget: int,
    *,
    prefer_short_first: bool = False,
) -> list[RecalledMemoryItem]:
    """Best-first two-form (full + short) token budget packer for Zone 4 and Phase 3 recall.

    - When `prefer_short_first=False` (default, Zone 4 prose): Rank 0 is always admitted in 'full' form
      (capped to <= 55% of `token_budget` with a 120-token floor whenever additional items exist so
      Rank 1+ entries retain room), and subsequent items reserve their 'short' 1-line synopsis cost
      first before upgrading.
    - When `prefer_short_first=True` (Phase 3 Cognition): reserves 'short' cost from Rank 0 downward so
      more distinct top matches fit inside tight budgets before upgrading to 'full' with spare tokens.
    """
    if not items or token_budget <= 0:
        return []

    prepared: list[tuple[RecalledMemoryItem, str, int, int]] = []
    for m in items:
        short_txt = (
            m.short_content.strip()
            if (m.short_content and m.short_content.strip())
            else build_short_memory_content(m.title, m.content)
        )
        full_line = f"  - [{m.source_type.upper()}] {m.title}: {m.content}"
        short_line = f"  - [{m.source_type.upper()}] {m.title}: {short_txt}"
        full_cost = max(1, estimate_text_tokens(full_line))
        short_cost = max(1, min(full_cost, estimate_text_tokens(short_line)))
        prepared.append((m, short_txt, full_cost, short_cost))

    if prefer_short_first and len(prepared) > 1:
        first_item, first_short, first_full_cost, first_short_cost = prepared[0]
        admitted: list[tuple[RecalledMemoryItem, str, int, int]] = [
            (first_item, first_short, first_full_cost, first_short_cost)
        ]
        used_short_sum = first_short_cost
        for entry in prepared[1:]:
            _m, _stxt, _fcost, scost = entry
            if used_short_sum + scost <= token_budget:
                admitted.append(entry)
                used_short_sum += scost

        spare_tokens = max(0, token_budget - used_short_sum)
        packed: list[RecalledMemoryItem] = []
        for m, short_txt, full_cost, short_cost in admitted:
            upgrade_delta = max(0, full_cost - short_cost)
            if upgrade_delta <= spare_tokens:
                spare_tokens -= upgrade_delta
                packed.append(
                    m.model_copy(update={"short_content": short_txt, "render_form": "full"})
                )
            else:
                packed.append(
                    m.model_copy(update={"short_content": short_txt, "render_form": "short"})
                )
        return packed

    # Always admit Rank 0 in full form, but cap Rank 0's share when multiple candidates compete
    first_item, first_short, first_full_cost, first_short_cost = prepared[0]
    first_form: Literal["full", "short"] = "full"
    if len(prepared) > 1:
        rank0_cap = min(token_budget, max(120, int(token_budget * 0.55)))
        if first_full_cost > rank0_cap:
            prefix = f"  - [{first_item.source_type.upper()}] {first_item.title}: "
            clipped = _clip_text_to_token_cap(prefix, first_item.content, rank0_cap)
            if clipped and estimate_text_tokens(f"{prefix}{clipped}") >= first_short_cost:
                first_item = first_item.model_copy(update={"content": clipped})
                first_full_cost = max(1, estimate_text_tokens(f"{prefix}{clipped}"))
            else:
                first_form = "short"
                first_full_cost = first_short_cost

    admitted = [
        (first_item, first_short, first_full_cost, first_full_cost)
    ]
    used_short_sum = first_full_cost

    for entry in prepared[1:]:
        _m, _stxt, _fcost, scost = entry
        if used_short_sum + scost <= token_budget:
            admitted.append(entry)
            used_short_sum += scost

    # Upgrade admitted[1:] from short to full in best-first rank order when unreserved budget permits
    spare_tokens = max(0, token_budget - used_short_sum)
    packed = [
        first_item.model_copy(
            update={"short_content": first_short, "render_form": first_form}
        )
    ]
    for m, short_txt, full_cost, short_cost in admitted[1:]:
        upgrade_delta = max(0, full_cost - short_cost)
        if upgrade_delta <= spare_tokens:
            spare_tokens -= upgrade_delta
            packed.append(
                m.model_copy(update={"short_content": short_txt, "render_form": "full"})
            )
        else:
            packed.append(
                m.model_copy(update={"short_content": short_txt, "render_form": "short"})
            )

    return packed


def merge_zone4_recalled_items(
    shared_scene_items: Sequence[RecalledMemoryItem],
    character_recalled_items: Sequence[RecalledMemoryItem],
    *,
    personal_shard_quota: int = 2,
) -> list[RecalledMemoryItem]:
    """Merge shared scene items and character-scoped memories ordered by score with shard protection.

    Deduplicates by memory ID (keeping the higher-scoring entry), protects up to
    `personal_shard_quota` top personal `character_shard` memories against shared-lore
    starvation, and allows the highest-scoring item overall to hold Rank 0 for full-form budget.
    """
    best_by_id: dict[str, tuple[RecalledMemoryItem, bool]] = {}
    for m in character_recalled_items:
        is_personal_shard = m.source_type == "character_shard"
        existing = best_by_id.get(m.id)
        if existing is None or m.score > existing[0].score:
            best_by_id[m.id] = (m, is_personal_shard)
    for m in shared_scene_items:
        existing = best_by_id.get(m.id)
        if existing is None:
            best_by_id[m.id] = (m, False)
        elif m.score > existing[0].score:
            best_by_id[m.id] = (m, existing[1])

    personal_shards: list[RecalledMemoryItem] = []
    other_items: list[RecalledMemoryItem] = []
    for item, is_personal_shard in best_by_id.values():
        if is_personal_shard:
            personal_shards.append(item)
        else:
            other_items.append(item)

    personal_shards.sort(key=lambda x: x.score, reverse=True)
    other_items.sort(key=lambda x: x.score, reverse=True)

    reserved_shards = personal_shards[: max(0, personal_shard_quota)]
    reserved_ids = {m.id for m in reserved_shards}
    remaining_pool = [
        m for m in (*personal_shards[len(reserved_shards) :], *other_items) if m.id not in reserved_ids
    ]
    remaining_pool.sort(key=lambda x: x.score, reverse=True)

    prioritized: list[RecalledMemoryItem] = []
    if reserved_shards and remaining_pool:
        if reserved_shards[0].score >= remaining_pool[0].score:
            prioritized.append(reserved_shards[0])
            prioritized.append(remaining_pool[0])
            prioritized.extend(reserved_shards[1:])
            prioritized.extend(remaining_pool[1:])
        else:
            prioritized.append(remaining_pool[0])
            prioritized.extend(reserved_shards)
            prioritized.extend(remaining_pool[1:])
    else:
        prioritized = [*reserved_shards, *remaining_pool]
    return prioritized


def format_arc_objective_prompt_line(
    arc_objective: CharacterObjective | None,
    *,
    world_timestamp: str | None = None,
    temperament_archetype: str | None = None,
    for_cognition: bool = True,
) -> str:
    """Format a quiet, always-on Arc Objective anchor with optional world clock and CARE vigilance hint."""
    if arc_objective is None:
        if for_cognition:
            return "- Arc Objective: None (no active multi-scene commitment; focus on the immediate scene and core drive)."
        return ""

    deadline_part = (
        f" [Deadline/Condition: {arc_objective.deadline_cue}]"
        if arc_objective.deadline_cue
        else ""
    )
    if not for_cognition:
        return (
            f"    Arc Objective (background compass — do not force into unrelated turns): "
            f"{arc_objective.summary}{deadline_part}\n"
        )

    arch = (temperament_archetype or "balanced").strip().lower()
    if arch in ("paranoiac", "proud_rival"):
        vigilance_hint = (
            "Keep sharp awareness of schedule, leverage, and obstacles, while acting naturally on the immediate scene."
        )
    elif arch == "volatile":
        vigilance_hint = (
            "Pursue with drive when openings appear, without derailing unrelated interactions."
        )
    else:
        vigilance_hint = (
            "Background arc compass — pursue organically when relevant or time-pressured; never force it into unrelated scene beats."
        )
    time_part = (
        f" [Current Time: {describe_world_timestamp(world_timestamp)}]"
        if world_timestamp and world_timestamp.strip()
        else ""
    )
    return (
        f"- Arc Objective: {arc_objective.summary}{deadline_part}{time_part} "
        f"*({vigilance_hint})*"
    )


def build_cognition_witnessed_synopsis_strip(
    episodic_chunks: Sequence[EpisodicChunkRecord],
    branch_turns: Sequence[TurnNodeRecord],
    character_id: str,
    *,
    max_tokens: int = 350,
    join_meta: CharacterJoinMetadata | None = None,
) -> str:
    """Render an epistemically-filtered 1-line synopsis strip of episodes witnessed by `character_id`."""
    if not episodic_chunks or max_tokens <= 0:
        return ""

    ordered = sorted(episodic_chunks, key=lambda c: (c.start_turn_depth, c.end_turn_depth))
    witnessed: list[EpisodicChunkRecord] = [
        chunk
        for chunk in ordered
        if did_character_witness_chunk(chunk, character_id, branch_turns, join_meta)
    ]

    if not witnessed:
        return ""

    entries: list[tuple[int, EpisodicChunkRecord, str]] = [
        (
            idx,
            c,
            f"  - [Turns {c.start_turn_depth}–{c.end_turn_depth}]: {_chunk_synopsis_fallback(c)}",
        )
        for idx, c in enumerate(witnessed)
    ]

    def _total_tokens(items: list[tuple[int, EpisodicChunkRecord, str]]) -> int:
        if not items:
            return 0
        return estimate_text_tokens("\n".join(line for _i, _c, line in items))

    # If over budget, drop lowest-salience oldest chunks first while protecting high-salience & recent chunks
    surviving = list(entries)
    while surviving and _total_tokens(surviving) > max_tokens:
        if len(surviving) == 1:
            break
        # Prefer preserving newest 2 chunks and high-salience (>= 8) chunks before dropping
        total_len = len(surviving)
        drop_idx = min(
            range(total_len),
            key=lambda pos: (
                1 if pos >= total_len - 2 else 0,
                1 if getattr(surviving[pos][1], "salience_score", 5) >= 8 else 0,
                getattr(surviving[pos][1], "salience_score", 5),
                surviving[pos][0],
            ),
        )
        surviving.pop(drop_idx)

    return "\n".join(line for _i, _c, line in surviving)


def build_cognition_recent_turns_tail(
    branch_turns: Sequence[TurnNodeRecord],
    episodic_chunks: Sequence[EpisodicChunkRecord],
    character_id: str,
    *,
    present_characters: Sequence[CharacterRecord],
    character_name_map: Mapping[str, str] | None = None,
    max_turns: int = 3,
    max_tokens: int = 300,
    join_meta: CharacterJoinMetadata | None = None,
) -> str:
    """Render a compact, whisper-filtered tail of up to `max_turns` recent witnessed unsummarized turns."""
    if not branch_turns or max_turns <= 0 or max_tokens <= 0:
        return ""

    max_sum_depth = max((c.end_turn_depth for c in episodic_chunks), default=-1)
    witnessed_recent = [
        t
        for t in branch_turns
        if t.depth_index > max_sum_depth
        and t.actor_id not in ("__arrival__", "__fast_travel__")
        and did_character_witness_turn(t, character_id, join_meta)
    ][-max_turns:]
    if not witnessed_recent:
        return ""

    name_lookup = dict(character_name_map or {})
    name_lookup["__narrator__"] = "Narrator"
    name_lookup["__solo__"] = "Narrator"
    for pc in present_characters:
        name_lookup.setdefault(pc.id, pc.name)

    whisper_roster: list[CharacterRecord] = list(present_characters)
    if whisper_roster:
        seen_ids = {c.id for c in whisper_roster}
        template_char = whisper_roster[0]
        for cid, cname in name_lookup.items():
            if cid not in seen_ids and cid not in ("__narrator__", "__solo__") and cname.strip():
                whisper_roster.append(template_char.model_copy(update={"id": cid, "name": cname}))
                seen_ids.add(cid)

    lines: list[str] = []
    for t in witnessed_recent:
        vis_user, raw_body, speaker_label, _is_rem_mixed = format_turn_exchange_for_character(
            t,
            target_character_id=character_id,
            whisper_roster=whisper_roster,
            character_name_map=name_lookup,
            was_present_fn=was_character_present_on_turn,
        )
        u_clean = " ".join(vis_user.replace("\r", " ").replace("\n", " ").split()).strip()[:120]
        p_clean = " ".join(raw_body.replace("\r", " ").replace("\n", " ").split()).strip()[:160]
        if t.depth_index == 0 and t.user_message == "[Scene Start]":
            lines.append(f"  - [Turn 0 Opening]: {speaker_label}: \"{p_clean}\"")
        else:
            lines.append(
                f"  - [Turn {t.depth_index}]: User: \"{u_clean}\" | {speaker_label}: \"{p_clean}\""
            )

    while len(lines) > 1 and estimate_text_tokens("\n".join(lines)) > max_tokens:
        lines.pop(0)
    return "\n".join(lines)


_build_full_whisper_roster = build_full_whisper_roster


_select_best_chunk_turn_match = select_best_chunk_turn_match


def elevate_compacted_episode_turns(
    *,
    recalled_items: Sequence[RecalledMemoryItem],
    episodic_chunks: Sequence[EpisodicChunkRecord],
    branch_turns: Sequence[TurnNodeRecord],
    queries: Sequence[str],
    mentioned_entities: Sequence[str],
    recent_turn_texts: Sequence[str] | None = None,
    target_character_id: str | None = None,
    present_characters: Sequence[CharacterRecord] | None = None,
    character_name_map: Mapping[str, str] | None = None,
    working_memory_turns: int | None = None,
    is_narrator: bool = False,
    max_user_chars: int = 160,
    max_prose_chars: int = 340,
    join_meta: CharacterJoinMetadata | None = None,
) -> list[RecalledMemoryItem]:
    """Dynamic Turn Elevation + Slotted Witness RAG for compacted episodes and verbatim turn hits.

    Elevates `turn_verbatim`, `event_{turn_id}`, and matching `episodic_chunk` entries directly from
    `branch_turns` (strictly filtered by `did_character_witness_turn` and full-roster whisper
    isolation) so characters recover exact dialogue/commitments cleanly.
    """
    if not recalled_items or not branch_turns:
        return list(recalled_items)

    chunks_by_id = {c.id: c for c in episodic_chunks}
    turns_by_id = {t.id: t for t in branch_turns}
    max_sum_depth = max((c.end_turn_depth for c in episodic_chunks), default=-1)
    wm_limit = (
        working_memory_turns
        if working_memory_turns is not None
        else settings.memory_config.working_memory_turns
    )
    if target_character_id and not is_narrator:
        unsummarized = [
            t
            for t in branch_turns
            if t.depth_index > max_sum_depth
            and did_character_witness_turn(t, target_character_id, join_meta)
        ]
    else:
        unsummarized = [t for t in branch_turns if t.depth_index > max_sum_depth]
    active_wm_ids = {t.id for t in unsummarized[-wm_limit:]}

    token_weights, entity_phrases = extract_context_activations(
        queries, mentioned_entities, recent_turn_texts
    )
    whisper_roster = _build_full_whisper_roster(present_characters, character_name_map)
    name_lookup = dict(character_name_map or {})
    name_lookup["__narrator__"] = "Narrator"
    name_lookup["__solo__"] = "Narrator"
    for pc in present_characters or []:
        name_lookup.setdefault(pc.id, pc.name)

    def _visible_user_text(t: TurnNodeRecord) -> str:
        if is_narrator:
            return t.user_message
        if target_character_id is None:
            return sanitize_history_for_episodic_summary(t.user_message, whisper_roster)
        vis_u, _p, _lbl, _mixed = format_turn_exchange_for_character(
            t,
            target_character_id=target_character_id,
            whisper_roster=whisper_roster,
            character_name_map=name_lookup,
            was_present_fn=was_character_present_on_turn,
        )
        return vis_u

    def _format_clean_exchange(t: TurnNodeRecord) -> tuple[str, str, str]:
        if is_narrator or target_character_id is None:
            vis_u = _visible_user_text(t)
            u_clean = " ".join(vis_u.replace("\r", " ").replace("\n", " ").split()).strip()[:max_user_chars]
            p_clean = " ".join(t.raw_prose.replace("\r", " ").replace("\n", " ").split()).strip()[:max_prose_chars]
            speaker_label = name_lookup.get(t.actor_id, t.actor_id)
            return u_clean, p_clean, speaker_label
        vis_u, raw_body, speaker_label, _mixed = format_turn_exchange_for_character(
            t,
            target_character_id=target_character_id,
            whisper_roster=whisper_roster,
            character_name_map=name_lookup,
            was_present_fn=was_character_present_on_turn,
        )
        u_clean = " ".join(vis_u.replace("\r", " ").replace("\n", " ").split()).strip()[:max_user_chars]
        p_clean = " ".join(raw_body.replace("\r", " ").replace("\n", " ").split()).strip()[:max_prose_chars]
        return u_clean, p_clean, speaker_label

    elevated_list: list[RecalledMemoryItem] = []
    for item in recalled_items:
        direct_tid = extract_turn_id_from_vector_entry_id(item.id, item.source_type)
        if direct_tid is not None and (item.source_type == "turn_verbatim" or item.source_type == "episodic_chunk"):
            matched_turn = turns_by_id.get(direct_tid)
            if matched_turn is None:
                elevated_list.append(item)
                continue
            if (
                not is_narrator
                and target_character_id is not None
                and not did_character_witness_turn(matched_turn, target_character_id, join_meta)
            ):
                continue
            u_clean, p_clean, speaker_label = _format_clean_exchange(matched_turn)
            if not u_clean and not p_clean:
                continue
            user_part = f'User: "{u_clean}" | ' if u_clean else ""
            elevated_full = (
                f'[Elevated Turn {matched_turn.depth_index} Recall — {user_part}{speaker_label}: "{p_clean}"]'
            )
            elevated_short = f'Turn {matched_turn.depth_index} ({speaker_label}): "{p_clean[:110]}"'
            elevated_list.append(
                item.model_copy(
                    update={
                        "content": elevated_full,
                        "short_content": elevated_short,
                    }
                )
            )
            continue

        if item.source_type != "episodic_chunk" or item.id not in chunks_by_id:
            elevated_list.append(item)
            continue

        chunk = chunks_by_id[item.id]
        best_turn = _select_best_chunk_turn_match(
            chunk=chunk,
            branch_turns=branch_turns,
            active_wm_ids=active_wm_ids,
            is_narrator=is_narrator,
            target_character_id=target_character_id,
            join_meta=join_meta,
            visible_user_fn=_visible_user_text,
            entity_phrases=entity_phrases,
            token_weights=token_weights,
            did_witness_fn=did_character_witness_turn,
        )
        if best_turn is None:
            elevated_list.append(item)
            continue
        u_clean, p_clean, speaker_label = _format_clean_exchange(best_turn)
        if not u_clean and not p_clean:
            elevated_list.append(item)
            continue

        base_synopsis = _chunk_synopsis_fallback(chunk)
        user_part = f'User: "{u_clean}" | ' if u_clean else ""
        elevated_full = (
            f"{base_synopsis} "
            f'[Elevated Turn {best_turn.depth_index} Recall — {user_part}{speaker_label}: "{p_clean}"]'
        )
        elevated_short = (
            f'{base_synopsis} [Turn {best_turn.depth_index}: "{p_clean[:85]}"]'
        )
        elevated_list.append(
            item.model_copy(
                update={
                    "content": elevated_full,
                    "short_content": elevated_short,
                }
            )
        )

    return elevated_list
