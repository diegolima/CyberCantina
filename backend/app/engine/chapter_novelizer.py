"""Novel chapter transcript preparation, streaming novelization, and metadata synthesis."""

from __future__ import annotations

from dataclasses import dataclass
import contextlib
import inspect
import logging
from collections.abc import AsyncIterator

from app.config import ModelProfile, settings
from app.engine.llm_client import LLMClient, llm_client
from app.prompts.defaults import (
    DEFAULT_CHAPTER_METADATA_SYSTEM,
    DEFAULT_CHAPTER_NOVELIZER_SYSTEM,
    PROMPT_KEY_CHAPTER_METADATA,
    PROMPT_KEY_CHAPTER_NOVELIZER,
)
from app.prompts.renderer import render_template
from app.schemas.actor_identity import resolve_turn_pov_actor_id
from app.schemas.chapter import (
    ChapterEstimateResponse,
    ChapterLengthPreset,
    ChapterMetadataLLMOutput,
    ChapterPovMode,
    ChapterTagStreamFilter,
    strip_chapter_reasoning_tags,
)
from app.schemas.turn import CampaignStateBundle, SYNTHETIC_WAYPOINT_ACTORS, TurnNodeRecord
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.engine.chapter_novelizer")

_CHARS_PER_TOKEN = 4
_DEFAULT_PROMPT_OVERHEAD_TOKENS = 480
_CONTINUITY_TAIL_CHARS = 1200


