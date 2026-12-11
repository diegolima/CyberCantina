"""Deterministic per-turn attribution, branch trends, and before/after effectiveness scoring."""

from __future__ import annotations

from typing import cast

from app.schemas.prose_diagnostics import (
    AppliedProseHintRecord,
    AutoStagedProseHint,
    DiagnosticCategory,
    MannerismHitItem,
    ProseAutoSnoozeRecord,
    ProseFindingImpactItem,
    ProseHintSource,
    ProseImpactStatus,
    ProseImpactVerdict,
    ProseTurnTrendPoint,
    RepeatedPhraseItem,
    SentenceOpenerItem,
)
from app.schemas.turn import TurnNodeRecord
from app.services.prose_diagnostics_core import (
    SentenceEntry,
    canonical_phrase_hint_id,
    compute_mattr,
    count_pattern_hits_in_sentences,
    extract_turn_sentences_and_tokens,
    normalize_prose_hint_id,
)


def evaluate_applied_hints_against_prose(
    applied_hints: list[AppliedProseHintRecord],
    raw_prose: str,
) -> list[AppliedProseHintRecord]:
    """Deterministically evaluate whether each applied diagnostic hint was avoided in `raw_prose`."""
    if not applied_hints:
        return []
    sent_entries, _ = extract_turn_sentences_and_tokens(raw_prose)
    evaluated: list[AppliedProseHintRecord] = []
    for hint in applied_hints:
        if hint.category == "diversity":
            evaluated.append(hint.model_copy(update={"avoided_on_turn": None}))
            continue
        hits = count_pattern_hits_in_sentences(
            category=hint.category,
            hint_id=hint.hint_id,
            target_term=hint.target_term,
            sent_entries=sent_entries,
        )
        evaluated.append(hint.model_copy(update={"avoided_on_turn": hits == 0}))
    return evaluated


def _turn_guidance_flags(turn: TurnNodeRecord) -> tuple[bool, bool]:
    applied = turn.pre_turn.applied_prose_hints or []
    auto_texts = {
        h.hint_text.strip().lower()
        for h in applied
        if h.source == "auto" and h.hint_text.strip()
    }
    raw_lines = [
        ln.strip().lower()
        for ln in (turn.pre_turn.prose_guidance or "").splitlines()
        if ln.strip()
    ]
    has_unattributed_manual = any(ln not in auto_texts for ln in raw_lines)
    has_manual = any(h.source == "manual" for h in applied) or has_unattributed_manual
    has_auto = any(h.source == "auto" for h in applied)
    return has_manual, has_auto


def _compute_impact_verdict(
    *,
    status: ProseImpactStatus,
    before_hits: int,
    before_turns: int,
    after_hits: int,
    after_turns: int,
    guided_count: int,
) -> ProseImpactVerdict:
    if status == "cooldown":
        return "low_effect"
    if after_turns < 2 and not (guided_count >= 2 and after_hits == 0):
        return "evaluating"
    if before_turns == 0 or before_hits == 0:
        if after_hits == 0:
            return "effective"
        if after_hits >= 2:
            return "low_effect"
        return "evaluating"

    before_rate = before_hits / before_turns
    after_rate = after_hits / after_turns
    reduction = (before_rate - after_rate) / before_rate
    if after_hits == 0 or reduction >= 0.50:
        return "effective"
    if reduction >= 0.15:
        return "improving"
    return "low_effect"


def _build_turn_trend(
    *,
    turns: list[TurnNodeRecord],
    sent_map: dict[str, list[SentenceEntry]],
    token_map: dict[str, list[str]],
    patterns: list[tuple[DiagnosticCategory, str, str]],
) -> tuple[list[ProseTurnTrendPoint], list[float]]:
    trend: list[ProseTurnTrendPoint] = []
    rolling_mattrs: list[float] = []
    for idx, turn in enumerate(turns):
        sent_entries = sent_map.get(turn.id, [])
        hit_count = sum(
            count_pattern_hits_in_sentences(
                category=cat,
                hint_id=hid,
                target_term=term,
                sent_entries=sent_entries,
            )
            for cat, hid, term in patterns
        )
        rolling_tokens: list[str] = []
        for t in turns[max(0, idx - 2) : idx + 1]:
            rolling_tokens.extend(token_map.get(t.id, []))
        rolling_mattr = compute_mattr(rolling_tokens)
        rolling_mattrs.append(rolling_mattr)
        has_manual, has_auto = _turn_guidance_flags(turn)
        applied = turn.pre_turn.applied_prose_hints or []
        trend.append(
            ProseTurnTrendPoint(
                turn_id=turn.id,
                depth_index=turn.depth_index,
                hit_count=hit_count,
                rolling_mattr=rolling_mattr,
                has_manual_guidance=has_manual,
                has_auto_guidance=has_auto,
                applied_hint_ids=[normalize_prose_hint_id(h.hint_id) for h in applied],
                avoided_hint_ids=[
                    normalize_prose_hint_id(h.hint_id) for h in applied if h.avoided_on_turn is True
                ],
            )
        )
    return trend, rolling_mattrs


