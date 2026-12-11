"""Actor scoping, location-prop exemption, character-card indexing, and Phase 1->4 filtering."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.schemas.character import CharacterRecord
from app.schemas.prose_diagnostics import AppliedProseHintRecord
from app.schemas.turn import TurnNodeRecord
from app.schemas.world import LocationNode
from app.services.prose_diagnostics_core import (
    WORD_TOKEN_RE,
    normalize_quotes,
    stem_token,
)
from app.services.prose_diagnostics_lexicon import STOPWORDS as _STOPWORDS


@dataclass(frozen=True)
class LocationPropIndex:
    """Stemmed location and prop n-gram/token index for Auto Mode exemption."""

    contiguous_grams: frozenset[tuple[str, ...]]
    entry_content_sets: tuple[frozenset[str], ...]


@dataclass(frozen=True)
class CharacterCardIndex:
    """Stemmed character-card trait/equipment index keyed by actor ID."""

    contiguous_grams_by_actor: dict[str, frozenset[tuple[str, ...]]]
    entry_content_sets_by_actor: dict[str, tuple[frozenset[str], ...]]


def _extract_stemmed_tokens(text: str) -> list[str]:
    if not text:
        return []
    raw = WORD_TOKEN_RE.findall(normalize_quotes(text).lower())
    return [stem_token(t) for t in raw if t]


def _extract_grams_and_content(
    *,
    name_texts: Iterable[str],
    prose_texts: Iterable[str],
) -> tuple[frozenset[tuple[str, ...]], tuple[frozenset[str], ...]]:
    grams: set[tuple[str, ...]] = set()
    content_sets: list[frozenset[str]] = []
    for text in name_texts:
        stemmed = _extract_stemmed_tokens(text)
        if not stemmed:
            continue
        content = frozenset(t for t in stemmed if t not in _STOPWORDS)
        if content and len(content) <= 6:
            content_sets.append(content)
        t_len = len(stemmed)
        for n_len in (2, 3, 4):
            if t_len < n_len:
                continue
            for idx in range(t_len - n_len + 1):
                grams.add(tuple(stemmed[idx : idx + n_len]))
    for text in prose_texts:
        stemmed = _extract_stemmed_tokens(text)
        t_len = len(stemmed)
        for n_len in (2, 3, 4):
            if t_len < n_len:
                continue
            for idx in range(t_len - n_len + 1):
                grams.add(tuple(stemmed[idx : idx + n_len]))
    return frozenset(grams), tuple(content_sets)


def _phrase_to_stemmed_tokens(phrase_or_tokens: str | Sequence[str]) -> tuple[str, ...]:
    if isinstance(phrase_or_tokens, str):
        return tuple(_extract_stemmed_tokens(phrase_or_tokens))
    return tuple(stem_token(t) for t in phrase_or_tokens if t.strip())


def resolve_candidate_actor_scope(
    turns: Sequence[TurnNodeRecord],
    hit_counts_by_turn: Sequence[int],
) -> list[str]:
    """Attribute a candidate pattern to originating actor IDs when concentrated (>=70% / >=85% pair)."""
    actor_hits: Counter[str] = Counter()
    for turn, hits in zip(turns, hit_counts_by_turn, strict=False):
        if hits > 0 and turn.actor_id:
            actor_hits[turn.actor_id] += hits
    total_hits = sum(actor_hits.values())
    if total_hits <= 0:
        return []
    ranked = actor_hits.most_common()
    top_actor, top_count = ranked[0]
    if top_count / total_hits >= 0.70:
        return [top_actor]
    if len(ranked) <= 2:
        return sorted(actor_id for actor_id, _ in ranked)
    if (ranked[0][1] + ranked[1][1]) / total_hits >= 0.85:
        return sorted([ranked[0][0], ranked[1][0]])
    return []


def filter_turns_for_actor_scope(
    turns: Sequence[TurnNodeRecord],
    scoped_actor_ids: Sequence[str],
) -> list[TurnNodeRecord]:
    """Return turns authored by `scoped_actor_ids` (or all turns when unscoped)."""
    if not scoped_actor_ids:
        return list(turns)
    allowed = set(scoped_actor_ids)
    return [t for t in turns if t.actor_id in allowed]


def build_location_prop_ngrams(
    visible_locations: Sequence[LocationNode],
    turns: Sequence[TurnNodeRecord],
    active_location: LocationNode | None = None,
) -> LocationPropIndex:
    """Index stemmed phrases from visited/active location descriptions and visible/spawned props."""
    visited_loc_ids = {
        t.world_snapshot.active_location_id
        for t in turns
        if t.world_snapshot and t.world_snapshot.active_location_id
    }
    if active_location is not None and active_location.id:
        visited_loc_ids.add(active_location.id)

    revealed_prop_ids: set[str] = set()
    if turns:
        last_snap = turns[-1].world_snapshot
        if last_snap and last_snap.revealed_prop_ids:
            revealed_prop_ids.update(last_snap.revealed_prop_ids)

    loc_by_id: dict[str, LocationNode] = {loc.id: loc for loc in visible_locations if loc.id}
    if active_location is not None and active_location.id:
        loc_by_id.setdefault(active_location.id, active_location)

    name_texts: list[str] = []
    prose_texts: list[str] = []
    for loc_id in sorted(visited_loc_ids):
        loc = loc_by_id.get(loc_id)
        if loc is None:
            continue
        if loc.name:
            name_texts.append(loc.name)
        if loc.summary:
            prose_texts.append(loc.summary)
        if loc.description:
            prose_texts.append(loc.description)
        name_texts.extend(tag for tag in (loc.environmental_tags or []) if tag)
        for prop in loc.props or []:
            if prop.is_hidden and prop.id not in revealed_prop_ids:
                continue
            if prop.name:
                name_texts.append(prop.name)
            if prop.note:
                prose_texts.append(prop.note)

    for turn in turns:
        snap = turn.world_snapshot
        if snap is None:
            continue
        for prop in snap.spawned_props or []:
            if prop.name:
                name_texts.append(prop.name)
            if prop.note:
                prose_texts.append(prop.note)

    grams, content_sets = _extract_grams_and_content(
        name_texts=name_texts,
        prose_texts=prose_texts,
    )
    return LocationPropIndex(contiguous_grams=grams, entry_content_sets=content_sets)


def is_location_prop_phrase(
    phrase_or_tokens: str | Sequence[str],
    loc_index: LocationPropIndex,
) -> bool:
    """Return True if a phrase matches a visited location description or visible prop entry."""
    stemmed = _phrase_to_stemmed_tokens(phrase_or_tokens)
    if len(stemmed) < 2:
        return False
    if stemmed in loc_index.contiguous_grams:
        return True
    non_stop = {t for t in stemmed if t not in _STOPWORDS}
    if len(non_stop) < 2:
        return False
    return any(non_stop <= entry_set for entry_set in loc_index.entry_content_sets)


def build_character_card_ngrams(
    character_records: dict[str, CharacterRecord],
    actor_ids: Iterable[str] | None = None,
) -> CharacterCardIndex:
    """Index stemmed phrases from character traits, quirks, equipped gear, and inventory."""
    target_ids = list(actor_ids) if actor_ids is not None else list(character_records.keys())
    grams_by_actor: dict[str, frozenset[tuple[str, ...]]] = {}
    sets_by_actor: dict[str, tuple[frozenset[str], ...]] = {}

    for cid in target_ids:
        char = character_records.get(cid)
        if char is None:
            continue
        name_texts: list[str] = []
        prose_texts: list[str] = []
        prose_texts.extend(x for x in (char.distinctive_features or []) if x)
        prose_texts.extend(x for x in (char.quirks_flaws or []) if x)
        for item in char.equipped or []:
            if item.name:
                name_texts.append(item.name)
            if item.note:
                prose_texts.append(item.note)
        for item in char.inventory or []:
            if item.name:
                name_texts.append(item.name)
            if item.note:
                prose_texts.append(item.note)
        grams, content_sets = _extract_grams_and_content(
            name_texts=name_texts,
            prose_texts=prose_texts,
        )
        grams_by_actor[cid] = grams
        sets_by_actor[cid] = content_sets

    return CharacterCardIndex(
        contiguous_grams_by_actor=grams_by_actor,
        entry_content_sets_by_actor=sets_by_actor,
    )


def is_character_card_phrase(
    phrase_or_tokens: str | Sequence[str],
    card_index: CharacterCardIndex,
    scoped_actor_ids: Sequence[str],
) -> bool:
    """Return True if a phrase matches trait/item text for the pattern's scoped actors."""
    stemmed = _phrase_to_stemmed_tokens(phrase_or_tokens)
    if len(stemmed) < 2:
        return False
    non_stop = {t for t in stemmed if t not in _STOPWORDS}
    actor_keys = (
        [aid for aid in scoped_actor_ids if aid in card_index.contiguous_grams_by_actor]
        if scoped_actor_ids
        else list(card_index.contiguous_grams_by_actor.keys())
    )
    for aid in actor_keys:
        if stemmed in card_index.contiguous_grams_by_actor[aid]:
            return True
        if len(non_stop) >= 2 and any(
            non_stop <= entry_set for entry_set in card_index.entry_content_sets_by_actor[aid]
        ):
            return True
    return False


