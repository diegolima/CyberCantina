"""Relational target token canonicalization for CARE events and stance updates."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import re

from app.engine.affective.models import _NARRATOR_ALIASES, _USER_ALIASES
from app.schemas.affective import RelationalEventSpec

_LEADING_THE_RE = re.compile(r"^the\s+", re.IGNORECASE)
_TOKEN_STRIP_CHARS = ".,;:!?\"'()[]{}"


def _edit_distance_le_one(a: str, b: str) -> bool:
    """Return True if strings `a` and `b` differ by at most 1 insert, delete, substitute, or transpose."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diffs = [i for i in range(la) if a[i] != b[i]]
        if len(diffs) == 1:
            return True
        if len(diffs) == 2:
            i, j = diffs
            return j == i + 1 and a[i] == b[j] and a[j] == b[i]
        return False
    shorter, longer = (a, b) if la < lb else (b, a)
    i = 0
    j = 0
    skipped = False
    while i < len(shorter) and j < len(longer):
        if shorter[i] == longer[j]:
            i += 1
            j += 1
        elif not skipped:
            skipped = True
            j += 1
        else:
            return False
    return True


def _strip_leading_the(text: str) -> str:
    return _LEADING_THE_RE.sub("", text).strip()


def _resolve_char_id_prefix_or_typo(
    low: str,
    *,
    self_id: str,
    allowed_target_ids: set[str],
) -> str | None:
    if not (low.startswith("char_") and len(low) >= 9 and low[5:].isalnum()):
        return None
    candidates = [
        aid
        for aid in allowed_target_ids
        if aid != "user"
        and aid != self_id
        and len(aid) >= 9
        and aid.lower().startswith("char_")
    ]
    prefix_matches = [
        aid
        for aid in candidates
        if aid.lower().startswith(low) or low.startswith(aid.lower())
    ]
    if len(prefix_matches) == 1:
        return prefix_matches[0]
    if len(prefix_matches) > 1:
        return None
    if len(low) >= 10:
        fuzzy_matches = [
            aid for aid in candidates if _edit_distance_le_one(low, aid.lower())
        ]
        if len(fuzzy_matches) == 1:
            return fuzzy_matches[0]
    return None


def _resolve_by_name_or_alias(
    low: str,
    *,
    eligible_ids: list[str],
    eff_primary: str,
    character_name_map: Mapping[str, str] | None,
    character_aliases_map: Mapping[str, Sequence[str]] | None,
) -> str | None:
    norm_names: dict[str, str] = {}
    if character_name_map:
        for cid in eligible_ids:
            raw_name = character_name_map.get(cid)
            if raw_name and raw_name.strip():
                norm_names[cid] = re.sub(r"\s+", " ", raw_name.strip().lower())

    # 4a. Exact full display name match
    exact_matches = [cid for cid, cname in norm_names.items() if low == cname]
    if len(exact_matches) == 1:
        return exact_matches[0]
    if len(exact_matches) > 1:
        return None

    # 4b. Exact address_aliases match (optional leading "the ")
    if character_aliases_map:
        low_no_the = _strip_leading_the(low)
        alias_matches: list[str] = []
        for cid in eligible_ids:
            for alias in character_aliases_map.get(cid) or ():
                a_low = re.sub(r"\s+", " ", (alias or "").strip().lower())
                if not a_low:
                    continue
                a_no_the = _strip_leading_the(a_low)
                if low == a_low or (low_no_the and low_no_the == a_no_the):
                    alias_matches.append(cid)
                    break
        if len(alias_matches) == 1:
            return alias_matches[0]
        if len(alias_matches) > 1:
            return None

    # 4c. Unique first-name match
    first_matches = [
        cid
        for cid, cname in norm_names.items()
        if (parts := cname.split()) and len(parts[0]) >= 3 and low == parts[0]
    ]
    if len(first_matches) == 1:
        return first_matches[0]
    if len(first_matches) > 1:
        return None

    # 4d. Unique surname / last-token match
    last_matches = [
        cid
        for cid, cname in norm_names.items()
        if len(parts := cname.split()) >= 2
        and len(parts[-1]) >= 3
        and low == parts[-1]
    ]
    if len(last_matches) == 1:
        return last_matches[0]
    if len(last_matches) > 1:
        return None

    # 4e. Multi-token title+name match (e.g. "Dean Teesh", "Prof. Morrison")
    words = [
        w.strip(_TOKEN_STRIP_CHARS)
        for w in low.split()
        if w.strip(_TOKEN_STRIP_CHARS)
    ]
    if len(words) >= 2:
        token_set = set(words)
        title_matches: list[str] = []
        for cid in eligible_ids:
            if cid == eff_primary:
                continue
            cname = norm_names.get(cid, "")
            parts = cname.split() if cname else []
            matched = bool(
                parts
                and (
                    (len(parts[0]) >= 3 and parts[0] in token_set)
                    or (len(parts) >= 2 and len(parts[-1]) >= 4 and parts[-1] in token_set)
                )
            )
            if not matched and character_aliases_map:
                for alias in character_aliases_map.get(cid) or ():
                    a_low = re.sub(r"\s+", " ", (alias or "").strip().lower())
                    a_words = a_low.split()
                    if (
                        len(a_words) == 1
                        and len(a_words[0]) >= 4
                        and a_words[0] in token_set
                    ):
                        matched = True
                        break
            if matched:
                title_matches.append(cid)
        if len(title_matches) == 1:
            return title_matches[0]

    return None


