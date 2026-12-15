"""Shared linear tokenization, branch resolution, and core extraction for prose diagnostics."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
import re
from typing import Final

from app.schemas.prose_diagnostics import (
    CorrectiveHintItem,
    DiagnosticCategory,
    MannerismHitItem,
    ProseDiagnosticSeverity,
    ProseDiagnosticsStatus,
    RepeatedPhraseItem,
    SentenceOpenerItem,
)
from app.schemas.turn import CampaignStateBundle, SYNTHETIC_WAYPOINT_ACTORS, TurnNodeRecord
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

WORD_TOKEN_RE: Final[re.Pattern[str]] = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
SentenceEntry = tuple[str, list[str]]


def clip_text(text: str, limit: int) -> str:
    """Collapse internal whitespace and clamp text with ellipsis."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return f"{cleaned[: limit - 3].rstrip()}..."


def normalize_quotes(text: str) -> str:
    """Normalize typographic curly quotes to ASCII equivalents."""
    for q in ("“", "”", "„", "‟", "«", "»"):
        text = text.replace(q, '"')
    for q in ("‘", "’", "‚", "‛"):
        text = text.replace(q, "'")
    return text


def strip_markdown(text: str) -> str:
    """Remove lightweight inline Markdown emphasis/code markers."""
    return text.replace("*", "").replace("_", "").replace("`", "")


def split_sentences_linear(text: str) -> list[str]:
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


def extract_turn_sentences_and_tokens(raw_prose: str) -> tuple[list[SentenceEntry], list[str]]:
    """Tokenize a single turn's prose linearly into sentence entries and flat lowercase tokens."""
    capped = (raw_prose or "")[:MAX_CHARS_PER_TURN]
    cleaned = strip_markdown(normalize_quotes(capped))
    raw_sentences = split_sentences_linear(cleaned)
    sent_entries: list[SentenceEntry] = []
    flat_tokens: list[str] = []
    for sent in raw_sentences:
        tokens = WORD_TOKEN_RE.findall(sent.lower())
        if not tokens:
            continue
        flat_tokens.extend(tokens)
        sent_entries.append((sent, tokens))
    return sent_entries, flat_tokens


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
        if t.depth_index > 0 and t.actor_id not in SYNTHETIC_WAYPOINT_ACTORS and (t.raw_prose or "").strip()
    ]
    return resolved_leaf, generated[-window:]


def filter_generated_prose_turns(
    branch_turns: Iterable[TurnNodeRecord],
    *,
    window: int = 20,
) -> list[TurnNodeRecord]:
    """Filter chronological branch turns down to the latest `window` generated prose turns."""
    generated = [
        t
        for t in branch_turns
        if t.depth_index > 0 and t.actor_id not in SYNTHETIC_WAYPOINT_ACTORS and (t.raw_prose or "").strip()
    ]
    return generated[-window:]


def build_proper_noun_tokens(
    *,
    character_names: Iterable[str],
    location_names: Iterable[str],
    persona_name: str | None,
    turns: Iterable[TurnNodeRecord],
) -> set[str]:
    """Collect lowercase proper-noun tokens from characters, locations, persona, and turn cognitions."""
    names: list[str] = [n for n in character_names if n]
    names.extend(n for n in location_names if n)
    if persona_name:
        names.append(persona_name)
    for turn in turns:
        for char_name in turn.cognition_character_names.values():
            if char_name:
                names.append(char_name)

    tokens: set[str] = set()
    for raw_name in names:
        for tok in WORD_TOKEN_RE.findall(normalize_quotes(raw_name).lower()):
            base = tok[:-2] if tok.endswith("'s") else tok
            if len(base) >= 2 and base not in _STOPWORDS:
                tokens.add(base)
    return tokens


