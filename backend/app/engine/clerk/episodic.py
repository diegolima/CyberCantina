"""Episodic chunk witnesses, salience scoring, and structured LLM chunk summarization."""

from __future__ import annotations

import re

from app.config import (
    ModelProfile,
    settings,
)
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.engine.telemetry import telemetry_phase_scope
from app.engine.mentions import (
    build_full_whisper_roster,
    sanitize_history_for_episodic_summary,
)
from app.engine.phase2_context import did_character_witness_turn_physically
from app.prompts import (
    get_default_prompt,
    render_template,
)
from app.schemas.character import CharacterJoinMetadata, CharacterRecord
from app.schemas.turn import (
    EpisodicChunkLLMOutput,
    ExtractedCharacterMemory,
    NON_CHARACTER_ACTORS,
    TurnNodeRecord,
)
from collections.abc import Mapping, Sequence

def _resolve_summarize_fn():
    import sys

    for mod_name in ("app.engine.phase4_clerk", "app.engine.phase5_clerk"):
        mod = sys.modules.get(mod_name)
        if mod and hasattr(mod, "summarize_turn_chunk") and mod.summarize_turn_chunk is not summarize_turn_chunk:
            return mod.summarize_turn_chunk
    return summarize_turn_chunk


def compute_episodic_chunk_witnesses(
    turns: Sequence[TurnNodeRecord],
    join_metas: Mapping[str, CharacterJoinMetadata] | None = None,
) -> list[str]:
    """Return ordered list of character IDs who witnessed turns in the chunk, honoring join cutoffs."""
    candidate_ids: list[str] = []
    seen: set[str] = set()
    for t in turns:
        if t.pov_actor_id and t.pov_actor_id not in NON_CHARACTER_ACTORS and t.pov_actor_id not in seen:
            seen.add(t.pov_actor_id)
            candidate_ids.append(t.pov_actor_id)
        if t.actor_id and t.actor_id not in NON_CHARACTER_ACTORS and t.actor_id not in seen:
            seen.add(t.actor_id)
            candidate_ids.append(t.actor_id)
        if (
            t.character_state
            and t.character_state.character_id not in NON_CHARACTER_ACTORS
            and t.character_state.character_id not in seen
        ):
            seen.add(t.character_state.character_id)
            candidate_ids.append(t.character_state.character_id)
        for cid in (t.character_states or {}):
            if cid and cid not in NON_CHARACTER_ACTORS and cid not in seen:
                seen.add(cid)
                candidate_ids.append(cid)

    witnesses: list[str] = []
    chunk_start_depth = turns[0].depth_index if turns else 0
    for cid in candidate_ids:
        jm = (join_metas or {}).get(cid)
        if (
            jm is not None
            and jm.entry_mode == "arrived"
            and chunk_start_depth <= jm.joined_at_depth
        ):
            continue
        if (
            jm is not None
            and jm.entry_mode == "present_for_stay"
            and jm.witness_from_depth is not None
            and chunk_start_depth < jm.witness_from_depth
        ):
            continue
        if any(did_character_witness_turn_physically(t, cid, jm) for t in turns):
            witnesses.append(cid)
    return witnesses


