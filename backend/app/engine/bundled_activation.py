"""Deterministic pre-cognition wake-up gate and visibility promotion helpers for world-bundled cast."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import re
from typing import Any
import unicodedata

from app.engine.mentions import DecomposedUserMessage
from app.schemas.character import CharacterRecord, CharacterStateSnapshot
from app.schemas.party import PartyRecord, USER_PARTY_MEMBER_ID
from app.schemas.turn import TurnNodeRecord

_SENTINEL_ACTORS = frozenset({"__narrator__", "__solo__", "__arrival__", "__fast_travel__"})
_ACTIVE_APPOINTMENT_STATUSES = frozenset({"pending", "ongoing_partial", "ongoing"})
_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)

ACTIVATION_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "these",
        "those",
        "they",
        "them",
        "their",
        "you",
        "your",
        "she",
        "her",
        "him",
        "his",
        "hers",
        "are",
        "was",
        "were",
        "has",
        "had",
        "have",
        "not",
        "but",
        "can",
        "could",
        "would",
        "should",
        "all",
        "one",
        "two",
        "out",
        "off",
        "who",
        "what",
        "when",
        "where",
        "why",
        "how",
        "hello",
        "hey",
        "hi",
        "yes",
        "no",
        "please",
        "thanks",
        "here",
        "there",
        "into",
        "onto",
        "over",
        "under",
        "about",
        "around",
    }
)


@dataclass(slots=True)
class BundledActivationResult:
    """Partition of co-present characters into awake vs. dormant background locals."""

    awake_characters: list[CharacterRecord] = field(default_factory=list)
    dormant_bundled_characters: list[CharacterRecord] = field(default_factory=list)
    wake_reasons: dict[str, str] = field(default_factory=dict)


def _normalize_tokens(text: str) -> list[str]:
    norm = unicodedata.normalize("NFKC", text or "").casefold()
    if not norm:
        return []
    return _WORD_RE.findall(norm)


def damerau_levenshtein_bounded(a: str, b: str, max_dist: int) -> int | None:
    """Compute optimal string alignment distance <= max_dist, returning None if exceeded."""
    if max_dist < 0:
        return None
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if abs(la - lb) > max_dist:
        return None
    if la == 0:
        return lb if lb <= max_dist else None
    if lb == 0:
        return la if la <= max_dist else None

    prev_prev = list(range(lb + 1))
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        curr = [i] + [0] * lb
        row_min = i
        ca = a[i - 1]
        for j in range(1, lb + 1):
            cb = b[j - 1]
            cost = 0 if ca == cb else 1
            best = min(
                prev[j] + 1,
                curr[j - 1] + 1,
                prev[j - 1] + cost,
            )
            if (
                i > 1
                and j > 1
                and ca == b[j - 2]
                and a[i - 2] == cb
            ):
                best = min(best, prev_prev[j - 2] + 1)
            curr[j] = best
            if best < row_min:
                row_min = best
        if row_min > max_dist:
            return None
        prev_prev = prev
        prev = curr
    return prev[lb] if prev[lb] <= max_dist else None


def _fuzzy_allowed_distance(token_len: int) -> int:
    if token_len < 5:
        return 0
    if token_len <= 7:
        return 1
    return 2


def _phrase_matches_public_text(
    phrase_tokens: list[str],
    public_tokens: Sequence[str],
    padded_public: str,
    *,
    allow_fuzzy: bool,
) -> tuple[bool, bool]:
    """Return (matched, is_fuzzy) for normalized phrase_tokens against public text."""
    if not phrase_tokens:
        return False, False
    if len(phrase_tokens) == 1 and phrase_tokens[0] in ACTIVATION_STOPWORDS:
        return False, False
    exact_phrase = f" {' '.join(phrase_tokens)} "
    if exact_phrase in padded_public:
        return True, False
    if not allow_fuzzy or len(phrase_tokens) != 1:
        return False, False
    target = phrase_tokens[0]
    max_dist = _fuzzy_allowed_distance(len(target))
    if max_dist <= 0:
        return False, False
    for pub_tok in public_tokens:
        if len(pub_tok) < 4 or pub_tok in ACTIVATION_STOPWORDS:
            continue
        if damerau_levenshtein_bounded(pub_tok, target, max_dist) is not None:
            return True, True
    return False, False


def match_character_public_address(
    character: CharacterRecord,
    public_tokens: Sequence[str],
    padded_public: str,
    *,
    include_aliases: bool = True,
) -> str | None:
    """Return wake reason if character name/tokens/aliases match public_text, else None."""
    if not public_tokens:
        return None

    name_tokens = _normalize_tokens(character.name)
    matched, is_fuzzy = _phrase_matches_public_text(
        name_tokens,
        public_tokens,
        padded_public,
        allow_fuzzy=(len(name_tokens) == 1),
    )
    if matched:
        return "fuzzy_name" if is_fuzzy else "exact_name"

    for tok in name_tokens:
        if len(tok) < 3 or tok in ACTIVATION_STOPWORDS:
            continue
        tok_match, tok_fuzzy = _phrase_matches_public_text(
            [tok],
            public_tokens,
            padded_public,
            allow_fuzzy=True,
        )
        if tok_match:
            return "fuzzy_name" if tok_fuzzy else "exact_name"

    if include_aliases:
        for alias in character.address_aliases:
            alias_tokens = _normalize_tokens(alias)
            a_match, a_fuzzy = _phrase_matches_public_text(
                alias_tokens,
                public_tokens,
                padded_public,
                allow_fuzzy=True,
            )
            if a_match:
                return "fuzzy_alias" if a_fuzzy else "exact_alias"

    return None


def _collect_parent_sticky_ids(parent_turn: TurnNodeRecord | None) -> set[str]:
    if parent_turn is None:
        return set()
    sticky: set[str] = set()
    if parent_turn.actor_id and parent_turn.actor_id not in _SENTINEL_ACTORS:
        sticky.add(parent_turn.actor_id)
    if (
        parent_turn.pre_turn.active_speaker_id
        and parent_turn.pre_turn.active_speaker_id not in _SENTINEL_ACTORS
    ):
        sticky.add(parent_turn.pre_turn.active_speaker_id)
    for cid in parent_turn.pre_turn.speaker_order:
        if cid and cid not in _SENTINEL_ACTORS:
            sticky.add(cid)
    for cid, cog in (parent_turn.cognitions or {}).items():
        if cog is not None and not cog.skipped and cid not in _SENTINEL_ACTORS:
            sticky.add(cid)
    for whisper in parent_turn.whispers or ():
        if whisper.character_id and whisper.character_id not in _SENTINEL_ACTORS:
            sticky.add(whisper.character_id)
    return sticky


def evaluate_bundled_character_activations(
    *,
    present_characters: Sequence[CharacterRecord],
    decomposed_message: DecomposedUserMessage,
    parent_turn: TurnNodeRecord | None,
    phase1_selected_bundled_ids: set[str] | None = None,
) -> BundledActivationResult:
    """Partition co-present characters into awake cast vs. dormant background locals."""
    result = BundledActivationResult()
    if not present_characters:
        return result

    public_tokens = _normalize_tokens(decomposed_message.public_text)
    padded_public = f" {' '.join(public_tokens)} " if public_tokens else ""
    library_present_count = sum(
        1 for c in present_characters if c.character_scope != "world_bundled"
    )
    sticky_ids = _collect_parent_sticky_ids(parent_turn)
    selected_p1 = phase1_selected_bundled_ids or set()

    explicit_matches_by_id: dict[str, str] = {}
    for c in present_characters:
        if c.id in decomposed_message.whispers_by_character_id:
            explicit_matches_by_id[c.id] = "mention"
            continue
        reason = match_character_public_address(
            c,
            public_tokens,
            padded_public,
            include_aliases=(c.character_scope == "world_bundled" or bool(c.address_aliases)),
        )
        if reason is not None:
            explicit_matches_by_id[c.id] = reason

    all_addressed_ids = set(explicit_matches_by_id.keys()) | set(
        decomposed_message.whispers_by_character_id.keys()
    )
    has_strict_whisper_redirect = bool(
        decomposed_message.whispers_by_character_id
    ) and not bool(decomposed_message.public_text.strip())

    for c in present_characters:
        if c.character_scope != "world_bundled":
            result.awake_characters.append(c)
            continue

        direct_reason = explicit_matches_by_id.get(c.id)
        if direct_reason is not None:
            result.awake_characters.append(c)
            result.wake_reasons[c.id] = direct_reason
            continue

        if library_present_count == 0:
            result.awake_characters.append(c)
            result.wake_reasons[c.id] = "no_library_safety_net"
            continue

        if c.id in selected_p1:
            result.awake_characters.append(c)
            result.wake_reasons[c.id] = "phase1_selected"
            continue

        if c.id in sticky_ids:
            redirected_away = has_strict_whisper_redirect or bool(
                all_addressed_ids - {c.id}
            )
            if not redirected_away:
                result.awake_characters.append(c)
                result.wake_reasons[c.id] = "sticky_followup"
                continue

        result.dormant_bundled_characters.append(c)

    return result


def _appointment_targets_player(appt: Any) -> bool:
    attendees = getattr(appt, "meeting_with", None) or ()
    return (not attendees) or any(getattr(att, "kind", None) == "player" for att in attendees)


def is_bundled_character_promoted(
    character_id: str,
    parties: Sequence[PartyRecord] | None,
    character_states: Mapping[str, CharacterStateSnapshot] | None,
) -> bool:
    """Return True if bundled char is in player's party or holds an active player appointment."""
    for p in parties or ():
        is_member = character_id in p.member_ids
        in_player_party = USER_PARTY_MEMBER_ID in p.member_ids
        if is_member and in_player_party:
            return True
        if p.movement_plan is not None:
            for appt in p.movement_plan.appointments:
                if appt.status not in _ACTIVE_APPOINTMENT_STATUSES:
                    continue
                if is_member and _appointment_targets_player(appt):
                    return True
                if in_player_party and any(
                    getattr(att, "kind", None) == "character"
                    and getattr(att, "id", None) == character_id
                    for att in (getattr(appt, "meeting_with", None) or ())
                ):
                    return True
    st = (character_states or {}).get(character_id)
    if st is not None and st.movement_plan is not None:
        for appt in st.movement_plan.appointments:
            if appt.status in _ACTIVE_APPOINTMENT_STATUSES and _appointment_targets_player(appt):
                return True
    return False


def filter_eligible_mention_characters(
    participants: Sequence[CharacterRecord],
    *,
    present_character_ids: set[str],
    met_character_ids: Sequence[str] | set[str] | None,
    parties: Sequence[PartyRecord] | None,
    character_states: Mapping[str, CharacterStateSnapshot] | None,
    unlock_lore: bool,
    always_allow_character_ids: set[str] | None = None,
) -> list[CharacterRecord]:
    """Exclude unmet, non-promoted off-site world_bundled characters in Player Mode."""
    if unlock_lore:
        return list(participants)
    met_set = set(met_character_ids or ())
    always_allow = always_allow_character_ids or set()
    eligible: list[CharacterRecord] = []
    for c in participants:
        if (
            c.character_scope != "world_bundled"
            or c.id in present_character_ids
            or c.id in met_set
            or is_bundled_character_promoted(c.id, parties, character_states)
            or c.id in always_allow
        ):
            eligible.append(c)
    return eligible
