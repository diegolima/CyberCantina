"""Item token matching, mood normalization, and relationship stance formatting."""

from __future__ import annotations

import logging
import re

from app.engine.affective_engine import (
    canonicalize_relational_events,
    canonicalize_relational_target_token,
)
from app.schemas.affective import RelationalEventSpec
from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
    ItemInstance,
)
from collections.abc import Sequence

logger = logging.getLogger("cybercantina.character_agent")


_TRAILING_FILLER_WORDS = {
    "a",
    "an",
    "the",
    "and",
    "or",
    "but",
    "of",
    "in",
    "on",
    "at",
    "to",
    "for",
    "with",
    "from",
    "by",
    "as",
    "while",
    "beneath",
    "under",
    "over",
    "into",
    "her",
    "his",
    "their",
    "its",
    "my",
    "your",
    "is",
    "are",
    "was",
    "were",
    "feeling",
    "currently",
    "very",
    "quite",
}


_LEADING_FILLER_WORDS = {
    "she",
    "he",
    "they",
    "i",
    "is",
    "are",
    "was",
    "feels",
    "feeling",
    "currently",
    "a",
    "an",
    "the",
}


_GENERIC_ITEM_ADJECTIVES = {
    "dark",
    "light",
    "heavy",
    "worn",
    "old",
    "new",
    "small",
    "large",
    "black",
    "white",
    "work",
    "utility",
    "stained",
    "leather",
    "concealed",
}


_USER_ALIASES = {
    "user",
    "player",
    "protagonist",
    "you",
    "the user",
    "the player",
    "the protagonist",
    "stranger",
}


_NARRATOR_ALIASES = {
    "__narrator__",
    "__solo__",
    "__fast_travel__",
    "narrator",
    "the narrator",
    "gm",
    "game master",
    "director",
}


_ITEM_ARTICLES = {
    "a",
    "an",
    "the",
    "my",
    "his",
    "her",
    "their",
    "your",
    "some",
    "this",
    "that",
}


def normalize_inventory_item(raw: str | ItemInstance) -> str:
    """Normalize an inventory item label by stripping state tags like '[Worn]' or '(equipped)'."""
    raw_str = raw.name if isinstance(raw, ItemInstance) else str(raw)
    s = raw_str.strip().lower()
    s = re.sub(
        r"^\[(?:worn|carried|equipped|held|stashed|clothing|item|object)\]\s*",
        "",
        s,
    )
    s = re.sub(
        r"\s*\((?:worn|carried|equipped|held|stashed|clothing|item|object)\)$",
        "",
        s,
    )
    return s.strip()


def clean_equipped_display_label(raw: str | ItemInstance) -> str:
    """Strip redundant '[Worn]' / '[Equipped]' prefixes when storing into the dedicated equipped list."""
    raw_str = raw.name if isinstance(raw, ItemInstance) else str(raw)
    s = raw_str.strip()
    s = re.sub(r"^[+-]\s*", "", s)
    s = re.sub(
        r"^\[(?:worn|equipped|held|clothing)\]\s*",
        "",
        s,
        flags=re.I,
    )
    s = re.sub(
        r"\s*\((?:worn|equipped|held)\)$",
        "",
        s,
        flags=re.I,
    )
    return s.strip()


def _significant_item_tokens(norm_str: str) -> list[str]:
    stripped = re.sub(r"^[a-z0-9]+'s\s+", "", norm_str.strip().lower())
    return [
        t
        for t in re.findall(r"[a-z0-9]+", stripped)
        if t not in _ITEM_ARTICLES and len(t) >= 2
    ]


def item_names_match_word_bounded(a_raw: str | ItemInstance, b_raw: str | ItemInstance) -> bool:
    """Match item labels strictly on exact normalized name or whole-word significant token subset."""
    a_norm = normalize_inventory_item(a_raw)
    b_norm = normalize_inventory_item(b_raw)
    if not a_norm or not b_norm:
        return False
    if a_norm == b_norm:
        return True

    a_tokens = _significant_item_tokens(a_norm)
    b_tokens = _significant_item_tokens(b_norm)
    if not a_tokens or not b_tokens:
        return False

    a_set = set(a_tokens)
    b_set = set(b_tokens)
    if a_set == b_set:
        return True

    if a_set.issubset(b_set):
        return any(len(t) >= 3 and t not in _GENERIC_ITEM_ADJECTIVES for t in a_set)
    if b_set.issubset(a_set):
        return any(len(t) >= 3 and t not in _GENERIC_ITEM_ADJECTIVES for t in b_set)
    return False