def compute_episodic_chunk_salience(
    turns: Sequence[TurnNodeRecord],
    extracted_memories: Sequence[ExtractedCharacterMemory] | None = None,
) -> int:
    """Compute deterministic narrative salience score (1-10) for an episodic chunk from turn telemetry."""
    if not turns:
        return 5
    score = 5

    # +2 if any turn in the slice had a Critical Success or Critical Failure roll outcome
    has_crit_roll = False
    for t in turns:
        if t.pre_turn.resolved_roll and t.pre_turn.resolved_roll.outcome_tier in (
            "Critical Success",
            "Critical Failure",
        ):
            has_crit_roll = True
            break
        for r in (t.pre_turn.character_rolls or {}).values():
            if r.outcome_tier in ("Critical Success", "Critical Failure"):
                has_crit_roll = True
                break
        if has_crit_roll:
            break
    if has_crit_roll:
        score += 2

    # +2 if any turn produced a transformative personal memory or shattered composure (<= 0.35)
    high_sig = {"trauma", "betrayal", "vow", "bonding"}
    has_transformative = False
    if extracted_memories:
        for m in extracted_memories:
            if m.significance in high_sig:
                has_transformative = True
                break
    if not has_transformative:
        for t in turns:
            if t.post_turn and t.post_turn.character_memories:
                if any(m.significance in high_sig for m in t.post_turn.character_memories):
                    has_transformative = True
                    break
            all_snaps = [t.character_state, *(t.character_states or {}).values()]
            for snap in all_snaps:
                if snap and snap.care_state and snap.care_state.composure <= 0.35:
                    has_transformative = True
                    break
            if has_transformative:
                break
    if has_transformative:
        score += 2

    # +1 if any turn involved a spatial location transition or secret persona disclosure
    has_transition_or_secret = False
    prev_loc_id: str | None = None
    for t in turns:
        if t.pre_turn.revealed_persona_keys:
            has_transition_or_secret = True
            break
        if t.post_turn and t.post_turn.transition_type != "stay":
            has_transition_or_secret = True
            break
        cur_loc_id = t.world_snapshot.active_location_id
        if prev_loc_id is not None and cur_loc_id != prev_loc_id:
            has_transition_or_secret = True
            break
        prev_loc_id = cur_loc_id
    if has_transition_or_secret:
        score += 1

    return max(1, min(10, score))


def _derive_fallback_episodic_fields(
    turns: Sequence[TurnNodeRecord],
    summary_text: str,
) -> EpisodicChunkLLMOutput:
    """Derive deterministic title, 1-line synopsis, and keywords from a summary string and turn slice."""
    start_d = turns[0].depth_index if turns else 0
    end_d = turns[-1].depth_index if turns else 0
    clean_sum = " ".join(summary_text.replace("\r", " ").replace("\n", " ").split()).strip()

    # Extract first sentence for 1-line synopsis
    first_sent = clean_sum.split(". ")[0].strip()
    if first_sent and not first_sent.endswith((".", "!", "?")):
        first_sent += "."
    synopsis = first_sent[:200] if first_sent else clean_sum[:200]

    # Collect entity keywords from turns
    kws: list[str] = []
    seen_kw: set[str] = set()
    for t in turns:
        for ent in t.pre_turn.mentioned_entities:
            c = ent.strip()
            if c and c.lower() not in seen_kw:
                seen_kw.add(c.lower())
                kws.append(c)
        for fl in t.world_snapshot.scene_flags[-2:]:
            c = fl.strip()
            if c and c.lower() not in seen_kw:
                seen_kw.add(c.lower())
                kws.append(c)
    title = f"Episode Turns {start_d}–{end_d}"
    if kws:
        title = f"{kws[0]} (Turns {start_d}–{end_d})"[:80]

    return EpisodicChunkLLMOutput(
        title=title,
        synopsis_text=synopsis,
        summary_text=clean_sum,
        keywords=kws[:6],
    )


def _build_episodic_transcript(
    turns: list[TurnNodeRecord],
    character: CharacterRecord | None,
    name_lookup: dict[str, str],
    whisper_roster: list[CharacterRecord],
) -> str:
    """Format an episodic slice with full-roster whisper sanitization."""
    transcript_lines: list[str] = []
    fallback_name = character.name if character is not None else "Narrator"
    for t in turns:
        speaker_label = (
            "Narrator"
            if t.actor_id in ("__narrator__", "__solo__")
            else name_lookup.get(t.actor_id, fallback_name)
        )
        flags_str = (
            f" [Flags: {', '.join(t.world_snapshot.scene_flags[-3:])}]"
            if t.world_snapshot.scene_flags
            else ""
        )
        sanitized_u = sanitize_history_for_episodic_summary(t.user_message, whisper_roster)
        transcript_lines.append(
            f"Turn {t.depth_index}{flags_str} | User: {sanitized_u}\n{speaker_label}: {t.raw_prose}"
        )
    return "\n".join(transcript_lines)