def resolve_speaker_name(turn: TurnNodeRecord, character_names_by_id: dict[str, str]) -> str:
    """Resolve a human-readable speaker label for a turn."""
    if turn.actor_id in ("__narrator__", "__solo__", "__fast_travel__"):
        return "Narrator"
    rec_name = character_names_by_id.get(turn.actor_id)
    if rec_name:
        return rec_name
    hist = turn.cognition_character_names.get(turn.actor_id)
    if hist:
        return hist
    return "Character"


def is_proper_token(token: str, proper_nouns: set[str]) -> bool:
    """Return True if a token or its possessive base is in the campaign proper-noun stopset."""
    base = token[:-2] if token.endswith("'s") else token
    return token in proper_nouns or base in proper_nouns


def compute_mattr(tokens: list[str]) -> float:
    """Compute Moving-Average Type-Token Ratio (50-word sliding window)."""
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


def severity_rank(sev: ProseDiagnosticSeverity) -> int:
    """Order severities from highest to lowest."""
    return {"high": 0, "medium": 1, "low": 2}[sev]


def stem_token(token: str) -> str:
    """Normalize a lowercase token across possessives, plurals, and regular verb suffixes (linear, ReDoS-free)."""
    tok = normalize_quotes(token).strip().lower()
    if tok.endswith("'s") and len(tok) > 2:
        tok = tok[:-2]
    if not tok or tok in _STOPWORDS:
        return tok

    if len(tok) >= 5 and tok.endswith("ies"):
        tok = f"{tok[:-3]}y"
    elif len(tok) >= 5 and tok.endswith(("ches", "shes", "xes", "zes", "sses")):
        tok = tok[:-2]
    elif len(tok) >= 4 and tok.endswith("s") and not tok.endswith(("ss", "us", "is")):
        tok = tok[:-1]

    if tok in _STOPWORDS:
        return tok

    if len(tok) >= 6:
        if tok.endswith("ing") and len(tok) - 3 >= 3:
            stem = tok[:-3]
            if len(stem) >= 4 and stem[-1] == stem[-2] and not stem.endswith(("ss", "ll", "ff", "zz")):
                stem = stem[:-1]
            tok = stem
        elif tok.endswith("ed") and len(tok) - 2 >= 3:
            stem = tok[:-2]
            if len(stem) >= 4 and stem[-1] == stem[-2] and not stem.endswith(("ss", "ll", "ff", "zz")):
                stem = stem[:-1]
            tok = stem

    if len(tok) >= 5 and tok.endswith("e") and not tok.endswith(("ee", "ie", "ye", "oe")):
        tok = tok[:-1]
    return tok


def canonical_phrase_hint_id(phrase_or_tokens: str | Sequence[str]) -> str:
    """Return a stem-stable canonical ``phrase:...`` identifier for a phrase or token list."""
    if isinstance(phrase_or_tokens, str):
        tokens = WORD_TOKEN_RE.findall(normalize_quotes(phrase_or_tokens).lower())
    else:
        tokens = [t.strip().lower() for t in phrase_or_tokens if t.strip()]
    stemmed = [stem_token(t) for t in tokens if t]
    return f"phrase:{'_'.join(stemmed)}"


def normalize_prose_hint_id(hint_id: str) -> str:
    """Canonicalize ``phrase:*`` hint identifiers while preserving other categories verbatim."""
    raw = hint_id.strip()
    if raw.startswith("phrase:"):
        suffix = raw[len("phrase:") :].replace("_", " ")
        tokens = WORD_TOKEN_RE.findall(normalize_quotes(suffix).lower())
        if tokens:
            return canonical_phrase_hint_id(tokens)
    return raw


def build_phrase_hint_text(phrase: str) -> str:
    """Build a concise, positive-first corrective hint for a repeated phrase."""
    return clip_text(
        f"Lead with fresh sensory details or varied action instead of repeating '{phrase}'.",
        MAX_HINT_CHARS,
    )


