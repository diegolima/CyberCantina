"""Scene-flag merging, prose-verified persona gossip exchange, and persona unlock tracking."""

from __future__ import annotations

import re
from typing import Any

from app.schemas.character import (
    CharacterRecord,
    CharacterStateSnapshot,
)
from app.schemas.persona import (
    PersonaKnowledgeProvenance,
    PersonaRecord,
    PersonaTurnStateSnapshot,
)
from app.schemas.turn import PersonaGossipEvent

def merge_scene_flags(
    existing_flags: list[str],
    updated_flags: list[str],
    removed_flags: list[str] | None = None,
    max_flags: int = 10,
) -> list[str]:
    """Merge new scene/inventory/world flags into existing_flags without overwriting prior flags,
    applying removals and maintaining a sliding FIFO window of at most max_flags."""
    remove_set = {f.strip().lower() for f in (removed_flags or []) if f.strip()}
    additions: list[str] = []
    for raw in updated_flags:
        cleaned = raw.strip()
        if not cleaned:
            continue
        if cleaned.startswith("-") and len(cleaned) > 1:
            remove_set.add(cleaned[1:].strip().lower())
        elif cleaned.startswith("+") and len(cleaned) > 1:
            additions.append(cleaned[1:].strip())
        else:
            additions.append(cleaned)

    merged: list[str] = []
    seen_lower: set[str] = set()
    for flag in existing_flags:
        f_clean = flag.strip()
        f_low = f_clean.lower()
        if f_clean and f_low not in remove_set and f_low not in seen_lower:
            merged.append(f_clean)
            seen_lower.add(f_low)

    for flag in additions:
        f_low = flag.lower()
        if f_low not in remove_set and f_low not in seen_lower:
            merged.append(flag)
            seen_lower.add(f_low)

    if max_flags > 0 and len(merged) > max_flags:
        merged = merged[-max_flags:]

    return merged


_QUOTED_DIALOGUE_RE = re.compile(r'"([^"\n]+)"|\u201c([^\u201d\n]+)\u201d')
_DIRECTIONAL_PREP_RE = re.compile(
    r"\b(?:to|toward|towards|at|with|for|about|from|against|near|beside|past)\s*$",
    re.I,
)
_SPEECH_VERBS_ALT = (
    r"(?:said|says|asked|asks|whispered|whispers|muttered|mutters|warned|warns|"
    r"replied|replies|answered|answers|added|adds|murmured|murmurs|snapped|snaps|"
    r"called|calls|shouted|shouts|told|tells|groaned|groans|laughed|laughs|"
    r"sighed|sighs|explained|explains|admitted|admits|confessed|confesses|"
    r"breathed|breathes|hissed|hisses|spoke|speaks)"
)
_SPEECH_ATTRIBUTION_VERB_RE = re.compile(rf"\b{_SPEECH_VERBS_ALT}\b", re.I)
_TRANSITIVE_RECIPIENT_PREFIX_RE = re.compile(
    r"(?:\b\w+\s+(?:told|tells|asked|asks|warned|warns|assured|assures|"
    r"informed|informs|reminded|reminds|promised|promises|begged|begs|"
    r"urged|urges|addressed|addresses)|"
    r"\b(?:told|tells))\s*$",
    re.I,
)
_NON_NPC_SPEAKER_TAG_RE = re.compile(
    rf"\b(?:(?:you|i)\s+{_SPEECH_VERBS_ALT}|"
    rf"(?:the|a|an)\s+[a-z]+\s+{_SPEECH_VERBS_ALT})\b",
    re.I,
)
_AGE_PREFIX_WORDS = (
    r"(?:age(?:d)?|turning|turned|turns|i['’]?m|he['’]?s|she['’]?s|they['’]?re|you['’]?re)"
)
_AGE_SUFFIX_WORDS = r"(?:years?\s+old|yrs?\s+old|y/?o)"
_NON_AGE_UNIT_FOLLOW_RE = re.compile(
    r"^\s*(?:%|(?:credits?|creds?|dollars?|euros?|coins?|chips?|bucks?|meters?|metres?|"
    r"feet|ft|miles?|km|yards?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|"
    r"seconds?|secs?|rounds?|shots?|percent|kg|lbs?|pounds?|floors?|steps?|blocks?|"
    r"crates?|bottles?|drinks?)\b)",
    re.I,
)