async def summarize_turn_chunk(
    turns: list[TurnNodeRecord],
    character: CharacterRecord | None,
    profile: ModelProfile | None = None,
    prompt_template: str | None = None,
    character_name_map: dict[str, str] | None = None,
) -> str:
    """Summarize a slice of working memory turns into an objective storyline episodic paragraph."""
    name_lookup = character_name_map or (
        {character.id: character.name} if character is not None else {}
    )
    whisper_roster = build_full_whisper_roster(
        [character] if character is not None else [], name_lookup
    )
    transcript = _build_episodic_transcript(turns, character, name_lookup, whisper_roster)
    system_prompt = render_template(
        prompt_template or get_default_prompt("clerk_episodic_summary_system")
    )
    clerk_prof = profile or settings.clerk_profile
    try:
        with telemetry_phase_scope("phase5_clerk", "Episodic Compaction"):
            summary = await llm_client.complete_text(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": transcript},
                ],
                profile=clerk_prof,
                temperature=0.2,
                max_tokens=256,
            )
        if summary.strip():
            return summary.strip()
    except Exception:
        if not settings.allow_offline_fallback:
            raise

    # Deterministic fallback episodic compression focused on objective actions & state
    start_d = turns[0].depth_index
    end_d = turns[-1].depth_index
    snippets: list[str] = []
    for t in turns:
        u_short = (
            sanitize_history_for_episodic_summary(t.user_message, whisper_roster)
            .strip()
            .replace("\n", " ")[:70]
        )
        if t.post_turn and t.post_turn.notable_event_summary:
            outcome_short = t.post_turn.notable_event_summary.strip()[:80]
            snippets.append(f"[T{t.depth_index}] {outcome_short}")
        else:
            c_short = t.cognition.plan.strip()[:70] or t.cognition.want.strip()[:70]
            snippets.append(f"[T{t.depth_index}] Action: '{u_short}' -> {c_short}")
    return f"Turns {start_d}–{end_d} summary: " + " | ".join(snippets[:4])


_ORIGINAL_SUMMARIZE_TURN_CHUNK = summarize_turn_chunk


async def summarize_turn_chunk_structured(
    turns: list[TurnNodeRecord],
    character: CharacterRecord | None,
    profile: ModelProfile | None = None,
    prompt_template: str | None = None,
    character_name_map: dict[str, str] | None = None,
) -> EpisodicChunkLLMOutput:
    """Produce a structured EpisodicChunkLLMOutput (title, 1-line synopsis, full summary, keywords).

    Preserves seamless compatibility if tests monkeypatch `summarize_turn_chunk` or `complete_text`.
    """
    resolved_fn = _resolve_summarize_fn()
    if resolved_fn is not _ORIGINAL_SUMMARIZE_TURN_CHUNK:
        raw_summary = await resolved_fn(
            turns,
            character,
            profile=profile,
            prompt_template=prompt_template,
            character_name_map=character_name_map,
        )
        return _derive_fallback_episodic_fields(turns, raw_summary)

    name_lookup = character_name_map or (
        {character.id: character.name} if character is not None else {}
    )
    whisper_roster = build_full_whisper_roster(
        [character] if character is not None else [], name_lookup
    )
    transcript = _build_episodic_transcript(turns, character, name_lookup, whisper_roster)
    system_prompt = render_template(
        prompt_template or get_default_prompt("clerk_episodic_summary_system")
    )
    clerk_prof = profile or settings.clerk_profile
    try:
        with telemetry_phase_scope("phase5_clerk", "Episodic Compaction"):
            structured = await llm_client.complete_structured(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": transcript},
                ],
                EpisodicChunkLLMOutput,
                profile=clerk_prof,
                temperature=0.2,
                max_tokens=320,
                required_properties=list(EpisodicChunkLLMOutput.model_fields.keys()),
            )
        if structured.summary_text.strip():
            fallback_fields = _derive_fallback_episodic_fields(turns, structured.summary_text)
            return EpisodicChunkLLMOutput(
                title=structured.title or fallback_fields.title,
                synopsis_text=structured.synopsis_text or fallback_fields.synopsis_text,
                summary_text=structured.summary_text,
                keywords=structured.keywords or fallback_fields.keywords,
            )
    except ContentFilterBlockedError:
        raise
    except Exception:
        pass

    raw_summary = await resolved_fn(
        turns,
        character,
        profile=profile,
        prompt_template=prompt_template,
        character_name_map=character_name_map,
    )
    return _derive_fallback_episodic_fields(turns, raw_summary)