_NEAR_DUP_DESCRIPTOR_ADJECTIVES: frozenset[str] = _GENERIC_ITEM_ADJECTIVES | {
    "ornate",
    "tarnished",
    "rusted",
    "rusty",
    "battered",
    "cracked",
    "chipped",
    "broken",
    "faded",
    "weathered",
    "polished",
    "dull",
    "scratched",
    "dusty",
    "spare",
    "extra",
    "tiny",
    "shiny",
    "simple",
    "plain",
    "fancy",
}


def items_near_duplicate(a_raw: str | ItemInstance, b_raw: str | ItemInstance) -> bool:
    """Return True when two item names refer to the same or paraphrased object (e.g. adjective swaps)."""
    if item_names_match_word_bounded(a_raw, b_raw):
        return True
    a_tokens = _significant_item_tokens(normalize_inventory_item(a_raw))
    b_tokens = _significant_item_tokens(normalize_inventory_item(b_raw))
    if not a_tokens or not b_tokens:
        return False

    a_core = [t for t in a_tokens if t not in _NEAR_DUP_DESCRIPTOR_ADJECTIVES]
    b_core = [t for t in b_tokens if t not in _NEAR_DUP_DESCRIPTOR_ADJECTIVES]
    if not a_core or not b_core:
        return False

    a_set = set(a_core)
    b_set = set(b_core)
    if a_set == b_set:
        return True

    head_a = a_core[-1]
    head_b = b_core[-1]
    if head_a != head_b or len(head_a) < 3:
        return False
    if a_set <= b_set or b_set <= a_set:
        return True
    union = a_set | b_set
    if not union:
        return False
    return (len(a_set & b_set) / len(union)) >= 0.5


def matches_inventory_query(existing_item: str | ItemInstance, queries: set[str]) -> bool:
    """Return True if existing_item matches any query by exact normalized name or whole-word token subset."""
    if not queries:
        return False
    raw_str = existing_item.name if isinstance(existing_item, ItemInstance) else str(existing_item)
    ex_low = raw_str.strip().lower()
    ex_norm = normalize_inventory_item(raw_str)
    if ex_low in queries or ex_norm in queries:
        return True
    return any(item_names_match_word_bounded(ex_norm, q) for q in queries)


def match_best_item_instance(
    candidates: Sequence[ItemInstance],
    raw_query: str,
) -> int | None:
    """Find the single best matching ItemInstance index for raw_query using word-bounded matching."""
    q_norm = normalize_inventory_item(raw_query)
    if not q_norm or not candidates:
        return None
    for idx, cand in enumerate(candidates):
        if normalize_inventory_item(cand.name) == q_norm:
            return idx

    q_tokens = set(_significant_item_tokens(q_norm))
    best_idx: int | None = None
    best_score = 0
    for idx, cand in enumerate(candidates):
        if item_names_match_word_bounded(cand.name, q_norm):
            c_tokens = set(_significant_item_tokens(normalize_inventory_item(cand.name)))
            overlap = len(q_tokens & c_tokens)
            if overlap > best_score:
                best_score = overlap
                best_idx = idx
    return best_idx


def normalize_mood_label(raw: str, fallback: str = "Observant and composed") -> str:
    """Normalize an affective mood string into a crisp 2-4 word evocative mood description."""
    cleaned = re.sub(r"\s*\((?:valence|arousal)[^)]*\)", "", raw or "", flags=re.I)
    cleaned = re.sub(r"^\[mood:\s*([^\]]+)\]", r"\1", cleaned, flags=re.I)
    cleaned = cleaned.strip().strip("\"'`*_.-:;! ")
    if not cleaned:
        cleaned = fallback.strip() or "Observant and composed"

    # Prefer the primary clause before explanatory conjunctions or semicolons when over-verbose
    words_all = cleaned.split()
    if len(words_all) > 4:
        clause = re.split(
            r"[;:.!?\n]|(?:\s+[—–-]\s+)|\b(?:because|while|beneath|despite|after|when|as\s+(?:she|he|they))\b",
            cleaned,
            maxsplit=1,
            flags=re.I,
        )[0].strip()
        if len(clause.split()) >= 2:
            cleaned = clause

    words = [w.strip(",;:!?.") for w in cleaned.split() if w.strip(",;:!?.")]
    while len(words) > 2 and words[0].lower() in _LEADING_FILLER_WORDS:
        words.pop(0)

    if len(words) > 4:
        words = words[:4]
    while len(words) > 2 and words[-1].lower() in _TRAILING_FILLER_WORDS:
        words.pop()

    if len(words) == 1:
        single = words[0].capitalize()
        return f"{single} and observant" if single.lower() != "observant" else "Observant and composed"
    if not words:
        return fallback or "Observant and composed"

    result = " ".join(words)
    return result[0].upper() + result[1:]


