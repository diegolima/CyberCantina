"""Clean-room statistical analyzer for campaign prose repetition, clichés, openers, and MATTR."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
import re
from typing import Final

from app.schemas.prose_diagnostics import (
    CorrectiveHintItem,
    MannerismHitItem,
    ProseDiagnosticsResponse,
    ProseDiagnosticSeverity,
    ProseDiagnosticsStatus,
    RepeatedPhraseItem,
    SentenceOpenerItem,
)
from app.schemas.turn import CampaignStateBundle, TurnNodeRecord
from app.services.prose_diagnostics_lexicon import (
    ABBREVIATIONS as _ABBREVIATIONS,
    MANNERISM_FAMILIES as _MANNERISM_FAMILIES,
    STOPWORDS as _STOPWORDS,
    VARIANT_INDEX as _VARIANT_INDEX,
    VARIANT_LENGTHS as _VARIANT_LENGTHS,
    MannerismFamilySpec as _MannerismFamilySpec,
)

MAX_CHARS_PER_TURN: Final[int] = 20_000
MIN_TURNS_FOR_DIAGNOSTICS: Final[int] = 3
MATTR_WINDOW_SIZE: Final[int] = 50
MAX_HINT_CHARS: Final[int] = 160
MAX_SNIPPET_CHARS: Final[int] = 140

_WORD_TOKEN_RE = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")


def _clip(text: str, limit: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return f"{cleaned[: limit - 3].rstrip()}..."


def _normalize_quotes(text: str) -> str:
    for q in ("“", "”", "„", "‟", "«", "»"):
        text = text.replace(q, '"')
    for q in ("‘", "’", "‚", "‛"):
        text = text.replace(q, "'")
    return text


def _strip_markdown(text: str) -> str:
    return text.replace("*", "").replace("_", "").replace("`", "")


def _split_sentences_linear(text: str) -> list[str]:
    """Split narrative prose into sentences linearly (ReDoS-free, abbreviation-aware)."""
    sentences: list[str] = []
    start = 0
    length = len(text)
    i = 0
    while i < length:
        ch = text[i]
        if ch == "\n":
            seg = text[start:i].strip()
            if seg:
                sentences.append(seg)
            start = i + 1
            i += 1
            continue
        if ch in (".", "!", "?"):
            if ch == "." and i > 0 and i + 1 < length and text[i - 1].isdigit() and text[i + 1].isdigit():
                i += 1
                continue
            if ch == ".":
                word_start = i
                while word_start > start and (text[word_start - 1].isalpha() or text[word_start - 1] == "."):
                    word_start -= 1
                candidate = text[word_start : i + 1].lower()
                if candidate in _ABBREVIATIONS or (
                    i + 2 < length and text[i + 2] == "." and text[word_start : i + 3].lower() in _ABBREVIATIONS
                ):
                    i += 1
                    continue
            while i + 1 < length and text[i + 1] in (".", "!", "?"):
                i += 1
            while i + 1 < length and text[i + 1] in ('"', "'"):
                i += 1
            seg = text[start : i + 1].strip()
            if seg:
                sentences.append(seg)
            start = i + 1
        i += 1
    tail = text[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences


def resolve_branch_prose_turns(
    bundle: CampaignStateBundle,
    *,
    window: int,
    leaf_turn_id: str | None = None,
) -> tuple[str | None, list[TurnNodeRecord]]:
    """Resolve chronological generated prose turns (depth > 0) for the active or target branch."""
    if leaf_turn_id is None:
        chain = list(bundle.active_branch_turns)
        resolved_leaf = bundle.campaign.active_leaf_turn_id
    else:
        by_id = {t.id: t for t in bundle.all_turn_nodes}
        if leaf_turn_id not in by_id:
            raise KeyError(f"Turn '{leaf_turn_id}' not found in campaign.")
        chain = []
        visited: set[str] = set()
        cursor: str | None = leaf_turn_id
        while cursor and cursor not in visited:
            visited.add(cursor)
            node = by_id.get(cursor)
            if node is None:
                break
            chain.append(node)
            cursor = node.parent_turn_id
        chain.reverse()
        resolved_leaf = leaf_turn_id

    generated = [
        t
        for t in chain
        if t.depth_index > 0 and t.actor_id != "__arrival__" and (t.raw_prose or "").strip()
    ]
    return resolved_leaf, generated[-window:]


def _build_proper_noun_tokens(
    bundle: CampaignStateBundle,
    turns: Iterable[TurnNodeRecord],
) -> set[str]:
    names: list[str] = []
    for char in bundle.character_records.values():
        if char.name:
            names.append(char.name)
    for loc in bundle.visible_locations:
        if loc.name:
            names.append(loc.name)
    persona = bundle.campaign.persona_snapshot
    if persona and persona.name:
        names.append(persona.name)
    for turn in turns:
        for char_name in turn.cognition_character_names.values():
            if char_name:
                names.append(char_name)

    tokens: set[str] = set()
    for raw_name in names:
        for tok in _WORD_TOKEN_RE.findall(_normalize_quotes(raw_name).lower()):
            base = tok[:-2] if tok.endswith("'s") else tok
            if len(base) >= 2 and base not in _STOPWORDS:
                tokens.add(base)
    return tokens


def _resolve_speaker_name(turn: TurnNodeRecord, bundle: CampaignStateBundle) -> str:
    if turn.actor_id in ("__narrator__", "__solo__"):
        return "Narrator"
    rec = bundle.character_records.get(turn.actor_id)
    if rec and rec.name:
        return rec.name
    hist = turn.cognition_character_names.get(turn.actor_id)
    if hist:
        return hist
    return "Character"


def _is_proper_token(token: str, proper_nouns: set[str]) -> bool:
    base = token[:-2] if token.endswith("'s") else token
    return token in proper_nouns or base in proper_nouns


def _compute_mattr(tokens: list[str]) -> float:
    n = len(tokens)
    if n == 0:
        return 0.0
    if n < MATTR_WINDOW_SIZE:
        return round(len(set(tokens)) / n, 3)

    counts: Counter[str] = Counter(tokens[:MATTR_WINDOW_SIZE])
    unique_total = len(counts)
    window_sum = unique_total / MATTR_WINDOW_SIZE
    steps = n - MATTR_WINDOW_SIZE
    for idx in range(steps):
        leaving = tokens[idx]
        counts[leaving] -= 1
        if counts[leaving] == 0:
            del counts[leaving]
        entering = tokens[idx + MATTR_WINDOW_SIZE]
        counts[entering] += 1
        window_sum += len(counts) / MATTR_WINDOW_SIZE
    return round(window_sum / (steps + 1), 3)


def _severity_rank(sev: ProseDiagnosticSeverity) -> int:
    return {"high": 0, "medium": 1, "low": 2}[sev]


def _extract_repeated_phrases(
    sentences_by_turn: list[tuple[TurnNodeRecord, list[tuple[str, list[str]]]]],
    proper_nouns: set[str],
) -> list[RepeatedPhraseItem]:
    counts: Counter[tuple[str, ...]] = Counter()
    turn_sets: dict[tuple[str, ...], set[int]] = defaultdict(set)
    samples: dict[tuple[str, ...], str] = {}

    for turn, sent_entries in sentences_by_turn:
        for sent_text, tokens in sent_entries:
            t_len = len(tokens)
            for n_len in (2, 3, 4):
                if t_len < n_len:
                    continue
                for idx in range(t_len - n_len + 1):
                    gram = tuple(tokens[idx : idx + n_len])
                    if n_len == 2:
                        if any(t in _STOPWORDS or _is_proper_token(t, proper_nouns) for t in gram):
                            continue
                    else:
                        if gram[0] in _STOPWORDS or gram[-1] in _STOPWORDS:
                            continue
                        non_stop = [t for t in gram if t not in _STOPWORDS]
                        if len(non_stop) < 2 or all(_is_proper_token(t, proper_nouns) for t in non_stop):
                            continue
                    counts[gram] += 1
                    turn_sets[gram].add(turn.depth_index)
                    samples.setdefault(gram, _clip(sent_text, MAX_SNIPPET_CHARS))

    candidates: list[tuple[tuple[str, ...], int, list[int]]] = []
    for gram, total in counts.items():
        depths = sorted(turn_sets[gram])
        t_count = len(depths)
        if len(gram) >= 3:
            if t_count < 2 or total < 3:
                continue
        elif not (t_count >= 3 or (t_count >= 2 and total >= 4)):
            continue
        candidates.append((gram, total, depths))

    # Subsumption deduplication: keep longer phrases unless shorter occurs markedly outside them.
    candidates.sort(key=lambda item: (-len(item[0]), -len(item[2]), -item[1], item[0]))
    kept: list[tuple[tuple[str, ...], int, list[int]]] = []
    for gram, total, depths in candidates:
        subsumed = False
        g_len = len(gram)
        for longer, long_total, _ in kept:
            if len(longer) <= g_len:
                continue
            for pos in range(len(longer) - g_len + 1):
                if longer[pos : pos + g_len] == gram and total <= long_total * 1.25:
                    subsumed = True
                    break
            if subsumed:
                break
        if not subsumed:
            kept.append((gram, total, depths))

    items: list[RepeatedPhraseItem] = []
    for gram, total, depths in kept:
        t_count = len(depths)
        severity: ProseDiagnosticSeverity = (
            "high" if (t_count >= 4 or total >= 6) else "medium" if (t_count >= 3 or total >= 4) else "low"
        )
        phrase = " ".join(gram)
        hint_text = _clip(
            f"Vary imagery instead of reusing '{phrase}' ({total}x); ground reactions in fresh sensory details.",
            MAX_HINT_CHARS,
        )
        items.append(
            RepeatedPhraseItem(
                phrase=phrase,
                ngram_size=len(gram),
                count=total,
                turn_count=t_count,
                turn_depths=depths,
                sample_snippet=samples[gram],
                severity=severity,
                hint_text=hint_text,
            )
        )

    items.sort(key=lambda x: (_severity_rank(x.severity), -x.turn_count, -x.count, -x.ngram_size, x.phrase))
    return items[:10]


def _extract_mannerism_hits(
    sentences_by_turn: list[tuple[TurnNodeRecord, list[tuple[str, list[str]]]]],
    bundle: CampaignStateBundle,
) -> list[MannerismHitItem]:
    family_counts: Counter[str] = Counter()
    family_depths: dict[str, set[int]] = defaultdict(set)
    family_variants: dict[str, set[str]] = defaultdict(set)
    family_speakers: dict[str, set[str]] = defaultdict(set)
    spec_by_id = {spec.family_id: spec for spec in _MANNERISM_FAMILIES}

    for turn, sent_entries in sentences_by_turn:
        speaker = _resolve_speaker_name(turn, bundle)
        for _, tokens in sent_entries:
            idx = 0
            t_len = len(tokens)
            while idx < t_len:
                matched_spec: _MannerismFamilySpec | None = None
                matched_len = 0
                for v_len in _VARIANT_LENGTHS:
                    if idx + v_len > t_len:
                        continue
                    window = tuple(tokens[idx : idx + v_len])
                    spec = _VARIANT_INDEX.get(window)
                    if spec is not None:
                        matched_spec = spec
                        matched_len = v_len
                        variant_str = " ".join(window)
                        family_counts[spec.family_id] += 1
                        family_depths[spec.family_id].add(turn.depth_index)
                        family_variants[spec.family_id].add(variant_str)
                        family_speakers[spec.family_id].add(speaker)
                        break
                idx += matched_len if matched_spec is not None else 1

    hits: list[MannerismHitItem] = []
    for fid, total in family_counts.items():
        depths = sorted(family_depths[fid])
        t_count = len(depths)
        if not ((t_count >= 2 and total >= 2) or total >= 3):
            continue
        severity: ProseDiagnosticSeverity = (
            "high" if (t_count >= 4 or total >= 5) else "medium" if (t_count >= 3 or total >= 3) else "low"
        )
        spec = spec_by_id[fid]
        hits.append(
            MannerismHitItem(
                family_id=fid,
                family_label=spec.family_label,
                matched_variants=sorted(family_variants[fid]),
                count=total,
                turn_count=t_count,
                turn_depths=depths,
                speaker_names=sorted(family_speakers[fid]),
                severity=severity,
                hint_text=_clip(spec.hint_template, MAX_HINT_CHARS),
            )
        )

    hits.sort(key=lambda x: (_severity_rank(x.severity), -x.turn_count, -x.count, x.family_label))
    return hits[:8]


def _extract_sentence_openers(
    sentences_by_turn: list[tuple[TurnNodeRecord, list[tuple[str, list[str]]]]],
) -> list[SentenceOpenerItem]:
    opener_counts: Counter[str] = Counter()
    opener_depths: dict[str, set[int]] = defaultdict(set)
    eligible_sentences = 0

    for turn, sent_entries in sentences_by_turn:
        for sent_text, tokens in sent_entries:
            stripped = sent_text.lstrip()
            if stripped.startswith('"') or stripped.startswith("'"):
                continue
            eligible_sentences += 1
            if len(tokens) < 2:
                continue
            opener = f"{tokens[0]} {tokens[1]}"
            opener_counts[opener] += 1
            opener_depths[opener].add(turn.depth_index)

    if eligible_sentences == 0:
        return []

    openers: list[SentenceOpenerItem] = []
    for opener, total in opener_counts.items():
        depths = sorted(opener_depths[opener])
        t_count = len(depths)
        share = round((total / eligible_sentences) * 100.0, 1)
        if t_count < 2 or not ((total >= 3 and share >= 8.0) or total >= 5):
            continue
        severity: ProseDiagnosticSeverity = (
            "high" if (share >= 18.0 or total >= 7) else "medium" if (share >= 12.0 or total >= 5) else "low"
        )
        hint_text = _clip(
            f"Vary sentence openings instead of starting lines with '{opener}'; mix dialogue, action, and setting leads.",
            MAX_HINT_CHARS,
        )
        openers.append(
            SentenceOpenerItem(
                opener=opener,
                count=total,
                turn_count=t_count,
                share_pct=share,
                turn_depths=depths,
                severity=severity,
                hint_text=hint_text,
            )
        )

    openers.sort(key=lambda x: (_severity_rank(x.severity), -x.share_pct, -x.count, x.opener))
    return openers[:8]


def _build_corrective_hints(
    *,
    mannerisms: list[MannerismHitItem],
    phrases: list[RepeatedPhraseItem],
    openers: list[SentenceOpenerItem],
    total_words: int,
    mattr: float,
) -> list[CorrectiveHintItem]:
    candidates: list[CorrectiveHintItem] = []
    for m in mannerisms:
        candidates.append(
            CorrectiveHintItem(
                id=f"mannerism:{m.family_id}",
                category="mannerism",
                label=f"{m.family_label} ({m.count}x)",
                hint_text=m.hint_text,
                severity=m.severity,
                target_term=m.family_label,
            )
        )
    for p in phrases:
        candidates.append(
            CorrectiveHintItem(
                id=f"phrase:{p.phrase.replace(' ', '_')}",
                category="phrase",
                label=f"'{p.phrase}' ({p.count}x)",
                hint_text=p.hint_text,
                severity=p.severity,
                target_term=p.phrase,
            )
        )
    for o in openers:
        candidates.append(
            CorrectiveHintItem(
                id=f"opener:{o.opener.replace(' ', '_')}",
                category="opener",
                label=f"Opener '{o.opener}' ({o.share_pct:.1f}%)",
                hint_text=o.hint_text,
                severity=o.severity,
                target_term=o.opener,
            )
        )
    if total_words >= 120 and mattr < 0.56:
        candidates.append(
            CorrectiveHintItem(
                id="diversity:low_mattr",
                category="diversity",
                label=f"Low lexical variety (MATTR {mattr:.2f})",
                hint_text=_clip(
                    "Use crisper, more specific verbs and concrete sensory details rather than recycling generic descriptors.",
                    MAX_HINT_CHARS,
                ),
                severity="medium" if mattr < 0.48 else "low",
                target_term="vocabulary",
            )
        )

    candidates.sort(key=lambda c: _severity_rank(c.severity))
    deduped: list[CorrectiveHintItem] = []
    seen_hints: set[str] = set()
    for item in candidates:
        norm = item.hint_text.lower()
        if norm in seen_hints:
            continue
        seen_hints.add(norm)
        deduped.append(item)
        if len(deduped) >= 6:
            break
    return deduped


def analyze_campaign_prose(
    bundle: CampaignStateBundle,
    *,
    window: int = 20,
    leaf_turn_id: str | None = None,
) -> ProseDiagnosticsResponse:
    """Run clean-room statistical diagnostics on recent generated prose for a campaign branch."""
    resolved_leaf, turns = resolve_branch_prose_turns(bundle, window=window, leaf_turn_id=leaf_turn_id)

    sentences_by_turn: list[tuple[TurnNodeRecord, list[tuple[str, list[str]]]]] = []
    all_tokens: list[str] = []
    total_sentences = 0

    for turn in turns:
        capped = (turn.raw_prose or "")[:MAX_CHARS_PER_TURN]
        cleaned = _strip_markdown(_normalize_quotes(capped))
        raw_sentences = _split_sentences_linear(cleaned)
        sent_entries: list[tuple[str, list[str]]] = []
        for sent in raw_sentences:
            tokens = _WORD_TOKEN_RE.findall(sent.lower())
            if not tokens:
                continue
            all_tokens.extend(tokens)
            sent_entries.append((sent, tokens))
        total_sentences += len(sent_entries)
        sentences_by_turn.append((turn, sent_entries))

    total_words = len(all_tokens)
    mattr = _compute_mattr(all_tokens)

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
        )

    proper_nouns = _build_proper_noun_tokens(bundle, turns)
    phrases = _extract_repeated_phrases(sentences_by_turn, proper_nouns)
    mannerisms = _extract_mannerism_hits(sentences_by_turn, bundle)
    openers = _extract_sentence_openers(sentences_by_turn)
    hints = _build_corrective_hints(
        mannerisms=mannerisms,
        phrases=phrases,
        openers=openers,
        total_words=total_words,
        mattr=mattr,
    )

    all_findings_sev = [p.severity for p in phrases] + [m.severity for m in mannerisms] + [o.severity for o in openers]
    high_count = sum(1 for sev in all_findings_sev if sev == "high")
    total_findings = len(all_findings_sev)
    if high_count >= 2 or total_findings >= 5:
        status: ProseDiagnosticsStatus = "elevated"
    elif total_findings >= 1 or (total_words >= 120 and mattr < 0.56):
        status = "mild"
    else:
        status = "clean"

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
    )