_THOUGHT_TAG_NAMES = ("think", "thought", "reasoning", "scratchpad")
_STRICT_HTML_TAG_RE = re.compile(
    r"</?[a-zA-Z][a-zA-Z0-9:-]{0,32}(?:\s[^<>\r\n]{0,200})?/?>"
)


def _strip_thought_blocks_linear(text: str) -> str:
    """Remove leaked chain-of-thought XML blocks using linear scanning (ReDoS-safe)."""
    out = text
    for tag in _THOUGHT_TAG_NAMES:
        open_tok = f"<{tag}>"
        close_tok = f"</{tag}>"
        while True:
            low = out.lower()
            start = low.find(open_tok)
            if start == -1:
                break
            end = low.find(close_tok, start + len(open_tok))
            if end == -1:
                out = out[:start].rstrip()
                break
            out = (out[:start] + out[end + len(close_tok) :]).strip()
    return out


def _sanitize_bookmark_summary(text: str) -> str:
    """Normalize LLM single-turn summary into clean 1-line plain text without quotes/bullets."""
    cleaned = _strip_thought_blocks_linear(text or "")
    cleaned = _STRICT_HTML_TAG_RE.sub("", cleaned)
    cleaned = " ".join(cleaned.replace("\r", " ").replace("\n", " ").split()).strip()
    while cleaned and cleaned[0] in "-•*★":
        cleaned = cleaned[1:].strip()
    if len(cleaned) >= 2 and (
        (cleaned[0] == '"' and cleaned[-1] == '"')
        or (cleaned[0] == "'" and cleaned[-1] == "'")
    ):
        cleaned = cleaned[1:-1].strip()
    return cleaned[:400]


def _format_turn_speaker_label(
    turn: TurnNodeRecord,
    character_name_map: dict[str, str] | None = None,
) -> str:
    if turn.actor_id == "__narrator__":
        return "Narrator"
    if turn.actor_id == "__solo__":
        return "Solo Scene"
    if turn.actor_id == "__arrival__":
        return "Scene Arrival"
    if turn.actor_id == "__fast_travel__":
        return "Fast Move"
    if character_name_map and turn.actor_id in character_name_map:
        return character_name_map[turn.actor_id]
    return "Character"


def _fallback_turn_bookmark_summary(
    turn: TurnNodeRecord,
    *,
    character_name_map: dict[str, str] | None = None,
    location_name: str | None = None,
) -> str:
    """Deterministic 1-sentence turn summary fallback when offline fallback is enabled."""
    if turn.post_turn and turn.post_turn.notable_event_summary:
        cleaned = _sanitize_bookmark_summary(turn.post_turn.notable_event_summary)
        if cleaned:
            return cleaned

    prose_clean = " ".join(
        (turn.raw_prose or "").replace("*", "").replace("\r", " ").replace("\n", " ").split()
    ).strip()
    if prose_clean:
        dot_idx = prose_clean.find(". ")
        sentence = prose_clean[: dot_idx + 1] if 0 < dot_idx < 180 else prose_clean[:160]
        if sentence and sentence[-1] not in ".!?":
            sentence += "."
        return _sanitize_bookmark_summary(sentence)

    speaker = _format_turn_speaker_label(turn, character_name_map)
    plan = " ".join((turn.cognition.plan or "").split()).strip()
    if plan:
        text = f"{speaker} acted ({plan[:140]})."
        return _sanitize_bookmark_summary(text)

    msg = " ".join((turn.user_message or "").split()).strip()
    if msg:
        loc_suffix = f" at {location_name}" if location_name else ""
        return _sanitize_bookmark_summary(f"Exchange{loc_suffix}: {msg[:140]}.")

    return f"Turn #{turn.depth_index} scene beat."