def estimate_text_tokens(text: str) -> int:
    """Rough conservative token estimate (~4 chars/token)."""
    if not text:
        return 0
    return max(1, (len(text) + _CHARS_PER_TOKEN - 1) // _CHARS_PER_TOKEN)


def _clean_user_turn_message(msg: str) -> tuple[str, bool]:
    """Strip outer `[cue]` brackets if present and normalize whitespace; return (text, is_cue)."""
    trimmed = (msg or "").strip()
    if not trimmed:
        return "", False
    if trimmed.startswith("[") and trimmed.endswith("]") and len(trimmed) > 2:
        inner = trimmed[1:-1].strip()
        return inner, True
    return trimmed, False


def _resolve_persona_label(bundle: CampaignStateBundle) -> tuple[str, str]:
    snap = bundle.campaign.persona_snapshot
    if snap and snap.name.strip():
        pronouns = snap.pronouns.strip() if getattr(snap, "pronouns", None) else ""
        return snap.name.strip(), pronouns
    pov_id = getattr(bundle.campaign, "active_pov_actor_id", None)
    pov_rec = bundle.character_records.get(pov_id) if pov_id else None
    if pov_rec and pov_rec.name.strip():
        pronouns = pov_rec.pronouns.strip() if getattr(pov_rec, "pronouns", None) else ""
        return pov_rec.name.strip(), pronouns
    return "the protagonist", ""


def _resolve_turn_pov_identity(
    turn: TurnNodeRecord,
    bundle: CampaignStateBundle,
) -> tuple[str, str, str]:
    """Return `(resolved_pov_id, display_name, pronouns)` for `turn`."""
    eff_pov_id = (
        resolve_turn_pov_actor_id(
            getattr(turn, "pov_actor_id", None),
            persona_character_id=bundle.campaign.persona_character_id,
        )
        or ""
    )
    snap = bundle.campaign.persona_snapshot
    if (
        eff_pov_id
        and eff_pov_id == bundle.campaign.persona_character_id
        and snap is not None
        and snap.name.strip()
    ):
        return eff_pov_id, snap.name.strip(), (getattr(snap, "pronouns", None) or "").strip()
    rec = bundle.character_records.get(eff_pov_id) if eff_pov_id else None
    if rec is not None and rec.name.strip():
        return eff_pov_id, rec.name.strip(), (getattr(rec, "pronouns", None) or "").strip()
    fb_name, fb_pronouns = _resolve_persona_label(bundle)
    return eff_pov_id or fb_name, fb_name, fb_pronouns


def _collect_distinct_povs(
    turns: list[TurnNodeRecord],
    bundle: CampaignStateBundle,
) -> list[tuple[str, str, str]]:
    seen: set[str] = set()
    ordered: list[tuple[str, str, str]] = []
    for turn in turns:
        pov_key, pov_name, pov_pronouns = _resolve_turn_pov_identity(turn, bundle)
        if pov_key not in seen:
            seen.add(pov_key)
            ordered.append((pov_key, pov_name, pov_pronouns))
    return ordered


def _resolve_speaker_label(turn: TurnNodeRecord, bundle: CampaignStateBundle) -> str:
    if turn.actor_id == "__narrator__":
        return "Narrator"
    if turn.actor_id == "__arrival__":
        return "Scene Transition"
    if turn.actor_id == "__fast_travel__":
        return "Fast Move"
    rec = bundle.character_records.get(turn.actor_id)
    if rec and rec.name:
        return rec.name
    if turn.post_turn and turn.post_turn.character_names:
        name = turn.post_turn.character_names.get(turn.actor_id)
        if name:
            return name
    return "Companion"


def _resolve_location_name(location_id: str, bundle: CampaignStateBundle) -> str:
    for loc in bundle.visible_locations:
        if loc.id == location_id:
            return loc.name
    if bundle.active_location and bundle.active_location.id == location_id:
        return bundle.active_location.name
    return ""


@dataclass
class TranscriptBlock:
    turn_id: str
    depth_index: int
    text: str
    tokens: int


def build_chapter_transcript_blocks(
    turns: list[TurnNodeRecord],
    bundle: CampaignStateBundle,
) -> list[TranscriptBlock]:
    """Build clean chronological scene transcript blocks free of cognition, whispers, and dice banners."""
    distinct_povs = _collect_distinct_povs(turns, bundle)
    is_multi_pov = len(distinct_povs) > 1
    blocks: list[TranscriptBlock] = []
    prev_loc_id: str | None = None
    prev_pov_key: str | None = None

    for turn in turns:
        pov_key, pov_name, pov_pronouns = _resolve_turn_pov_identity(turn, bundle)
        loc_id = turn.world_snapshot.active_location_id
        loc_name = _resolve_location_name(loc_id, bundle)
        timestamp = (turn.world_snapshot.world_timestamp or "").strip()
        lines: list[str] = []

        if is_multi_pov and pov_key != prev_pov_key:
            pronoun_hint = f" ({pov_pronouns})" if pov_pronouns else ""
            if prev_pov_key is None:
                lines.append(f"[Active POV: {pov_name}{pronoun_hint}]")
            else:
                lines.append(f"[Viewpoint Shift -> Active POV: {pov_name}{pronoun_hint}]")
            prev_pov_key = pov_key

        if turn.depth_index == 0:
            header_parts = ["[Opening Scene]"]
            if loc_name:
                header_parts.append(f"Location: {loc_name}")
            if timestamp:
                header_parts.append(f"Time: {timestamp}")
            lines.append(" | ".join(header_parts))
            prose = strip_chapter_reasoning_tags(turn.raw_prose)
            if prose:
                lines.append(prose)
        elif turn.actor_id in SYNTHETIC_WAYPOINT_ACTORS:
            if turn.actor_id == "__fast_travel__":
                loc_label = loc_name or "a destination"
                lines.append(f"[Fast Move -> {loc_label}]")
            else:
                arrival_cards = turn.post_turn.first_visit_cards if turn.post_turn else []
                card_summaries = [
                    f"{c.title}: {c.description.strip()}"
                    for c in arrival_cards
                    if c.description and c.description.strip()
                ]
                loc_label = loc_name or "a new area"
                if card_summaries:
                    lines.append(f"[Scene Transition -> {loc_label}] " + " ".join(card_summaries))
                else:
                    lines.append(f"[Scene Transition -> {loc_label}]")
        else:
            if prev_loc_id and loc_id != prev_loc_id and loc_name:
                loc_header = f"[Location Shift: {loc_name}" + (f" · {timestamp}]" if timestamp else "]")
                lines.append(loc_header)
            user_text, is_cue = _clean_user_turn_message(turn.user_message)
            if user_text:
                if is_cue:
                    lines.append(f"(Scene direction: {user_text})")
                else:
                    lines.append(f"{pov_name}: {user_text}")
            speaker = _resolve_speaker_label(turn, bundle)
            prose = strip_chapter_reasoning_tags(turn.raw_prose)
            if prose:
                lines.append(f"{speaker} / Scene: {prose}")
            if turn.post_turn and turn.post_turn.first_visit_cards:
                for card in turn.post_turn.first_visit_cards:
                    if card.description and card.description.strip():
                        lines.append(f"[Setting detail — {card.title}: {card.description.strip()}]")

        prev_loc_id = loc_id
        block_text = "\n".join(line for line in lines if line.strip()).strip()
        if block_text:
            blocks.append(
                TranscriptBlock(
                    turn_id=turn.id,
                    depth_index=turn.depth_index,
                    text=block_text,
                    tokens=estimate_text_tokens(block_text),
                )
            )
    return blocks


def _pov_directive(
    pov_mode: ChapterPovMode,
    bundle: CampaignStateBundle,
    *,
    turns: list[TurnNodeRecord] | None = None,
) -> str:
    distinct_povs = _collect_distinct_povs(turns, bundle) if turns else []
    if len(distinct_povs) > 1:
        names = ", ".join(name for _, name, _ in distinct_povs)
        if pov_mode == "first_person":
            return (
                f"This chapter rotates across multiple active viewpoints ({names}). "
                "Write in 1st-person past tense anchored in whichever `[Active POV: ...]` / "
                "`[Viewpoint Shift -> Active POV: ...]` character leads each section, separating "
                "viewpoint transitions with `* * *`."
            )
        if pov_mode == "second_person":
            return (
                f"This chapter spans multiple viewpoints ({names}). "
                "Address the currently active POV character indicated by `[Active POV: ...]` / "
                "`[Viewpoint Shift -> Active POV: ...]` as 'you', marking viewpoint shifts cleanly "
                "with `* * *` so it is always clear whose perspective leads."
            )
        return (
            f"This chapter spans multiple rotating viewpoints ({names}). "
            "Write in 3rd-person limited past tense, anchoring each section tightly in the "
            "character named at each `[Active POV: ...]` / `[Viewpoint Shift -> Active POV: ...]` "
            "marker and separating viewpoint shifts with `* * *`."
        )

    if len(distinct_povs) == 1:
        _, persona_name, pronouns = distinct_povs[0]
    else:
        persona_name, pronouns = _resolve_persona_label(bundle)
    pronoun_hint = f" ({pronouns})" if pronouns else ""
    if pov_mode == "first_person":
        return (
            f"Write in 1st-person past tense from {persona_name}'s perspective ('I'/'me'), "
            "translating 2nd-person 'you' prompts into first-person experience."
        )
    if pov_mode == "second_person":
        return (
            "Write in 2nd-person past or present narrative addressing the player protagonist as 'you' "
            "while depicting companions in 3rd person."
        )
    return (
        f"Write in 3rd-person limited past tense, referring to the player protagonist as "
        f"{persona_name}{pronoun_hint} rather than 2nd-person 'you'."
    )


def _length_directive(length_preset: ChapterLengthPreset) -> str:
    if length_preset == "concise":
        return "Keep the prose brisk and focused (roughly 500–900 words), tightening repetitive beats while preserving all key dialogue and plot turns."
    if length_preset == "detailed":
        return "Write rich, unhurried literary prose (roughly 1,800–3,200 words) with full sensory texture, body language, and scene atmosphere."
    return "Write balanced, evocative chapter prose (roughly 1,000–1,800 words) giving key dialogue and turning points room to breathe."


def _steering_directive(steering_note: str) -> str:
    cleaned = (steering_note or "").strip()
    if not cleaned:
        return ""
    return f"- Author Direction: {cleaned}\n"


def _compute_input_budget(effective_context_size: int, chapter_max_tokens: int) -> int:
    # Reserve output tokens + system prompt + continuity buffer
    return max(1024, effective_context_size - chapter_max_tokens - _DEFAULT_PROMPT_OVERHEAD_TOKENS)


def _partition_blocks_by_budget(
    blocks: list[TranscriptBlock],
    input_budget: int,
) -> list[list[TranscriptBlock]]:
    """Partition transcript blocks into contiguous chunks fitting within `input_budget`."""
    if not blocks:
        return []
    safe_budget = max(512, input_budget)
    chunks: list[list[TranscriptBlock]] = []
    current: list[TranscriptBlock] = []
    current_tokens = 0

    for block in blocks:
        # Clamp oversized single block safely so partitioning always terminates cleanly
        effective_block = block
        if block.tokens > safe_budget:
            max_chars = safe_budget * _CHARS_PER_TOKEN
            truncated = block.text[: max(200, max_chars - 32)] + "\n[...scene excerpt condensed...]"
            effective_block = TranscriptBlock(
                turn_id=block.turn_id,
                depth_index=block.depth_index,
                text=truncated,
                tokens=estimate_text_tokens(truncated),
            )
        if current and current_tokens + effective_block.tokens > safe_budget:
            chunks.append(current)
            current = [effective_block]
            current_tokens = effective_block.tokens
        else:
            current.append(effective_block)
            current_tokens += effective_block.tokens

    if current:
        chunks.append(current)
    return chunks


def estimate_chapter_generation(
    turns: list[TurnNodeRecord],
    bundle: CampaignStateBundle,
    *,
    chapter_profile: ModelProfile,
    chapter_max_tokens: int,
    pov_mode: ChapterPovMode = "third_person",
    length_preset: ChapterLengthPreset = "standard",
    steering_note: str = "",
) -> ChapterEstimateResponse:
    """Estimate input tokens and multi-chunk count for a contiguous turn span."""
    effective_ctx = int(chapter_profile.context_size or 12288)
    input_budget = _compute_input_budget(effective_ctx, chapter_max_tokens)
    blocks = build_chapter_transcript_blocks(turns, bundle)
    total_transcript_tokens = sum(b.tokens for b in blocks)
    steering_overhead = estimate_text_tokens(steering_note)
    estimated_input = total_transcript_tokens + steering_overhead + _DEFAULT_PROMPT_OVERHEAD_TOKENS
    chunks = _partition_blocks_by_budget(blocks, max(512, input_budget - 350))
    will_chunk = total_transcript_tokens > input_budget and len(chunks) > 1
    chunk_count = len(chunks) if will_chunk else 1
    return ChapterEstimateResponse(
        start_turn_id=turns[0].id,
        end_turn_id=turns[-1].id,
        start_turn_depth=turns[0].depth_index,
        end_turn_depth=turns[-1].depth_index,
        turn_count=len(turns),
        estimated_input_tokens=estimated_input,
        input_budget_tokens=input_budget,
        will_chunk=will_chunk,
        chunk_count=chunk_count,
        effective_context_size=effective_ctx,
        chapter_max_tokens=chapter_max_tokens,
    )


def build_offline_chapter_prose(
    turns: list[TurnNodeRecord],
    bundle: CampaignStateBundle,
    *,
    chapter_number: int,
) -> tuple[str, str, str]:
    """Deterministic fallback chapter prose, title, and summary when offline fallback is enabled."""
    blocks = build_chapter_transcript_blocks(turns, bundle)
    paragraphs = [b.text for b in blocks if b.text.strip()]
    prose = "\n\n".join(paragraphs) if paragraphs else "The events of this chapter unfolded quietly."
    loc_name = _resolve_location_name(turns[-1].world_snapshot.active_location_id, bundle) or "the Frontier"
    title = f"Through {loc_name}" if turns[-1].depth_index > 0 else f"Chapter {chapter_number}"
    summary = (
        f"Turns #{turns[0].depth_index}–#{turns[-1].depth_index} unfold across {loc_name}."
    )
    return prose, title, summary


def _fallback_metadata_from_prose(
    prose: str,
    turns: list[TurnNodeRecord],
    bundle: CampaignStateBundle,
    *,
    chapter_number: int,
) -> tuple[str, str]:
    loc_name = _resolve_location_name(turns[-1].world_snapshot.active_location_id, bundle) or "the Scene"
    first_sentence = ""
    for line in prose.splitlines():
        stripped = line.strip().strip("*#>- ")
        if len(stripped) >= 24:
            dot = stripped.find(".")
            first_sentence = stripped[: dot + 1] if 20 <= dot <= 180 else stripped[:160]
            break
    title = f"Shadows of {loc_name}" if loc_name else f"Chapter {chapter_number}"
    summary = first_sentence or f"Events from Turn #{turns[0].depth_index} to Turn #{turns[-1].depth_index} unfold in {loc_name}."
    return title[:120], summary[:280]


def _build_chapter_stream_kwargs(
    client: LLMClient,
    chapter_profile: ModelProfile,
) -> dict[str, object]:
    kwargs: dict[str, object] = {
        "profile": chapter_profile,
        "disable_reasoning": True,
    }
    try:
        sig = inspect.signature(client.stream_chat)
        has_varkw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        if has_varkw or "apply_samplers" in sig.parameters:
            kwargs["apply_samplers"] = True
        if has_varkw or "long_form" in sig.parameters:
            kwargs["long_form"] = True
    except (ValueError, TypeError):
        pass
    return kwargs


async def stream_chapter_novelization(
    turns: list[TurnNodeRecord],
    bundle: CampaignStateBundle,
    *,
    world_name: str,
    chapter_number: int,
    chapter_profile: ModelProfile,
    clerk_profile: ModelProfile,
    chapter_max_tokens: int,
    resolved_prompts: dict[str, str],
    pov_mode: ChapterPovMode = "third_person",
    length_preset: ChapterLengthPreset = "standard",
    steering_note: str = "",
    routing_prompt_addendum: str = "",
    existing_title: str = "",
    keep_existing_title: bool = False,
    llm: LLMClient | None = None,
) -> AsyncIterator[dict[str, object]]:
    """Stream literary novel prose (single-pass or auto multi-chunk) then synthesize Clerk metadata."""
    client = llm or llm_client
    blocks = build_chapter_transcript_blocks(turns, bundle)
    effective_ctx = int(chapter_profile.context_size or 12288)
    input_budget = _compute_input_budget(effective_ctx, chapter_max_tokens)
    total_transcript_tokens = sum(b.tokens for b in blocks)

    raw_novel_template = (
        resolved_prompts.get(PROMPT_KEY_CHAPTER_NOVELIZER) or DEFAULT_CHAPTER_NOVELIZER_SYSTEM
    )
    combined_steering = "\n".join(
        p for p in (steering_note.strip(), routing_prompt_addendum.strip()) if p
    )
    system_prompt = render_template(
        raw_novel_template,
        world_name=world_name or "this world",
        pov_directive=_pov_directive(pov_mode, bundle, turns=turns),
        length_directive=_length_directive(length_preset),
        steering_directive=_steering_directive(combined_steering),
    )

    will_chunk = total_transcript_tokens > input_budget and len(blocks) > 1
    chunks = _partition_blocks_by_budget(blocks, max(512, input_budget - 350)) if will_chunk else [blocks]
    if not chunks:
        chunks = [[]]

    all_parts: list[str] = []
    total_chunks = len(chunks)

    for idx, chunk_blocks in enumerate(chunks):
        if total_chunks > 1:
            yield {
                "event": "phase",
                "phase": "drafting_chunk",
                "chunk_index": idx + 1,
                "chunk_total": total_chunks,
                "detail": f"Drafting section {idx + 1} of {total_chunks}...",
            }
        else:
            yield {
                "event": "phase",
                "phase": "drafting",
                "chunk_index": 1,
                "chunk_total": 1,
                "detail": "Writing novel chapter...",
            }

        transcript_text = "\n\n".join(b.text for b in chunk_blocks)
        continuity_note = ""
        if total_chunks > 1 and idx > 0 and all_parts:
            tail = "".join(all_parts)[-_CONTINUITY_TAIL_CHARS:].strip()
            continuity_note = (
                f"\n\n=== PREVIOUS SECTION ENDING (CONTINUE SEAMLESSLY FROM HERE) ===\n{tail}\n"
            )
            section_instruction = (
                f"Continue the chapter seamlessly for section {idx + 1} of {total_chunks}. "
                "Do not repeat events from the previous section ending or add a chapter header."
            )
        elif total_chunks > 1:
            section_instruction = (
                f"Write section 1 of {total_chunks} for Chapter {chapter_number}, ending smoothly at a natural transition."
            )
        else:
            section_instruction = (
                f"Adapt the following transcript into Chapter {chapter_number} of the campaign novel."
            )

        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": (
                    f"{section_instruction}"
                    f"{continuity_note}\n\n"
                    f"=== SCENE TRANSCRIPT (Turns #{chunk_blocks[0].depth_index if chunk_blocks else 0}"
                    f"–#{chunk_blocks[-1].depth_index if chunk_blocks else 0}) ===\n"
                    f"{transcript_text}"
                ),
            },
        ]

        if idx > 0:
            sep = "\n\n"
            all_parts.append(sep)
            yield {"event": "delta", "text": sep}

        tag_filter = ChapterTagStreamFilter()
        chap_stream_kwargs = _build_chapter_stream_kwargs(client, chapter_profile)
        async with contextlib.aclosing(client.stream_chat(messages, **chap_stream_kwargs)) as stream:  # type: ignore[arg-type]
            async for raw_delta in stream:
                clean_delta = tag_filter.feed(raw_delta)
                if clean_delta:
                    all_parts.append(clean_delta)
                    yield {"event": "delta", "text": clean_delta}
        tail_clean = tag_filter.flush()
        if tail_clean:
            all_parts.append(tail_clean)
            yield {"event": "delta", "text": tail_clean}

    final_prose = strip_chapter_reasoning_tags("".join(all_parts))
    if not final_prose:
        if settings.allow_offline_fallback:
            final_prose, fb_title, fb_summary = build_offline_chapter_prose(
                turns, bundle, chapter_number=chapter_number
            )
            yield {"event": "delta", "text": final_prose}
            yield {
                "event": "metadata",
                "title": existing_title.strip() if (keep_existing_title and existing_title.strip()) else fb_title,
                "summary": fb_summary,
            }
            yield {"event": "complete", "novel_prose": final_prose}
            return
        raise RuntimeError("Novelizer returned empty prose.")

    yield {
        "event": "phase",
        "phase": "metadata",
        "chunk_index": total_chunks,
        "chunk_total": total_chunks,
        "detail": "Generating chapter title & summary...",
    }

    meta_prompt = resolved_prompts.get(PROMPT_KEY_CHAPTER_METADATA) or DEFAULT_CHAPTER_METADATA_SYSTEM
    excerpt = final_prose if len(final_prose) <= 6000 else (final_prose[:3500] + "\n...\n" + final_prose[-2000:])
    final_title = existing_title.strip() if (keep_existing_title and existing_title.strip()) else ""
    final_summary = ""

    try:
        meta_out = await client.complete_structured(
            [
                {"role": "system", "content": meta_prompt},
                {
                    "role": "user",
                    "content": (
                        f"Chapter {chapter_number} (Turns #{turns[0].depth_index}–#{turns[-1].depth_index}):\n\n"
                        f"{excerpt}"
                    ),
                },
            ],
            ChapterMetadataLLMOutput,
            profile=clerk_profile,
            max_tokens=256,
            temperature=0.3,
            required_properties=["title", "summary"],
        )
        if not final_title:
            final_title = meta_out.title
        final_summary = meta_out.summary
    except Exception as exc:
        logger.warning(
            "Chapter metadata synthesis failed for chapter %d (%s); using deterministic fallback.",
            chapter_number,
            sanitize_log_value(type(exc).__name__),
        )
        fb_title, fb_summary = _fallback_metadata_from_prose(
            final_prose, turns, bundle, chapter_number=chapter_number
        )
        if not final_title:
            final_title = fb_title
        final_summary = fb_summary

    yield {
        "event": "metadata",
        "title": final_title,
        "summary": final_summary,
    }
    yield {
        "event": "complete",
        "novel_prose": final_prose,
        "title": final_title,
        "summary": final_summary,
    }