def _clamp_sentence(text: str, max_chars: int = 160) -> str:
    """Normalize a stance note into a single clean sentence."""
    s = re.sub(r"\s+", " ", (text or "").strip()).strip("\"'")
    if not s:
        return ""
    first_sent = re.split(r"(?<=[.!?])\s+", s, maxsplit=1)[0].strip()
    if len(first_sent) > max_chars:
        first_sent = first_sent[: max_chars - 1].rsplit(" ", 1)[0].rstrip(",;:") + "."
    if first_sent and first_sent[-1] not in ".!?":
        first_sent += "."
    return first_sent


def normalize_stance_updates(
    raw_stances: dict[str, str],
    *,
    self_id: str,
    self_name: str = "",
    persona_name: str | None = None,
    known_characters: list[CharacterRecord] | None = None,
    primary_target_id: str | None = None,
) -> dict[str, str]:
    """Enforce strict allow-list of primary_target_id/'user' and known campaign character IDs (excluding self)."""
    if not raw_stances:
        return {}
    chars = known_characters or []
    eff_primary = (primary_target_id or "").strip() or "user"
    allowed_target_ids: set[str] = {eff_primary} | {c.id for c in chars if c.id != self_id}
    character_name_map: dict[str, str] = {c.id: c.name for c in chars if c.id != self_id}
    character_aliases_map: dict[str, list[str]] = {
        c.id: list(c.address_aliases)
        for c in chars
        if c.id != self_id and getattr(c, "address_aliases", None)
    }
    normalized: dict[str, str] = {}

    for raw_target, raw_note in raw_stances.items():
        target_clean = raw_target.strip()
        note_clean = _clamp_sentence(raw_note)
        if not target_clean or not note_clean:
            continue

        canonical_key = canonicalize_relational_target_token(
            target_clean,
            self_id=self_id,
            self_name=self_name,
            persona_name=persona_name,
            allowed_target_ids=allowed_target_ids,
            character_name_map=character_name_map,
            character_aliases_map=character_aliases_map,
            primary_target_id=eff_primary,
        )
        if canonical_key is not None and canonical_key != self_id:
            normalized[canonical_key] = note_clean

    return normalized


def normalize_relational_event_targets(
    raw_events: Sequence[RelationalEventSpec],
    *,
    self_id: str,
    self_name: str = "",
    persona_name: str | None = None,
    known_characters: Sequence[CharacterRecord] | None = None,
    primary_target_id: str | None = None,
) -> list[RelationalEventSpec]:
    """Canonicalize RelationalEventSpec targets against known participants and user/persona aliases."""
    if not raw_events:
        return []
    chars = list(known_characters or ())
    eff_primary = (primary_target_id or "").strip() or "user"
    allowed_target_ids: set[str] = {eff_primary} | {c.id for c in chars if c.id != self_id}
    character_name_map: dict[str, str] = {c.id: c.name for c in chars if c.id != self_id}
    character_aliases_map: dict[str, list[str]] = {
        c.id: list(c.address_aliases)
        for c in chars
        if c.id != self_id and getattr(c, "address_aliases", None)
    }
    return canonicalize_relational_events(
        raw_events,
        self_id=self_id,
        self_name=self_name,
        persona_name=persona_name,
        allowed_target_ids=allowed_target_ids,
        character_name_map=character_name_map,
        character_aliases_map=character_aliases_map,
        primary_target_id=eff_primary,
    )


def format_relationship_notes_for_prompt(
    relationship_notes: dict[str, str],
    character_name_map: dict[str, str] | None = None,
    *,
    primary_target_id: str | None = None,
) -> str:
    """Format canonical relationship_notes using human-readable character names for prompts."""
    if not relationship_notes:
        return "None"
    lookup = character_name_map or {}
    parts: list[str] = []
    for key, note in relationship_notes.items():
        if key == "user":
            label = lookup.get(primary_target_id, "Player (user)") if primary_target_id else "Player (user)"
        else:
            label = lookup.get(key, key)
        parts.append(f"{label}: {note}")
    return "; ".join(parts)


_HEURISTIC_CONSUME_RE = re.compile(
    r"\b(?:drink|drinks|drank|eat|eats|ate|swallow|swallows|swallowed|"
    r"burn|burns|burned|burnt|tear\s+up|tears\s+up|tore\s+up|shatter|shatters|shattered|"
    r"expend|expends|expended|consume|consumes|consumed|finish\s+off|finishes\s+off)\b",
    re.IGNORECASE,
)