async def summarize_turn_for_bookmark(
    turn: TurnNodeRecord,
    *,
    previous_turn: TurnNodeRecord | None = None,
    characters: Sequence[CharacterRecord] | None = None,
    character_name_map: dict[str, str] | None = None,
    location_name: str | None = None,
    previous_location_name: str | None = None,
    profile: ModelProfile | None = None,
    prompt_template: str | None = None,
) -> str:
    """Summarize a single turn in 1 concise sentence for bookmark notes, with parent-turn context."""
    char_list = list(characters or [])
    sections: list[str] = []

    if previous_turn is not None:
        prev_speaker = _format_turn_speaker_label(previous_turn, character_name_map)
        prev_loc = (
            previous_location_name
            or previous_turn.world_snapshot.active_location_id
            or "Unknown Location"
        )
        if previous_turn.depth_index == 0:
            prev_prompt = "[Opening Scene]"
        elif previous_turn.actor_id == "__arrival__":
            prev_prompt = "[Map Move]"
        elif previous_turn.actor_id == "__fast_travel__":
            prev_prompt = "[Fast Move]"
        else:
            prev_prompt = sanitize_history_for_episodic_summary(
                previous_turn.user_message, char_list
            ).strip() or "[Narrator Cue]"
        prev_prose = " ".join((previous_turn.raw_prose or "").split()).strip()
        if len(prev_prose) > 700:
            prev_prose = prev_prose[:697] + "..."
        sections.append(
            "<previous_turn_context>\n"
            f"Note: Read-only context from Turn #{previous_turn.depth_index} ({prev_loc}) "
            "to disambiguate names, pronouns, and objects. Do NOT summarize this turn.\n"
            f"User: {prev_prompt}\n"
            f"{prev_speaker}: {prev_prose}\n"
            "</previous_turn_context>"
        )

    target_speaker = _format_turn_speaker_label(turn, character_name_map)
    target_loc = location_name or turn.world_snapshot.active_location_id or "Unknown Location"
    target_user = sanitize_history_for_episodic_summary(
        turn.user_message, char_list
    ).strip() or "[Narrator Cue]"
    target_prose = " ".join((turn.raw_prose or "").split()).strip()
    if len(target_prose) > 2500:
        target_prose = target_prose[:2497] + "..."

    sections.append(
        "<target_turn>\n"
        f"Turn #{turn.depth_index} | Location: {target_loc}\n"
        f"User: {target_user}\n"
        f"{target_speaker}: {target_prose}\n"
        "</target_turn>"
    )

    user_content = "\n\n".join(sections)
    system_prompt = render_template(
        prompt_template or get_default_prompt("clerk_turn_bookmark_summary_system")
    )
    clerk_prof = profile or settings.clerk_profile

    try:
        with telemetry_phase_scope("phase5_clerk", "Turn Bookmark Summary"):
            raw = await llm_client.complete_text(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content},
                ],
                profile=clerk_prof,
                temperature=0.2,
                max_tokens=120,
            )
        cleaned = _sanitize_bookmark_summary(raw)
        if cleaned:
            return cleaned
    except ContentFilterBlockedError:
        raise
    except Exception:
        if not settings.allow_offline_fallback:
            raise

    return _fallback_turn_bookmark_summary(
        turn,
        character_name_map=character_name_map,
        location_name=location_name,
    )