def build_character_card_hint_text(phrase: str) -> str:
    """Build a non-contradictory rest nudge for a character-card trait or signature prop."""
    return clip_text(
        f"Give '{phrase}' a rest on this beat—convey the moment through dialogue, pacing, or a fresh action.",
        MAX_HINT_CHARS,
    )


def build_opener_hint_text(opener: str) -> str:
    """Build a concise, positive-first corrective hint for a repetitive sentence opener."""
    return clip_text(
        f"Open lines with dialogue, direct action, or setting shifts instead of starting with '{opener}'.",
        MAX_HINT_CHARS,
    )


def _phrase_severity(*, total: int, turn_count: int, effective_words: int) -> ProseDiagnosticSeverity:
    rate_per_1k = (total / max(1, effective_words)) * 1000.0
    if effective_words < 2500:
        if turn_count >= 4 or total >= 6:
            return "high"
        if turn_count >= 3 or total >= 4:
            return "medium"
        return "low"
    if (turn_count >= 5 and rate_per_1k >= 0.80) or (total >= 8 and rate_per_1k >= 1.0):
        return "high"
    if (turn_count >= 3 and rate_per_1k >= 0.50) or (total >= 5 and rate_per_1k >= 0.60):
        return "medium"
    return "low"


def _select_surface_phrase(surface_counter: Counter[tuple[str, ...]]) -> str:
    best_gram = min(
        surface_counter.items(),
        key=lambda kv: (-kv[1], len(" ".join(kv[0])), " ".join(kv[0])),
    )[0]
    return " ".join(best_gram)


def extract_repeated_phrases(
    sentences_by_turn: list[tuple[TurnNodeRecord, list[SentenceEntry]]],
    proper_nouns: set[str],
    *,
    total_words: int | None = None,
) -> list[RepeatedPhraseItem]:
    """Detect recurring 2-to-4-word stemmed narrative n-grams with subsumption and rate normalization."""
    counts: Counter[tuple[str, ...]] = Counter()
    surface_counts: dict[tuple[str, ...], Counter[tuple[str, ...]]] = defaultdict(Counter)
    turn_sets: dict[tuple[str, ...], set[int]] = defaultdict(set)
    samples: dict[tuple[str, ...], str] = {}
    counted_words = 0

    for turn, sent_entries in sentences_by_turn:
        for sent_text, tokens in sent_entries:
            t_len = len(tokens)
            counted_words += t_len
            for n_len in (2, 3, 4):
                if t_len < n_len:
                    continue
                for idx in range(t_len - n_len + 1):
                    gram = tuple(tokens[idx : idx + n_len])
                    if n_len == 2:
                        if any(t in _STOPWORDS or is_proper_token(t, proper_nouns) for t in gram):
                            continue
                    else:
                        if gram[0] in _STOPWORDS or gram[-1] in _STOPWORDS:
                            continue
                        non_stop = [t for t in gram if t not in _STOPWORDS]
                        if len(non_stop) < 2 or all(is_proper_token(t, proper_nouns) for t in non_stop):
                            continue
                    stem_gram = tuple(stem_token(t) for t in gram)
                    counts[stem_gram] += 1
                    surface_counts[stem_gram][gram] += 1
                    turn_sets[stem_gram].add(turn.depth_index)
                    samples.setdefault(stem_gram, clip_text(sent_text, MAX_SNIPPET_CHARS))

    effective_words = total_words if total_words is not None else counted_words
    candidates: list[tuple[tuple[str, ...], int, list[int]]] = []
    for stem_gram, total in counts.items():
        depths = sorted(turn_sets[stem_gram])
        t_count = len(depths)
        rate_per_1k = (total / max(1, effective_words)) * 1000.0
        if len(stem_gram) >= 3:
            if t_count < 2 or total < 3 or (effective_words >= 2500 and rate_per_1k < 0.45):
                continue
        else:
            if not (t_count >= 3 or (t_count >= 2 and total >= 4)):
                continue
            if effective_words >= 2500 and rate_per_1k < 0.65 and t_count < 5:
                continue
        candidates.append((stem_gram, total, depths))

    candidates.sort(key=lambda item: (-len(item[0]), -len(item[2]), -item[1], item[0]))
    kept: list[tuple[tuple[str, ...], int, list[int]]] = []
    for stem_gram, total, depths in candidates:
        subsumed = False
        g_len = len(stem_gram)
        for longer, long_total, _ in kept:
            if len(longer) <= g_len:
                continue
            for pos in range(len(longer) - g_len + 1):
                if longer[pos : pos + g_len] == stem_gram and total <= long_total * 1.25:
                    subsumed = True
                    break
            if subsumed:
                break
        if not subsumed:
            kept.append((stem_gram, total, depths))

    items: list[RepeatedPhraseItem] = []
    for stem_gram, total, depths in kept:
        t_count = len(depths)
        severity = _phrase_severity(total=total, turn_count=t_count, effective_words=effective_words)
        phrase = _select_surface_phrase(surface_counts[stem_gram])
        items.append(
            RepeatedPhraseItem(
                phrase=phrase,
                ngram_size=len(stem_gram),
                count=total,
                turn_count=t_count,
                turn_depths=depths,
                sample_snippet=samples[stem_gram],
                severity=severity,
                hint_text=build_phrase_hint_text(phrase),
            )
        )

    items.sort(key=lambda x: (severity_rank(x.severity), -x.turn_count, -x.count, -x.ngram_size, x.phrase))
    return items[:10]