_PLAYER_CONSUME_RE = re.compile(
    r"\b(?:i|you)\s+(?:drink|drinks|drank|eat|eats|ate|swallow|swallows|swallowed|"
    r"burn|burns|burned|burnt|tear\s+up|tears\s+up|tore\s+up|shatter|shatters|shattered|"
    r"expend|expends|expended|consume|consumes|consumed|finish\s+off|finishes\s+off)\b",
    re.IGNORECASE,
)


def _segment_applies_for_consumed(
    seg_clean: str,
    *,
    consume_match: re.Match[str],
    from_user: bool,
    character: CharacterRecord,
    is_active_speaker: bool,
    present_characters: list[CharacterRecord],
) -> bool:
    seg_low = seg_clean.lower()
    char_first = character.name.split()[0].lower() if character.name.split() else character.name.lower()

    def _mentions(text: str, name: str, first: str) -> bool:
        return name.lower() in text or (
            len(first) >= 3 and bool(re.search(rf"\b{re.escape(first)}\b", text))
        )

    subject_ctx = seg_clean[max(0, consume_match.start() - 40) : consume_match.start()].lower()
    self_in_subject = _mentions(subject_ctx, character.name, char_first)
    if self_in_subject:
        return True

    # If the verb subject is explicitly the player or another NPC, do not attribute to self
    if re.search(r"\b(?:i|you)\s*$", subject_ctx) or _PLAYER_CONSUME_RE.search(
        seg_clean[max(0, consume_match.start() - 12) : consume_match.end()]
    ):
        return False
    for oc in present_characters:
        if oc.id == character.id:
            continue
        oc_first = oc.name.split()[0].lower() if oc.name.split() else oc.name.lower()
        if _mentions(subject_ctx, oc.name, oc_first):
            return False

    if _mentions(seg_low, character.name, char_first):
        return True
    if from_user:
        return False
    for oc in present_characters:
        if oc.id == character.id:
            continue
        oc_first = oc.name.split()[0].lower() if oc.name.split() else oc.name.lower()
        if _mentions(seg_low, oc.name, oc_first):
            return False
    return is_active_speaker


def extract_scoped_heuristic_consumed_items(
    *,
    character: CharacterRecord,
    is_active_speaker: bool,
    present_characters: list[CharacterRecord],
    user_message: str,
    raw_prose: str,
    prev_state: CharacterStateSnapshot,
) -> list[str]:
    """Identify held items consumed or destroyed by this character in prose for offline heuristic deltas."""
    consumed: list[str] = []
    segments: list[tuple[str, bool]] = [
        *[(s.strip(), True) for s in re.split(r"(?<=[.!?])\s+|\n+", user_message) if s.strip()],
        *[(s.strip(), False) for s in re.split(r"(?<=[.!?])\s+|\n+", raw_prose) if s.strip()],
    ]
    for seg_clean, from_user in segments:
        consume_match = _HEURISTIC_CONSUME_RE.search(seg_clean)
        if not consume_match:
            continue
        if not _segment_applies_for_consumed(
            seg_clean,
            consume_match=consume_match,
            from_user=from_user,
            character=character,
            is_active_speaker=is_active_speaker,
            present_characters=present_characters,
        ):
            continue
        seg_low = seg_clean.lower()
        for item in [*prev_state.equipped, *prev_state.inventory]:
            if isinstance(item, ItemInstance) and "permanent" in item.flags:
                continue
            norm = normalize_inventory_item(item)
            if not norm:
                continue
            label = item.name if isinstance(item, ItemInstance) else str(item)
            if norm in seg_low or any(
                re.search(rf"\b{re.escape(tok)}\b", seg_low)
                for tok in re.findall(r"[a-z0-9]{4,}", norm)
                if tok not in _GENERIC_ITEM_ADJECTIVES
            ):
                if label not in consumed:
                    consumed.append(label)
    return consumed


def split_consumed_from_removed(
    *,
    character: CharacterRecord,
    is_active_speaker: bool,
    present_characters: list[CharacterRecord],
    user_message: str,
    raw_prose: str,
    prev_state: CharacterStateSnapshot,
    inv_rem: list[str],
) -> tuple[list[str], list[str]]:
    """Split consumed items out of heuristic removed items using character-scoped matching."""
    inv_consumed = extract_scoped_heuristic_consumed_items(
        character=character,
        is_active_speaker=is_active_speaker,
        present_characters=present_characters,
        user_message=user_message,
        raw_prose=raw_prose,
        prev_state=prev_state,
    )
    if not inv_consumed:
        return inv_rem, []
    consumed_norms = {normalize_inventory_item(x) for x in inv_consumed}
    return [r for r in inv_rem if normalize_inventory_item(r) not in consumed_norms], inv_consumed