def _build_character_name_patterns(
    present_characters: list[CharacterRecord],
) -> list[tuple[str, re.Pattern[str]]]:
    """Build non-possessive word-boundary patterns for present character names & unique first names."""
    first_name_counts: dict[str, int] = {}
    for ch in present_characters:
        parts = ch.name.strip().split()
        if parts and len(parts[0]) >= 2:
            first_low = parts[0].lower()
            first_name_counts[first_low] = first_name_counts.get(first_low, 0) + 1

    patterns: list[tuple[str, re.Pattern[str]]] = []
    for ch in present_characters:
        full_name = ch.name.strip()
        if not full_name:
            continue
        aliases = [full_name]
        parts = full_name.split()
        if parts and len(parts[0]) >= 2 and first_name_counts.get(parts[0].lower(), 0) == 1:
            if parts[0].lower() != full_name.lower():
                aliases.append(parts[0])
        alias_alt = "|".join(re.escape(a) for a in sorted(aliases, key=len, reverse=True))
        pat = re.compile(rf"\b(?:{alias_alt})\b(?!['’]s\b)", re.I)
        patterns.append((ch.id, pat))
    return patterns


def _find_clause_speakers(
    clause: str,
    name_patterns: list[tuple[str, re.Pattern[str]]],
) -> list[tuple[int, str]]:
    """Return ordered (char_offset, character_id) hits excluding prepositional/transitive objects."""
    hits: list[tuple[int, str]] = []
    for cid, pat in name_patterns:
        for m in pat.finditer(clause):
            prefix = clause[max(0, m.start() - 36) : m.start()]
            if _DIRECTIONAL_PREP_RE.search(prefix) or _TRANSITIVE_RECIPIENT_PREFIX_RE.search(prefix):
                continue
            hits.append((m.start(), cid))
    hits.sort(key=lambda item: item[0])
    return hits


def _attribute_quote_speakers(
    raw_prose: str,
    q_start: int,
    q_end: int,
    quote_inner: str,
    *,
    present_char_ids: set[str],
    name_patterns: list[tuple[str, re.Pattern[str]]],
    speaker_id: str | None,
) -> set[str]:
    """Attribute a quoted dialogue span to its likely speaker(s) in present_characters."""
    para_sep = raw_prose.rfind("\n\n", 0, q_start)
    para_start = (para_sep + 2) if para_sep != -1 else 0
    para_end_sep = raw_prose.find("\n\n", q_end)
    para_end = para_end_sep if para_end_sep != -1 else len(raw_prose)

    # 1. Immediate post-quote speech tag (e.g., '"...", Bob warned.' or '"..." Bob said.')
    post_limit = min(para_end, q_end + 56)
    post_slice = raw_prose[q_end:post_limit]
    term_idx = len(post_slice)
    for sep in (".", "!", "?", "\n", '"', "\u201c"):
        idx = post_slice.find(sep)
        if idx != -1 and idx < term_idx:
            term_idx = idx
    post_clause = post_slice[:term_idx]
    post_hits = _find_clause_speakers(post_clause, name_patterns)
    if post_hits and (
        quote_inner.rstrip().endswith(",") or _SPEECH_ATTRIBUTION_VERB_RE.search(post_clause)
    ):
        return {post_hits[0][1]}
    if _SPEECH_ATTRIBUTION_VERB_RE.search(post_clause) and _NON_NPC_SPEAKER_TAG_RE.search(post_clause):
        return set()

    # 2. Immediate pre-quote clause in the same sentence/line
    pre_window = raw_prose[max(para_start, q_start - 100) : q_start]
    clause_cut = 0
    for sep in (".", "!", "?", "\n", '"', "\u201d"):
        idx = pre_window.rfind(sep)
        if idx != -1 and idx + 1 > clause_cut:
            clause_cut = idx + 1
    pre_clause = pre_window[clause_cut:]
    pre_hits = _find_clause_speakers(pre_clause, name_patterns)
    if pre_hits:
        return {pre_hits[-1][1]}
    if _NON_NPC_SPEAKER_TAG_RE.search(pre_clause):
        return set()

    # 3. Continuation quote or unattributed dialogue: prefer explicit turn speaker_id if present
    if speaker_id and speaker_id in present_char_ids:
        return {speaker_id}

    # 4. Legacy caller compatibility when speaker_id is omitted: check paragraph prefix subjects (no wildcard)
    para_prefix = raw_prose[para_start:q_start]
    para_hits = _find_clause_speakers(para_prefix, name_patterns)
    if para_hits:
        return {para_hits[-1][1]}
    return set()