def extract_mannerism_hits(
    sentences_by_turn: list[tuple[TurnNodeRecord, list[SentenceEntry]]],
    character_names_by_id: dict[str, str],
) -> list[MannerismHitItem]:
    """Detect recurring roleplay cliché/body-language tic families via exact token slices."""
    family_counts: Counter[str] = Counter()
    family_depths: dict[str, set[int]] = defaultdict(set)
    family_variants: dict[str, set[str]] = defaultdict(set)
    family_speakers: dict[str, set[str]] = defaultdict(set)
    spec_by_id = {spec.family_id: spec for spec in _MANNERISM_FAMILIES}

    for turn, sent_entries in sentences_by_turn:
        speaker = resolve_speaker_name(turn, character_names_by_id)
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
                        family_counts[spec.family_id] += 1
                        family_depths[spec.family_id].add(turn.depth_index)
                        family_variants[spec.family_id].add(" ".join(window))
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
                hint_text=clip_text(spec.hint_template, MAX_HINT_CHARS),
            )
        )

    hits.sort(key=lambda x: (severity_rank(x.severity), -x.turn_count, -x.count, x.family_label))
    return hits[:8]


def extract_sentence_openers(
    sentences_by_turn: list[tuple[TurnNodeRecord, list[SentenceEntry]]],
) -> list[SentenceOpenerItem]:
    """Detect repetitive 2-word narrative sentence openers (skipping dialogue and digit openers)."""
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
            if any(ch.isdigit() for ch in tokens[0]) or any(ch.isdigit() for ch in tokens[1]):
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
        if t_count < 2 or total < 3:
            continue
        if not (share >= 5.0 or (total >= 6 and t_count >= 4 and share >= 2.0)):
            continue
        if share >= 12.0 or (share >= 4.0 and total >= 10):
            severity: ProseDiagnosticSeverity = "high"
        elif share >= 7.0 or (share >= 2.5 and total >= 6):
            severity = "medium"
        else:
            severity = "low"
        openers.append(
            SentenceOpenerItem(
                opener=opener,
                count=total,
                turn_count=t_count,
                share_pct=share,
                turn_depths=depths,
                severity=severity,
                hint_text=build_opener_hint_text(opener),
            )
        )

    openers.sort(key=lambda x: (severity_rank(x.severity), -x.share_pct, -x.count, x.opener))
    return openers[:8]