def _infer_category_and_term(
    hint_id: str,
    term_by_id: dict[str, tuple[DiagnosticCategory, str]],
) -> tuple[DiagnosticCategory, str]:
    if hint_id in term_by_id:
        return term_by_id[hint_id]
    if ":" in hint_id:
        prefix, suffix = hint_id.split(":", 1)
        if prefix in ("mannerism", "phrase", "opener", "diversity"):
            return cast(DiagnosticCategory, prefix), suffix.replace("_", " ")
        return "phrase", suffix.replace("_", " ")
    return "phrase", hint_id.replace("_", " ")


def _collect_impact_metadata(
    *,
    turns: list[TurnNodeRecord],
    active_auto_hints: list[AutoStagedProseHint],
    snoozed_hints: list[ProseAutoSnoozeRecord],
    cooldown_remaining_by_hint: dict[str, int],
    patterns: list[tuple[DiagnosticCategory, str, str]],
) -> dict[str, dict[str, object]]:
    meta: dict[str, dict[str, object]] = {}
    term_by_id = {hid: (cat, term) for cat, hid, term in patterns}

    for idx, turn in enumerate(turns):
        for h in turn.pre_turn.applied_prose_hints or []:
            norm_hid = normalize_prose_hint_id(h.hint_id)
            entry = meta.setdefault(
                norm_hid,
                {
                    "category": h.category,
                    "label": h.label or h.target_term or norm_hid,
                    "target_term": h.target_term,
                    "source": h.source,
                    "first_idx": idx,
                    "guided_depths": [],
                    "hit_while_guided_depths": [],
                    "scoped_actor_ids": [],
                },
            )
            if h.label:
                entry["label"] = h.label
            if h.target_term:
                entry["target_term"] = h.target_term
            entry["source"] = h.source
            if h.scoped_actor_ids:
                entry["scoped_actor_ids"] = list(h.scoped_actor_ids)
            cast(list[int], entry["guided_depths"]).append(turn.depth_index)
            if h.avoided_on_turn is False:
                cast(list[int], entry["hit_while_guided_depths"]).append(turn.depth_index)

    for ah in active_auto_hints:
        norm_hid = normalize_prose_hint_id(ah.hint_id)
        entry = meta.setdefault(
            norm_hid,
            {
                "category": ah.category,
                "label": ah.label,
                "target_term": ah.target_term,
                "source": "auto",
                "first_idx": None,
                "guided_depths": [],
                "hit_while_guided_depths": [],
                "scoped_actor_ids": list(ah.scoped_actor_ids),
            },
        )
        entry["label"] = ah.label
        entry["target_term"] = ah.target_term
        if ah.scoped_actor_ids:
            entry["scoped_actor_ids"] = list(ah.scoped_actor_ids)

    for raw_hid in cooldown_remaining_by_hint:
        hid = normalize_prose_hint_id(raw_hid)
        if hid not in meta:
            cat, term = _infer_category_and_term(hid, term_by_id)
            meta[hid] = {
                "category": cat,
                "label": term or hid,
                "target_term": term,
                "source": "auto",
                "first_idx": None,
                "guided_depths": [],
                "hit_while_guided_depths": [],
                "scoped_actor_ids": [],
            }

    for sn in snoozed_hints:
        hid = normalize_prose_hint_id(sn.hint_id)
        if hid not in meta:
            cat, term = _infer_category_and_term(hid, term_by_id)
            meta[hid] = {
                "category": cat,
                "label": sn.label or term or hid,
                "target_term": term,
                "source": "auto",
                "first_idx": None,
                "guided_depths": [],
                "hit_while_guided_depths": [],
                "scoped_actor_ids": [],
            }
    return meta