def _normalize_guidance_line(text: str) -> str:
    return " ".join(text.split()).lower()


def filter_auto_hints_for_resolved_turn(
    *,
    resolved_actor_id: str,
    prose_guidance: str | None,
    applied_hints: Sequence[AppliedProseHintRecord],
) -> tuple[str | None, list[AppliedProseHintRecord]]:
    """Drop actor-mismatched ``source == 'auto'`` hints and their prompt lines after Phase 1."""
    kept_hints: list[AppliedProseHintRecord] = []
    dropped_hints: list[AppliedProseHintRecord] = []
    for hint in applied_hints:
        if (
            hint.source == "auto"
            and hint.scoped_actor_ids
            and resolved_actor_id not in hint.scoped_actor_ids
        ):
            dropped_hints.append(hint)
        else:
            kept_hints.append(hint)

    if not dropped_hints or not prose_guidance:
        cleaned = prose_guidance.strip() if prose_guidance and prose_guidance.strip() else None
        return cleaned, kept_hints

    drop_exact_norms: list[str] = []
    drop_prefix_norms: list[str] = []
    for dh in dropped_hints:
        norm = _normalize_guidance_line(dh.hint_text)
        if norm:
            drop_exact_norms.append(norm)
            drop_prefix_norms.append(_normalize_guidance_line(dh.hint_text[:200]))

    kept_lines: list[str] = []
    consumed = [False] * len(drop_exact_norms)
    for raw_line in prose_guidance.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        norm_line = _normalize_guidance_line(line)
        norm_prefix = _normalize_guidance_line(line[:200])
        matched_idx = next(
            (
                idx
                for idx, target_norm in enumerate(drop_exact_norms)
                if not consumed[idx] and norm_line == target_norm
            ),
            None,
        )
        if matched_idx is None:
            matched_idx = next(
                (
                    idx
                    for idx, prefix_norm in enumerate(drop_prefix_norms)
                    if not consumed[idx] and len(prefix_norm) >= 24 and norm_prefix == prefix_norm
                ),
                None,
            )
        if matched_idx is not None:
            consumed[matched_idx] = True
            continue
        kept_lines.append(line)

    next_guidance = "\n".join(kept_lines).strip() or None
    return next_guidance, kept_hints
