"""Deterministic recency-gated Auto Mode selection, snooze/cooldown logic, and summary builder."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal, cast

from app.schemas.character import CharacterRecord
from app.schemas.prose_diagnostics import (
    AppliedProseHintRecord,
    AutoStagedProseHint,
    MannerismHitItem,
    ProseAutoSensitivity,
    ProseAutoSnoozeRecord,
    ProseDiagnosticSeverity,
    ProseVarietySummary,
    RepeatedPhraseItem,
    SentenceOpenerItem,
)
from app.schemas.turn import CampaignRecord, CampaignStateBundle, TurnNodeRecord
from app.schemas.world import LocationNode
from app.services.prose_diagnostics_core import (
    MIN_TURNS_FOR_DIAGNOSTICS,
    SentenceEntry,
    build_character_card_hint_text,
    build_proper_noun_tokens,
    canonical_phrase_hint_id,
    compute_mattr,
    compute_overall_status,
    count_pattern_hits_in_sentences,
    extract_mannerism_hits,
    extract_repeated_phrases,
    extract_sentence_openers,
    extract_turn_sentences_and_tokens,
    filter_generated_prose_turns,
    normalize_prose_hint_id,
    resolve_branch_prose_turns,
    severity_rank,
)
from app.services.prose_diagnostics_scoping import (
    CharacterCardIndex,
    LocationPropIndex,
    build_character_card_ngrams,
    build_location_prop_ngrams,
    filter_turns_for_actor_scope,
    is_character_card_phrase,
    is_location_prop_phrase,
    resolve_candidate_actor_scope,
)

AUTO_GUIDANCE_MAX_HINTS: Final[int] = 3
AUTO_GUIDANCE_MAX_CHARS: Final[int] = 400
AUTO_BREAKER_STREAK: Final[int] = 4
AUTO_BREAKER_MIN_HITS: Final[int] = 3
AUTO_BREAKER_COOLDOWN_TURNS: Final[int] = 5


@dataclass(frozen=True)
class _SensitivitySpec:
    window: int
    min_hits: int
    min_streak: int
    release_clean_streak: int
    release_max_window_hits: int


_SENSITIVITY_SPECS: Final[dict[ProseAutoSensitivity, _SensitivitySpec]] = {
    "gentle": _SensitivitySpec(
        window=6, min_hits=4, min_streak=4, release_clean_streak=2, release_max_window_hits=1
    ),
    "balanced": _SensitivitySpec(
        window=5, min_hits=3, min_streak=3, release_clean_streak=2, release_max_window_hits=1
    ),
    "strict": _SensitivitySpec(
        window=4, min_hits=2, min_streak=2, release_clean_streak=3, release_max_window_hits=1
    ),
}


@dataclass(frozen=True)
class _AutoCandidate:
    hint_id: str
    category: Literal["mannerism", "phrase", "opener"]
    label: str
    target_term: str
    hint_text: str
    severity: ProseDiagnosticSeverity


@dataclass
class AutoEvaluationResult:
    """Computed Auto Mode active hints, active branch snoozes, and cooldown map."""

    active_auto_hints: list[AutoStagedProseHint]
    active_snoozes: list[ProseAutoSnoozeRecord]
    snoozed_hint_ids: list[str]
    cooldown_remaining_by_hint: dict[str, int]


def get_active_snoozes(
    snoozes: Sequence[ProseAutoSnoozeRecord],
    active_depth: int,
) -> list[ProseAutoSnoozeRecord]:
    """Return snooze records active at `active_depth` on the current branch."""
    return [
        s
        for s in snoozes
        if s.snoozed_at_depth <= active_depth < (s.snoozed_at_depth + s.snooze_turns)
    ]


def _evaluate_hint_breaker_and_streak(
    *,
    hint_id: str,
    category: Literal["mannerism", "phrase", "opener"],
    target_term: str,
    turns: list[TurnNodeRecord],
    sent_map: dict[str, list[SentenceEntry]],
) -> tuple[int, int]:
    """Return `(cooldown_remaining_turns, current_guided_streak)` for `hint_id`."""
    n = len(turns)
    if n == 0:
        return 0, 0
    active_gen_idx = n - 1
    guided_block: list[bool] = []
    cooldown_until_idx = -1

    for idx, turn in enumerate(turns):
        if idx <= cooldown_until_idx:
            guided_block = []
            continue
        auto_entry: AppliedProseHintRecord | None = next(
            (
                h
                for h in (turn.pre_turn.applied_prose_hints or [])
                if normalize_prose_hint_id(h.hint_id) == hint_id and h.source == "auto"
            ),
            None,
        )
        if auto_entry is None:
            guided_block = []
            continue

        if auto_entry.avoided_on_turn is not None:
            had_hit = not auto_entry.avoided_on_turn
        else:
            had_hit = (
                count_pattern_hits_in_sentences(
                    category=category,
                    hint_id=hint_id,
                    target_term=target_term,
                    sent_entries=sent_map.get(turn.id, []),
                )
                > 0
            )
        guided_block.append(had_hit)
        if len(guided_block) >= AUTO_BREAKER_STREAK:
            recent_four = guided_block[-AUTO_BREAKER_STREAK:]
            if sum(1 for h in recent_four if h) >= AUTO_BREAKER_MIN_HITS:
                cooldown_until_idx = idx + AUTO_BREAKER_COOLDOWN_TURNS
                guided_block = []
            else:
                guided_block = guided_block[-(AUTO_BREAKER_STREAK - 1) :]

    cooldown_remaining = max(0, cooldown_until_idx - active_gen_idx)
    return cooldown_remaining, len(guided_block)


def _trailing_streak(flags: list[bool], target: bool) -> int:
    streak = 0
    for val in reversed(flags):
        if val is target:
            streak += 1
        else:
            break
    return streak


def _collect_auto_candidates(
    *,
    turns: list[TurnNodeRecord],
    mannerisms: list[MannerismHitItem],
    phrases: list[RepeatedPhraseItem],
    openers: list[SentenceOpenerItem],
) -> tuple[
    list[_AutoCandidate],
    dict[str, tuple[Literal["mannerism", "phrase", "opener"], str, list[str]]],
    dict[str, list[str]],
]:
    candidates: dict[str, _AutoCandidate] = {}
    history_meta: dict[str, tuple[Literal["mannerism", "phrase", "opener"], str, list[str]]] = {}
    persisted_scopes: dict[str, list[str]] = {}

    for m in mannerisms:
        hid = f"mannerism:{m.family_id}"
        candidates[hid] = _AutoCandidate(
            hint_id=hid,
            category="mannerism",
            label=f"{m.family_label} ({m.count}x)",
            target_term=m.family_label,
            hint_text=m.hint_text,
            severity=m.severity,
        )
    for p in phrases:
        hid = canonical_phrase_hint_id(p.phrase)
        candidates[hid] = _AutoCandidate(
            hint_id=hid,
            category="phrase",
            label=f"'{p.phrase}' ({p.count}x)",
            target_term=p.phrase,
            hint_text=p.hint_text,
            severity=p.severity,
        )
    for o in openers:
        hid = f"opener:{o.opener.replace(' ', '_')}"
        candidates[hid] = _AutoCandidate(
            hint_id=hid,
            category="opener",
            label=f"Opener '{o.opener}' ({o.share_pct:.1f}%)",
            target_term=o.opener,
            hint_text=o.hint_text,
            severity=o.severity,
        )

    latest_turn_by_actor: dict[str, TurnNodeRecord] = {}
    for turn in turns:
        if turn.actor_id:
            latest_turn_by_actor[turn.actor_id] = turn
        for h in turn.pre_turn.applied_prose_hints or []:
            if h.source == "auto" and h.category in ("mannerism", "phrase", "opener"):
                cat = cast(Literal["mannerism", "phrase", "opener"], h.category)
                norm_hid = normalize_prose_hint_id(h.hint_id)
                scopes = list(h.scoped_actor_ids or [])
                history_meta[norm_hid] = (cat, h.target_term, scopes)
                if scopes:
                    persisted_scopes[norm_hid] = scopes

    for turn in reversed(list(latest_turn_by_actor.values())):
        for h in turn.pre_turn.applied_prose_hints or []:
            if h.source != "auto" or h.category not in ("mannerism", "phrase", "opener"):
                continue
            norm_hid = normalize_prose_hint_id(h.hint_id)
            if h.scoped_actor_ids and norm_hid not in persisted_scopes:
                persisted_scopes[norm_hid] = list(h.scoped_actor_ids)
            if norm_hid not in candidates and h.hint_text.strip():
                cat = cast(Literal["mannerism", "phrase", "opener"], h.category)
                candidates[norm_hid] = _AutoCandidate(
                    hint_id=norm_hid,
                    category=cat,
                    label=h.label or h.target_term or norm_hid,
                    target_term=h.target_term,
                    hint_text=h.hint_text.strip(),
                    severity="medium",
                )

    return list(candidates.values()), history_meta, persisted_scopes


def _score_auto_candidate(
    cand: _AutoCandidate,
    *,
    turns: list[TurnNodeRecord],
    sent_map: dict[str, list[SentenceEntry]],
    spec: _SensitivitySpec,
    snoozed_set: set[str],
    persisted_scopes: dict[str, list[str]],
    loc_index: LocationPropIndex | None,
    card_index: CharacterCardIndex | None,
    present_set: set[str] | None,
    cooldown_remaining_by_hint: dict[str, int],
) -> tuple[tuple[int, int, int, str], AutoStagedProseHint] | None:
    if cand.category == "phrase" and loc_index is not None and is_location_prop_phrase(cand.target_term, loc_index):
        return None

    all_turn_counts = [
        count_pattern_hits_in_sentences(
            category=cand.category,
            hint_id=cand.hint_id,
            target_term=cand.target_term,
            sent_entries=sent_map.get(t.id, []),
        )
        for t in turns
    ]
    scoped_actors = resolve_candidate_actor_scope(turns, all_turn_counts)
    if not scoped_actors and sum(all_turn_counts) == 0:
        scoped_actors = list(persisted_scopes.get(cand.hint_id, []))
    relevant_turns = filter_turns_for_actor_scope(turns, scoped_actors)
    if not relevant_turns:
        return None

    cooldown_rem, streak = _evaluate_hint_breaker_and_streak(
        hint_id=cand.hint_id,
        category=cand.category,
        target_term=cand.target_term,
        turns=relevant_turns,
        sent_map=sent_map,
    )
    if cooldown_rem > 0:
        cooldown_remaining_by_hint[cand.hint_id] = cooldown_rem
        return None
    if cand.hint_id in snoozed_set:
        return None

    is_char_card = (
        cand.category == "phrase"
        and card_index is not None
        and is_character_card_phrase(cand.target_term, card_index, scoped_actors)
    )
    eff_window = spec.window + (1 if is_char_card else 0)
    eff_min_hits = spec.min_hits + (1 if is_char_card else 0)
    eff_min_streak = spec.min_streak + (1 if is_char_card else 0)

    turn_hits = [
        count_pattern_hits_in_sentences(
            category=cand.category,
            hint_id=cand.hint_id,
            target_term=cand.target_term,
            sent_entries=sent_map.get(t.id, []),
        )
        > 0
        for t in relevant_turns
    ]
    recent_slice = turn_hits[-eff_window:]
    window_hits = sum(1 for h in recent_slice if h)
    hit_streak = _trailing_streak(turn_hits, True)
    clean_streak = _trailing_streak(turn_hits, False)
    hit_last_two = any(turn_hits[-2:])

    was_active_parent = any(
        normalize_prose_hint_id(h.hint_id) == cand.hint_id and h.source == "auto"
        for h in (relevant_turns[-1].pre_turn.applied_prose_hints or [])
    )
    released = (
        clean_streak >= spec.release_clean_streak
        and window_hits <= spec.release_max_window_hits
    )
    activated = hit_last_two and (window_hits >= eff_min_hits or hit_streak >= eff_min_streak)
    if not (activated or (was_active_parent and not released)):
        return None

    if present_set is not None and scoped_actors:
        if not (
            (set(scoped_actors) & present_set)
            or "__narrator__" in scoped_actors
            or "__solo__" in scoped_actors
        ):
            return None

    if hit_streak >= eff_min_streak:
        reason = f"{hit_streak} turns in a row"
    elif activated:
        reason = f"{window_hits} of last {len(recent_slice)} turns"
    else:
        reason = "Monitoring until clean streak"

    hint_text = (
        build_character_card_hint_text(cand.target_term)
        if is_char_card
        else cand.hint_text
    )
    recency_score = sum(idx + 1 for idx, hit in enumerate(turn_hits[-6:]) if hit)
    sort_key = (severity_rank(cand.severity), -recency_score, -window_hits, cand.hint_id)
    return (
        sort_key,
        AutoStagedProseHint(
            hint_id=cand.hint_id,
            category=cand.category,
            label=cand.label,
            target_term=cand.target_term,
            hint_text=hint_text,
            severity=cand.severity,
            trigger_reason=reason,
            guided_streak=streak,
            scoped_actor_ids=scoped_actors,
            is_character_card_term=is_char_card,
        ),
    )


def evaluate_auto_prose_guidance(
    *,
    campaign: CampaignRecord,
    turns: list[TurnNodeRecord],
    sent_map: dict[str, list[SentenceEntry]],
    mannerisms: list[MannerismHitItem],
    phrases: list[RepeatedPhraseItem],
    openers: list[SentenceOpenerItem],
    character_records: dict[str, CharacterRecord] | None = None,
    visible_locations: Sequence[LocationNode] | None = None,
    active_location: LocationNode | None = None,
    present_character_ids: Sequence[str] | None = None,
) -> AutoEvaluationResult:
    """Evaluate recency- and actor-scoped Auto Mode hints, snoozes, and cooldowns."""
    ws = campaign.world_settings
    active_depth = turns[-1].depth_index if turns else 0
    active_snoozes = get_active_snoozes(ws.prose_auto_snoozes or [], active_depth)
    snoozed_ids = [normalize_prose_hint_id(s.hint_id) for s in active_snoozes]

    if not ws.prose_auto_guidance_enabled or not turns:
        return AutoEvaluationResult(
            active_auto_hints=[],
            active_snoozes=active_snoozes,
            snoozed_hint_ids=snoozed_ids,
            cooldown_remaining_by_hint={},
        )

    spec = _SENSITIVITY_SPECS[ws.prose_auto_sensitivity]
    candidates, history_meta, persisted_scopes = _collect_auto_candidates(
        turns=turns, mannerisms=mannerisms, phrases=phrases, openers=openers
    )
    cand_by_id = {c.hint_id: c for c in candidates}
    snoozed_set = set(snoozed_ids)

    cooldown_remaining_by_hint: dict[str, int] = {}
    for hid, (cat, term, scopes) in history_meta.items():
        if hid in cand_by_id:
            continue
        rel_turns = filter_turns_for_actor_scope(turns, scopes)
        rem, _ = _evaluate_hint_breaker_and_streak(
            hint_id=hid, category=cat, target_term=term, turns=rel_turns, sent_map=sent_map
        )
        if rem > 0:
            cooldown_remaining_by_hint[hid] = rem

    loc_index = (
        build_location_prop_ngrams(visible_locations or [], turns, active_location=active_location)
        if (visible_locations is not None or active_location is not None)
        else None
    )
    card_index = (
        build_character_card_ngrams(character_records)
        if character_records
        else None
    )
    present_set = set(present_character_ids) if present_character_ids is not None else None

    scored: list[tuple[tuple[int, int, int, str], AutoStagedProseHint]] = []
    for cand in candidates:
        res = _score_auto_candidate(
            cand,
            turns=turns,
            sent_map=sent_map,
            spec=spec,
            snoozed_set=snoozed_set,
            persisted_scopes=persisted_scopes,
            loc_index=loc_index,
            card_index=card_index,
            present_set=present_set,
            cooldown_remaining_by_hint=cooldown_remaining_by_hint,
        )
        if res is not None:
            scored.append(res)

    scored.sort(key=lambda pair: pair[0])
    selected: list[AutoStagedProseHint] = []
    used_chars = 0
    for _, item in scored:
        text = item.hint_text.strip()
        if not text:
            continue
        added_len = (1 if used_chars > 0 else 0) + len(text)
        if used_chars + added_len > AUTO_GUIDANCE_MAX_CHARS:
            continue
        selected.append(item)
        used_chars += added_len
        if len(selected) >= AUTO_GUIDANCE_MAX_HINTS:
            break

    return AutoEvaluationResult(
        active_auto_hints=selected,
        active_snoozes=active_snoozes,
        snoozed_hint_ids=snoozed_ids,
        cooldown_remaining_by_hint=cooldown_remaining_by_hint,
    )


def build_prose_variety_summary_from_turns(
    *,
    campaign: CampaignRecord,
    branch_turns: Sequence[TurnNodeRecord],
    character_records: dict[str, CharacterRecord],
    visible_locations: Sequence[LocationNode],
    present_character_ids: Sequence[str] | None = None,
    active_location: LocationNode | None = None,
    window: int = 20,
) -> ProseVarietySummary:
    """Compute a lightweight ProseVarietySummary directly from in-memory branch turns."""
    turns = filter_generated_prose_turns(branch_turns, window=window)
    ws = campaign.world_settings
    active_depth = turns[-1].depth_index if turns else 0
    active_snoozes = get_active_snoozes(ws.prose_auto_snoozes or [], active_depth)
    snoozed_ids = [normalize_prose_hint_id(s.hint_id) for s in active_snoozes]

    sent_map: dict[str, list[SentenceEntry]] = {}
    all_tokens: list[str] = []
    for turn in turns:
        sent_entries, flat_tokens = extract_turn_sentences_and_tokens(turn.raw_prose)
        sent_map[turn.id] = sent_entries
        all_tokens.extend(flat_tokens)

    total_words = len(all_tokens)
    mattr = compute_mattr(all_tokens)

    if len(turns) < MIN_TURNS_FOR_DIAGNOSTICS:
        return ProseVarietySummary(
            overall_status="insufficient_data",
            finding_count=0,
            analyzed_turn_count=len(turns),
            lexical_diversity_mattr=mattr,
            auto_mode_enabled=bool(ws.prose_auto_guidance_enabled),
            auto_sensitivity=ws.prose_auto_sensitivity,
            active_auto_hints=[],
            cooldown_hint_ids=[],
            snoozed_hint_ids=snoozed_ids,
        )

    char_names_by_id = {cid: c.name for cid, c in character_records.items() if c.name}
    proper_nouns = build_proper_noun_tokens(
        character_names=char_names_by_id.values(),
        location_names=[loc.name for loc in visible_locations if loc.name],
        persona_name=campaign.persona_snapshot.name if campaign.persona_snapshot else None,
        turns=turns,
    )
    sentences_by_turn = [(t, sent_map[t.id]) for t in turns]
    phrases = extract_repeated_phrases(sentences_by_turn, proper_nouns, total_words=total_words)
    mannerisms = extract_mannerism_hits(sentences_by_turn, char_names_by_id)
    openers = extract_sentence_openers(sentences_by_turn)
    status = compute_overall_status(
        phrases=phrases,
        mannerisms=mannerisms,
        openers=openers,
        total_words=total_words,
        mattr=mattr,
    )
    auto_eval = evaluate_auto_prose_guidance(
        campaign=campaign,
        turns=turns,
        sent_map=sent_map,
        mannerisms=mannerisms,
        phrases=phrases,
        openers=openers,
        character_records=character_records,
        visible_locations=visible_locations,
        active_location=active_location,
        present_character_ids=present_character_ids,
    )
    return ProseVarietySummary(
        overall_status=status,
        finding_count=len(phrases) + len(mannerisms) + len(openers),
        analyzed_turn_count=len(turns),
        lexical_diversity_mattr=mattr,
        auto_mode_enabled=bool(ws.prose_auto_guidance_enabled),
        auto_sensitivity=ws.prose_auto_sensitivity,
        active_auto_hints=auto_eval.active_auto_hints,
        cooldown_hint_ids=sorted(auto_eval.cooldown_remaining_by_hint.keys()),
        snoozed_hint_ids=auto_eval.snoozed_hint_ids,
    )


def build_prose_variety_summary(
    bundle: CampaignStateBundle,
    *,
    window: int = 20,
    leaf_turn_id: str | None = None,
) -> ProseVarietySummary:
    """Compute a lightweight ProseVarietySummary from a full CampaignStateBundle."""
    _, turns = resolve_branch_prose_turns(bundle, window=window, leaf_turn_id=leaf_turn_id)
    is_active_leaf = (
        leaf_turn_id is None or leaf_turn_id == bundle.campaign.active_leaf_turn_id
    )
    return build_prose_variety_summary_from_turns(
        campaign=bundle.campaign,
        branch_turns=turns,
        character_records=bundle.character_records,
        visible_locations=bundle.visible_locations,
        present_character_ids=bundle.present_character_ids if is_active_leaf else None,
        active_location=bundle.active_location if is_active_leaf else None,
        window=window,
    )
