"""Deterministic legacy actor-identity resolution helpers for unified actor IDs."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.schemas.party import PartyRecord

LEGACY_PLAYER_SENTINELS: frozenset[str] = frozenset({"player", "user"})


def is_legacy_player_sentinel(actor_id: str | None) -> bool:
    """Return True if actor_id is a legacy player sentinel ('player' or 'user')."""
    if not isinstance(actor_id, str):
        return False
    return actor_id.strip().lower() in LEGACY_PLAYER_SENTINELS


def resolve_legacy_actor_id(
    actor_id: str | None,
    persona_character_id: str | None,
) -> str | None:
    """Resolve legacy 'player'/'user' sentinels to materialized persona_character_id."""
    if actor_id is None:
        return None
    clean = str(actor_id).strip()
    if not clean:
        return None
    clean_persona = (persona_character_id or "").strip()
    if clean.lower() in LEGACY_PLAYER_SENTINELS:
        return clean_persona or clean
    return clean


def resolve_turn_pov_actor_id(
    pov_actor_id: str | None,
    *,
    persona_character_id: str | None,
    fallback_active_pov_actor_id: str | None = None,
) -> str | None:
    """Resolve a turn node's POV actor ID with legacy null/'player'/'user' fallback."""
    resolved = resolve_legacy_actor_id(pov_actor_id, persona_character_id)
    if resolved and not is_legacy_player_sentinel(resolved):
        return resolved
    fallback = resolve_legacy_actor_id(
        fallback_active_pov_actor_id, persona_character_id
    )
    if fallback and not is_legacy_player_sentinel(fallback):
        return fallback
    clean_persona = (persona_character_id or "").strip()
    return clean_persona or resolved or None


def resolve_legacy_actor_id_list(
    actor_ids: Sequence[str],
    persona_character_id: str | None,
) -> list[str]:
    """Translate any legacy 'player'/'user' entries in an ID sequence and deduplicate."""
    out: list[str] = []
    seen: set[str] = set()
    for raw_id in actor_ids:
        resolved = resolve_legacy_actor_id(raw_id, persona_character_id)
        if not resolved or resolved in seen:
            continue
        seen.add(resolved)
        out.append(resolved)
    return out


def resolve_legacy_actor_key_map(
    raw_map: Mapping[str, Any] | None,
    persona_character_id: str | None,
) -> dict[str, Any]:
    """Remap dict keys from legacy 'player'/'user' sentinels to persona_character_id."""
    if not raw_map:
        return {}
    out: dict[str, Any] = {}
    for raw_key, value in raw_map.items():
        clean_key = resolve_legacy_actor_id(str(raw_key), persona_character_id)
        if not clean_key:
            continue
        existing = out.get(clean_key)
        if isinstance(existing, list) and isinstance(value, list):
            merged = list(existing)
            seen = set(existing)
            for item in value:
                if item not in seen:
                    seen.add(item)
                    merged.append(item)
            out[clean_key] = merged
        elif clean_key not in out or not is_legacy_player_sentinel(str(raw_key)):
            out[clean_key] = value
    return out


def merge_actor_disclosure_maps(
    *maps: Mapping[str, Sequence[str]] | None,
    persona_character_id: str | None = None,
) -> dict[str, list[str]]:
    """Merge per-subject actor disclosure key maps cleanly, translating legacy keys."""
    out: dict[str, list[str]] = {}
    seen_by_subject: dict[str, set[str]] = {}
    for mapping in maps:
        if not mapping:
            continue
        for raw_subject, raw_keys in mapping.items():
            subject_id = resolve_legacy_actor_id(
                str(raw_subject), persona_character_id
            )
            if not subject_id:
                continue
            bucket = out.setdefault(subject_id, [])
            seen = seen_by_subject.setdefault(subject_id, set())
            for raw_key in raw_keys:
                clean_key = str(raw_key or "").strip()
                if not clean_key or clean_key in seen:
                    continue
                seen.add(clean_key)
                bucket.append(clean_key)
    return out


def controlled_actor_ids(*actor_ids: str | None) -> frozenset[str]:
    """Return the set of IDs that represent a user-controlled POV/persona actor (including legacy sentinels)."""
    out = set(LEGACY_PLAYER_SENTINELS)
    for raw in actor_ids:
        clean = str(raw or "").strip()
        if clean:
            out.add(clean)
    return frozenset(out)


def is_controlled_actor(
    actor_id: str | None,
    persona_character_id: str | None = None,
    active_pov_actor_id: str | None = None,
) -> bool:
    """Return True if actor_id matches the active POV actor (or persona fallback) or legacy sentinel."""
    clean = str(actor_id or "").strip()
    if not clean:
        return False
    if clean.lower() in LEGACY_PLAYER_SENTINELS:
        return True
    clean_pov = (active_pov_actor_id or "").strip()
    if clean_pov:
        return clean == clean_pov
    clean_persona = (persona_character_id or "").strip()
    return bool(clean_persona and clean == clean_persona)


def party_contains_controlled_actor(
    member_ids: Sequence[str],
    *,
    persona_character_id: str | None = None,
    active_pov_actor_id: str | None = None,
) -> bool:
    """Return True if any party member is the active POV, campaign persona, or legacy sentinel."""
    return any(
        is_controlled_actor(mid, persona_character_id, active_pov_actor_id)
        for mid in member_ids
    )


def resolve_legacy_party_record(
    party: PartyRecord,
    persona_character_id: str | None,
) -> PartyRecord:
    """Resolve legacy 'user'/'player' IDs inside a PartyRecord when persona_character_id exists."""
    clean_persona = (persona_character_id or "").strip()
    if not clean_persona:
        return party
    new_members = resolve_legacy_actor_id_list(party.member_ids, clean_persona)
    new_leader = resolve_legacy_actor_id(party.leader_id, clean_persona)
    updates: dict[str, Any] = {}
    if new_members != party.member_ids:
        updates["member_ids"] = new_members
    if new_leader != party.leader_id:
        updates["leader_id"] = new_leader
    if not updates:
        return party
    return party.model_copy(update=updates)