def _match_secret_keyword_in_quote(
    quote_text: str,
    *,
    trait_key: str,
    kw_clean: str,
) -> re.Match[str] | None:
    """Match a secret trigger keyword inside quoted dialogue, requiring age context for bare numbers."""
    if trait_key == "age" and kw_clean.isdigit():
        age_pattern = (
            rf"(?:\b{_AGE_PREFIX_WORDS}\s+{re.escape(kw_clean)}\b|"
            rf"\b{re.escape(kw_clean)}\s*{_AGE_SUFFIX_WORDS}\b)"
        )
        m = re.search(age_pattern, quote_text, flags=re.I)
        if m is not None and _NON_AGE_UNIT_FOLLOW_RE.match(quote_text[m.end() :]):
            return None
        return m
    if len(kw_clean) >= 3 or (trait_key == "age" and len(kw_clean) >= 1):
        return re.search(rf"\b{re.escape(kw_clean)}\b", quote_text, flags=re.I)
    return None


def verify_prose_gossip_exchanges(
    *,
    raw_prose: str,
    present_characters: list[CharacterRecord],
    all_character_states: dict[str, CharacterStateSnapshot],
    persona_snapshot: PersonaRecord | None,
    current_player_state: PersonaTurnStateSnapshot | None = None,
    speaker_id: str | None = None,
) -> list[PersonaGossipEvent]:
    """Inspect raw_prose to verify if an NPC possessing a secret verbalized it in quoted dialogue.

    Prose-Verified Gossip Protocol:
    1. Both source and recipient NPCs must be present in the room.
    2. The source NPC must already have unlocked the secret trait in their unlocked_persona_keys.
    3. The recipient NPC must NOT already have unlocked the secret trait.
    4. The secret's keyword or title must appear inside quoted dialogue attributed to the source NPC
       (with explicit age context required for purely numeric age secrets).
    """
    if persona_snapshot is None or len(present_characters) < 2 or not raw_prose.strip():
        return []

    quote_spans: list[tuple[str, int, int]] = []
    for qm in _QUOTED_DIALOGUE_RE.finditer(raw_prose):
        inner = qm.group(1) if qm.group(1) is not None else (qm.group(2) or "")
        if inner.strip():
            quote_spans.append((inner, qm.start(), qm.end()))
    if not quote_spans:
        return []

    present_char_ids = {c.id for c in present_characters}
    name_patterns = _build_character_name_patterns(present_characters)
    attributed_quotes: list[tuple[str, set[str]]] = [
        (
            inner,
            _attribute_quote_speakers(
                raw_prose,
                q_start,
                q_end,
                inner,
                present_char_ids=present_char_ids,
                name_patterns=name_patterns,
                speaker_id=speaker_id,
            ),
        )
        for inner, q_start, q_end in quote_spans
    ]

    # Build map of secret trait_key -> list of trigger keywords
    trait_keywords_map: dict[str, list[str]] = {}
    if persona_snapshot.age and persona_snapshot.age_is_secret:
        trait_keywords_map["age"] = [str(persona_snapshot.age).strip().lower()]

    player_items = (
        (current_player_state.equipped + current_player_state.inventory)
        if current_player_state is not None
        else (persona_snapshot.equipped + persona_snapshot.inventory)
    )
    for it in player_items:
        if it.is_secret:
            kws = list(it.trigger_keywords) or [it.name.lower()]
            trait_keywords_map[it.id] = [k.strip().lower() for k in kws if k.strip()]

    for lore in persona_snapshot.lore_entries:
        if lore.is_secret:
            kws = list(lore.trigger_keywords) or [lore.title.lower()]
            trait_keywords_map[lore.id] = [k.strip().lower() for k in kws if k.strip()]

    events: list[PersonaGossipEvent] = []

    for src in present_characters:
        src_state = all_character_states.get(src.id)
        if not src_state:
            continue
        src_keys = set(src_state.unlocked_persona_keys)
        if not src_keys:
            continue

        for trait_key in src_keys:
            kw_candidates = trait_keywords_map.get(trait_key, [])
            matched_snippet = None
            for quote_text, quote_speakers in attributed_quotes:
                if src.id not in quote_speakers:
                    continue
                for kw in kw_candidates:
                    kw_clean = kw.strip().lower()
                    m = _match_secret_keyword_in_quote(
                        quote_text,
                        trait_key=trait_key,
                        kw_clean=kw_clean,
                    )
                    if m:
                        start = max(0, m.start() - 25)
                        end = min(len(quote_text), m.end() + 25)
                        matched_snippet = quote_text[start:end].strip()
                        break
                if matched_snippet:
                    break

            if not matched_snippet:
                continue

            for recipient in present_characters:
                if recipient.id == src.id:
                    continue
                rec_state = all_character_states.get(recipient.id)
                if rec_state and trait_key not in rec_state.unlocked_persona_keys:
                    if not any(
                        e.recipient_character_id == recipient.id and e.trait_key == trait_key
                        for e in events
                    ):
                        events.append(
                            PersonaGossipEvent(
                                source_character_id=src.id,
                                recipient_character_id=recipient.id,
                                trait_key=trait_key,
                                verbatim_reference=matched_snippet,
                            )
                        )

    return events