def canonicalize_relational_target_token(
    raw_target: str,
    *,
    self_id: str,
    self_name: str,
    persona_name: str | None,
    allowed_target_ids: set[str],
    character_name_map: Mapping[str, str] | None = None,
    character_aliases_map: Mapping[str, Sequence[str]] | None = None,
    primary_target_id: str | None = None,
) -> str | None:
    """Resolve a raw LLM target string (ID, truncated ID, alias, or name) to a canonical target ID."""
    cleaned = re.sub(r"\s+", " ", (raw_target or "").strip().lstrip("@"))
    if not cleaned:
        return None
    low = cleaned.lower()

    if low in _NARRATOR_ALIASES:
        return None
    if low == self_id.lower() or (self_name and low == self_name.strip().lower()):
        return None

    eff_primary = (primary_target_id or "").strip() or "user"
    resolved_user = (
        eff_primary
        if eff_primary in allowed_target_ids
        else ("user" if "user" in allowed_target_ids else None)
    )
    if resolved_user == self_id:
        resolved_user = None

    # 1. User / Player aliases
    if low in _USER_ALIASES or low.startswith("player ") or low.startswith("user "):
        return resolved_user

    # 2. Exact or case-insensitive character_id match
    for aid in allowed_target_ids:
        if aid != "user" and aid != self_id and low == aid.lower():
            return aid

    # 3. Unambiguous char_-prefixed ID prefix or 1-edit recovery
    recovered_id = _resolve_char_id_prefix_or_typo(
        low, self_id=self_id, allowed_target_ids=allowed_target_ids
    )
    if recovered_id is not None:
        return recovered_id

    # 4. Display name & address_aliases matching
    eligible_ids = [
        cid for cid in allowed_target_ids if cid != "user" and cid != self_id
    ]
    matched_id = _resolve_by_name_or_alias(
        low,
        eligible_ids=eligible_ids,
        eff_primary=eff_primary,
        character_name_map=character_name_map,
        character_aliases_map=character_aliases_map,
    )
    if matched_id is not None:
        return matched_id

    # 5. Persona name fallback
    if persona_name and persona_name.strip():
        p_clean = re.sub(r"\s+", " ", persona_name.strip().lower())
        p_first = p_clean.split()[0] if p_clean.split() else ""
        if low == p_clean or (len(p_first) >= 3 and low == p_first):
            return resolved_user

    return None


_canonicalize_target_token = canonicalize_relational_target_token


def canonicalize_relational_events(
    raw_events: Sequence[RelationalEventSpec],
    *,
    self_id: str,
    self_name: str,
    persona_name: str | None,
    allowed_target_ids: set[str],
    character_name_map: Mapping[str, str] | None = None,
    character_aliases_map: Mapping[str, Sequence[str]] | None = None,
    primary_target_id: str | None = None,
) -> list[RelationalEventSpec]:
    """Canonicalize RelationalEventSpec targets, drop invalid/self targets, and deduplicate."""
    by_target: dict[str, RelationalEventSpec] = {}
    for ev in raw_events:
        canon = canonicalize_relational_target_token(
            ev.target,
            self_id=self_id,
            self_name=self_name,
            persona_name=persona_name,
            allowed_target_ids=allowed_target_ids,
            character_name_map=character_name_map,
            character_aliases_map=character_aliases_map,
            primary_target_id=primary_target_id,
        )
        if canon is None:
            continue
        by_target[canon] = ev.model_copy(update={"target": canon})
    return list(by_target.values())