def build_turn_trend_and_impacts(
    *,
    turns: list[TurnNodeRecord],
    sent_map: dict[str, list[SentenceEntry]],
    token_map: dict[str, list[str]],
    mannerisms: list[MannerismHitItem],
    phrases: list[RepeatedPhraseItem],
    openers: list[SentenceOpenerItem],
    active_auto_hints: list[AutoStagedProseHint],
    snoozed_hints: list[ProseAutoSnoozeRecord],
    cooldown_remaining_by_hint: dict[str, int],
) -> tuple[list[int], list[ProseTurnTrendPoint], list[ProseFindingImpactItem]]:
    """Compute per-turn repetition trend and before/after effectiveness items for the window."""
    patterns: list[tuple[DiagnosticCategory, str, str]] = [
        ("mannerism", f"mannerism:{m.family_id}", m.family_label) for m in mannerisms
    ]
    patterns.extend(
        ("phrase", canonical_phrase_hint_id(p.phrase), p.phrase) for p in phrases
    )
    patterns.extend(
        ("opener", f"opener:{o.opener.replace(' ', '_')}", o.opener) for o in openers
    )

    window_turn_depths = [t.depth_index for t in turns]
    finding_ids = {hid for _, hid, _ in patterns}
    trend_patterns = list(patterns)
    trend_ids = set(finding_ids)
    for turn in turns:
        for h in turn.pre_turn.applied_prose_hints or []:
            if h.category not in ("mannerism", "phrase", "opener"):
                continue
            norm_hid = normalize_prose_hint_id(h.hint_id)
            if norm_hid in trend_ids:
                continue
            term = h.target_term.strip()
            if not term:
                _, term = _infer_category_and_term(norm_hid, {})
            trend_patterns.append((h.category, norm_hid, term))
            trend_ids.add(norm_hid)

    trend, rolling_mattrs = _build_turn_trend(
        turns=turns, sent_map=sent_map, token_map=token_map, patterns=trend_patterns
    )
    norm_cooldowns = {
        normalize_prose_hint_id(hid): rem for hid, rem in cooldown_remaining_by_hint.items()
    }
    meta = _collect_impact_metadata(
        turns=turns,
        active_auto_hints=active_auto_hints,
        snoozed_hints=snoozed_hints,
        cooldown_remaining_by_hint=norm_cooldowns,
        patterns=patterns,
    )

    active_auto_ids = {normalize_prose_hint_id(h.hint_id) for h in active_auto_hints}
    snoozed_ids = {normalize_prose_hint_id(s.hint_id) for s in snoozed_hints}

    def _turn_has_hit(idx: int, cat: DiagnosticCategory, hid: str, term: str) -> bool:
        if cat == "diversity":
            return rolling_mattrs[idx] < 0.56
        return (
            count_pattern_hits_in_sentences(
                category=cat,
                hint_id=hid,
                target_term=term,
                sent_entries=sent_map.get(turns[idx].id, []),
            )
            > 0
        )

    impacts: list[ProseFindingImpactItem] = []
    for hid, info in meta.items():
        cat = cast(DiagnosticCategory, info["category"])
        label = str(info["label"])
        term = str(info["target_term"])
        source = cast(ProseHintSource, info["source"])
        first_idx = cast(int | None, info["first_idx"])
        guided_depths = cast(list[int], info["guided_depths"])
        hit_guided_depths = cast(list[int], info["hit_while_guided_depths"])

        cooldown_rem = norm_cooldowns.get(hid, 0)
        if hid in snoozed_ids:
            status: ProseImpactStatus = "snoozed"
        elif cooldown_rem > 0:
            status = "cooldown"
        elif hid in active_auto_ids or hid in finding_ids:
            status = "active"
        else:
            status = "resolved"

        scoped_actors = set(cast(list[str], info.get("scoped_actor_ids") or []))
        if scoped_actors:
            rel_indices = [i for i, t in enumerate(turns) if t.actor_id in scoped_actors]
            if first_idx is None:
                before_indices = rel_indices[-5:]
                after_indices = []
            else:
                rel_pos = next(
                    (pos for pos, r_idx in enumerate(rel_indices) if r_idx >= first_idx),
                    len(rel_indices),
                )
                before_indices = rel_indices[max(0, rel_pos - 5) : rel_pos]
                after_indices = rel_indices[rel_pos:]
        elif first_idx is None:
            before_indices = list(range(max(0, len(turns) - 5), len(turns)))
            after_indices = []
        else:
            before_indices = list(range(max(0, first_idx - 5), first_idx))
            after_indices = list(range(first_idx, len(turns)))

        before_hits = sum(1 for i in before_indices if _turn_has_hit(i, cat, hid, term))
        after_hits = sum(1 for i in after_indices if _turn_has_hit(i, cat, hid, term))
        verdict = _compute_impact_verdict(
            status=status,
            before_hits=before_hits,
            before_turns=len(before_indices),
            after_hits=after_hits,
            after_turns=len(after_indices),
            guided_count=len(guided_depths),
        )
        impacts.append(
            ProseFindingImpactItem(
                hint_id=hid,
                category=cat,
                label=label,
                target_term=term,
                source=source,
                status=status,
                verdict=verdict,
                before_hits=before_hits,
                before_turns=len(before_indices),
                after_hits=after_hits,
                after_turns=len(after_indices),
                guided_turn_depths=guided_depths,
                hit_while_guided_depths=hit_guided_depths,
                cooldown_remaining_turns=cooldown_rem,
            )
        )

    status_order = {"active": 0, "cooldown": 1, "snoozed": 2, "resolved": 3}
    impacts.sort(key=lambda item: (status_order[item.status], -len(item.guided_turn_depths), item.label))
    return window_turn_depths, trend, impacts