def _extract_provenance_display_label(entry: Any) -> str | None:
    """Safely extract display_label from either a PersonaKnowledgeProvenance or a hydrated dict."""
    raw = entry.get("display_label") if isinstance(entry, dict) else getattr(entry, "display_label", None)
    if isinstance(raw, str):
        cleaned = raw.strip()[:200]
        if cleaned:
            return cleaned
    return None


def _resolve_persona_trait_display_label(
    trait_key: str,
    *,
    current_player_state: PersonaTurnStateSnapshot | None,
    persona_snapshot: PersonaRecord | None,
) -> str | None:
    """Resolve a human-readable snapshot label ('Age: ...', 'Item: ...', 'Lore: ...') for an unlocked key."""
    if trait_key == "age":
        clean_age = str(persona_snapshot.age).strip() if persona_snapshot and persona_snapshot.age else ""
        if clean_age:
            return f"Age: {clean_age}"[:200]
        return None
    if current_player_state is not None:
        for it in [*current_player_state.equipped, *current_player_state.inventory]:
            if it.id == trait_key and it.name.strip():
                return f"Item: {it.name.strip()}"[:200]
    if persona_snapshot is not None:
        for it in [*persona_snapshot.equipped, *persona_snapshot.inventory]:
            if it.id == trait_key and it.name.strip():
                return f"Item: {it.name.strip()}"[:200]
        for lore in persona_snapshot.lore_entries:
            if lore.id == trait_key and lore.title.strip():
                return f"Lore: {lore.title.strip()}"[:200]
    return None


def apply_turn_persona_state_and_gossip(
    *,
    turn_id: str,
    present_characters: list[CharacterRecord],
    character_states: dict[str, CharacterStateSnapshot],
    current_player_state: PersonaTurnStateSnapshot | None,
    player_revealed_keys: list[str],
    verified_gossip_events: list[PersonaGossipEvent],
    persona_snapshot: PersonaRecord | None = None,
) -> tuple[dict[str, CharacterStateSnapshot], PersonaTurnStateSnapshot | None]:
    """Persist turn state mutations for personas and NPC epistemic unlocks."""
    updated = dict(character_states)

    for ch in present_characters:
        st = updated.get(ch.id)
        if st is None:
            continue
        keys = list(st.unlocked_persona_keys)
        prov = dict(st.persona_knowledge_provenance)
        changed = False

        # 1. Direct player revelation to present NPCs
        for k in player_revealed_keys:
            if k not in keys:
                keys.append(k)
                prov[k] = PersonaKnowledgeProvenance(
                    unlocked_at_turn_id=turn_id,
                    learned_from="player",
                    display_label=_resolve_persona_trait_display_label(
                        k,
                        current_player_state=current_player_state,
                        persona_snapshot=persona_snapshot,
                    ),
                )
                changed = True

        # 2. Verified gossip to recipient NPCs
        for ev in verified_gossip_events:
            if ev.recipient_character_id == ch.id:
                if ev.trait_key not in keys:
                    keys.append(ev.trait_key)
                    label = _resolve_persona_trait_display_label(
                        ev.trait_key,
                        current_player_state=current_player_state,
                        persona_snapshot=persona_snapshot,
                    )
                    if label is None:
                        src_st = updated.get(ev.source_character_id) or character_states.get(
                            ev.source_character_id
                        )
                        if src_st is not None:
                            label = _extract_provenance_display_label(
                                (src_st.persona_knowledge_provenance or {}).get(ev.trait_key)
                            )
                    prov[ev.trait_key] = PersonaKnowledgeProvenance(
                        unlocked_at_turn_id=turn_id,
                        learned_from=ev.source_character_id,
                        display_label=label,
                    )
                    changed = True

        if changed:
            updated[ch.id] = st.model_copy(
                update={
                    "unlocked_persona_keys": keys,
                    "persona_knowledge_provenance": prov,
                }
            )

    return updated, current_player_state
