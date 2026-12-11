"""Clean-room statistical analyzer for campaign prose repetition, clichés, openers, Auto Mode, and impact."""

from __future__ import annotations

from app.schemas.prose_diagnostics import ProseDiagnosticsResponse
from app.schemas.turn import CampaignStateBundle
from app.services.prose_auto_guidance import (
    evaluate_auto_prose_guidance,
    get_active_snoozes,
)
from app.services.prose_diagnostics_core import (
    MATTR_WINDOW_SIZE,
    MAX_CHARS_PER_TURN,
    MAX_HINT_CHARS,
    MAX_SNIPPET_CHARS,
    MIN_TURNS_FOR_DIAGNOSTICS,
    SentenceEntry,
    build_corrective_hints,
    build_proper_noun_tokens,
    clip_text as _clip,
    compute_mattr as _compute_mattr,
    compute_overall_status,
    count_pattern_hits_in_sentences,
    extract_mannerism_hits,
    extract_repeated_phrases,
    extract_sentence_openers,
    extract_turn_sentences_and_tokens,
    normalize_quotes as _normalize_quotes,
    resolve_branch_prose_turns,
    split_sentences_linear as _split_sentences_linear,
    strip_markdown as _strip_markdown,
)
from app.services.prose_diagnostics_impact import build_turn_trend_and_impacts

__all__ = [
    "MATTR_WINDOW_SIZE",
    "MAX_CHARS_PER_TURN",
    "MAX_HINT_CHARS",
    "MAX_SNIPPET_CHARS",
    "MIN_TURNS_FOR_DIAGNOSTICS",
    "_clip",
    "_compute_mattr",
    "_normalize_quotes",
    "_split_sentences_linear",
    "_strip_markdown",
    "analyze_campaign_prose",
    "count_pattern_hits_in_sentences",
    "extract_turn_sentences_and_tokens",
    "resolve_branch_prose_turns",
]


def analyze_campaign_prose(
    bundle: CampaignStateBundle,
    *,
    window: int = 20,
    leaf_turn_id: str | None = None,
) -> ProseDiagnosticsResponse:
    """Run clean-room statistical diagnostics, Auto Mode evaluation, and impact scoring on a branch."""
    resolved_leaf, turns = resolve_branch_prose_turns(
        bundle, window=window, leaf_turn_id=leaf_turn_id
    )
    ws = bundle.campaign.world_settings

    sent_map: dict[str, list[SentenceEntry]] = {}
    token_map: dict[str, list[str]] = {}
    sentences_by_turn = []
    all_tokens: list[str] = []
    total_sentences = 0

    for turn in turns:
        sent_entries, flat_tokens = extract_turn_sentences_and_tokens(turn.raw_prose)
        sent_map[turn.id] = sent_entries
        token_map[turn.id] = flat_tokens
        all_tokens.extend(flat_tokens)
        total_sentences += len(sent_entries)
        sentences_by_turn.append((turn, sent_entries))

    total_words = len(all_tokens)
    mattr = _compute_mattr(all_tokens)
    active_depth = turns[-1].depth_index if turns else 0
    active_snoozes = get_active_snoozes(ws.prose_auto_snoozes or [], active_depth)

    if len(turns) < MIN_TURNS_FOR_DIAGNOSTICS:
        return ProseDiagnosticsResponse(
            campaign_id=bundle.campaign.id,
            leaf_turn_id=resolved_leaf,
            window_requested=window,
            analyzed_turn_count=len(turns),
            total_words=total_words,
            total_sentences=total_sentences,
            lexical_diversity_mattr=mattr,
            overall_status="insufficient_data",
            window_turn_depths=[t.depth_index for t in turns],
            auto_mode_enabled=bool(ws.prose_auto_guidance_enabled),
            auto_sensitivity=ws.prose_auto_sensitivity,
            snoozed_hints=active_snoozes,
        )

    char_names_by_id = {
        cid: c.name for cid, c in bundle.character_records.items() if c.name
    }
    proper_nouns = build_proper_noun_tokens(
        character_names=char_names_by_id.values(),
        location_names=[loc.name for loc in bundle.visible_locations if loc.name],
        persona_name=(
            bundle.campaign.persona_snapshot.name
            if bundle.campaign.persona_snapshot
            else None
        ),
        turns=turns,
    )
    phrases = extract_repeated_phrases(sentences_by_turn, proper_nouns, total_words=total_words)
    mannerisms = extract_mannerism_hits(sentences_by_turn, char_names_by_id)
    openers = extract_sentence_openers(sentences_by_turn)
    hints = build_corrective_hints(
        mannerisms=mannerisms,
        phrases=phrases,
        openers=openers,
        total_words=total_words,
        mattr=mattr,
    )
    status = compute_overall_status(
        phrases=phrases,
        mannerisms=mannerisms,
        openers=openers,
        total_words=total_words,
        mattr=mattr,
    )

    is_active_leaf = (
        leaf_turn_id is None or leaf_turn_id == bundle.campaign.active_leaf_turn_id
    )
    resolved_active_loc = bundle.active_location
    if not is_active_leaf and turns:
        leaf_loc_id = turns[-1].world_snapshot.active_location_id
        resolved_active_loc = next(
            (loc for loc in bundle.visible_locations if loc.id == leaf_loc_id),
            None,
        )

    auto_eval = evaluate_auto_prose_guidance(
        campaign=bundle.campaign,
        turns=turns,
        sent_map=sent_map,
        mannerisms=mannerisms,
        phrases=phrases,
        openers=openers,
        character_records=bundle.character_records,
        visible_locations=bundle.visible_locations,
        active_location=resolved_active_loc,
        present_character_ids=bundle.present_character_ids if is_active_leaf else None,
    )
    window_turn_depths, turn_trend, guidance_impacts = build_turn_trend_and_impacts(
        turns=turns,
        sent_map=sent_map,
        token_map=token_map,
        mannerisms=mannerisms,
        phrases=phrases,
        openers=openers,
        active_auto_hints=auto_eval.active_auto_hints,
        snoozed_hints=auto_eval.active_snoozes,
        cooldown_remaining_by_hint=auto_eval.cooldown_remaining_by_hint,
    )

    return ProseDiagnosticsResponse(
        campaign_id=bundle.campaign.id,
        leaf_turn_id=resolved_leaf,
        window_requested=window,
        analyzed_turn_count=len(turns),
        total_words=total_words,
        total_sentences=total_sentences,
        lexical_diversity_mattr=mattr,
        overall_status=status,
        repeated_phrases=phrases,
        mannerism_hits=mannerisms,
        sentence_openers=openers,
        corrective_hints=hints,
        window_turn_depths=window_turn_depths,
        auto_mode_enabled=bool(ws.prose_auto_guidance_enabled),
        auto_sensitivity=ws.prose_auto_sensitivity,
        active_auto_hints=auto_eval.active_auto_hints,
        snoozed_hints=auto_eval.active_snoozes,
        cooldown_hint_ids=sorted(auto_eval.cooldown_remaining_by_hint.keys()),
        turn_trend=turn_trend,
        guidance_impacts=guidance_impacts,
    )