def build_corrective_hints(
    *,
    mannerisms: list[MannerismHitItem],
    phrases: list[RepeatedPhraseItem],
    openers: list[SentenceOpenerItem],
    total_words: int,
    mattr: float,
) -> list[CorrectiveHintItem]:
    """Assemble prioritized, deduplicated corrective @narrator hints from extracted findings."""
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
                id=canonical_phrase_hint_id(p.phrase),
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
                hint_text=clip_text(
                    "Use crisper, more specific verbs and concrete sensory details rather than recycling generic descriptors.",
                    MAX_HINT_CHARS,
                ),
                severity="medium" if mattr < 0.48 else "low",
                target_term="vocabulary",
            )
        )

    candidates.sort(key=lambda c: severity_rank(c.severity))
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


def compute_overall_status(
    *,
    phrases: list[RepeatedPhraseItem],
    mannerisms: list[MannerismHitItem],
    openers: list[SentenceOpenerItem],
    total_words: int,
    mattr: float,
) -> ProseDiagnosticsStatus:
    """Derive clean / mild / elevated diagnostic status from finding severities and MATTR."""
    all_sevs = [p.severity for p in phrases] + [m.severity for m in mannerisms] + [o.severity for o in openers]
    high_count = sum(1 for sev in all_sevs if sev == "high")
    total_findings = len(all_sevs)
    if high_count >= 2 or total_findings >= 5:
        return "elevated"
    if total_findings >= 1 or (total_words >= 120 and mattr < 0.56):
        return "mild"
    return "clean"


def _resolve_target_tokens(hint_id: str, target_term: str) -> list[str]:
    raw_term = target_term.strip()
    if not raw_term and ":" in hint_id:
        raw_term = hint_id.split(":", 1)[1].replace("_", " ")
    return WORD_TOKEN_RE.findall(normalize_quotes(raw_term).lower())


def count_pattern_hits_in_sentences(
    *,
    category: DiagnosticCategory,
    hint_id: str,
    target_term: str,
    sent_entries: list[SentenceEntry],
) -> int:
    """Count exact linear pattern occurrences inside pre-tokenized sentences (ReDoS-free)."""
    if category == "mannerism":
        family_id = hint_id.split(":", 1)[1] if ":" in hint_id else target_term
        hits = 0
        for _, tokens in sent_entries:
            idx = 0
            t_len = len(tokens)
            while idx < t_len:
                matched_len = 0
                for v_len in _VARIANT_LENGTHS:
                    if idx + v_len > t_len:
                        continue
                    spec = _VARIANT_INDEX.get(tuple(tokens[idx : idx + v_len]))
                    if spec is not None:
                        if spec.family_id == family_id:
                            hits += 1
                        matched_len = v_len
                        break
                idx += matched_len if matched_len > 0 else 1
        return hits

    if category == "phrase":
        target_tokens = tuple(stem_token(t) for t in _resolve_target_tokens(hint_id, target_term))
        n_len = len(target_tokens)
        if n_len < 2:
            return 0
        hits = 0
        for _, tokens in sent_entries:
            t_len = len(tokens)
            if t_len < n_len:
                continue
            stemmed_tokens = [stem_token(t) for t in tokens]
            for idx in range(t_len - n_len + 1):
                if tuple(stemmed_tokens[idx : idx + n_len]) == target_tokens:
                    hits += 1
        return hits

    if category == "opener":
        opener_tokens = _resolve_target_tokens(hint_id, target_term)
        if len(opener_tokens) < 2:
            return 0
        if any(ch.isdigit() for ch in opener_tokens[0]) or any(ch.isdigit() for ch in opener_tokens[1]):
            return 0
        hits = 0
        for sent_text, tokens in sent_entries:
            stripped = sent_text.lstrip()
            if stripped.startswith('"') or stripped.startswith("'"):
                continue
            if len(tokens) >= 2 and tokens[0] == opener_tokens[0] and tokens[1] == opener_tokens[1]:
                hits += 1
        return hits

    return 0
