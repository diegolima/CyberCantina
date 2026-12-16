"""Shared world-aware character lookup and disambiguation helpers for Workspace Neuromancer."""

from __future__ import annotations

from typing import Any

from app.db.repository import CantinaRepository
from app.schemas.character import CharacterRecord
from app.schemas.world import WorldRecord


class AmbiguousCharacterLookupError(ValueError):
    """Raised when a character name matches multiple accessible library/world-bundled records."""

    def __init__(self, query: str, candidates: list[dict[str, str | None]]) -> None:
        self.query = query
        self.candidates = candidates
        choices = ", ".join(
            f"{c['name']} [{c['id']}] ({'World Cast: ' + (c['world_name'] or c['world_id'] or 'World') if c['scope'] == 'world_bundled' else 'Library'})"
            for c in candidates[:6]
        )
        self.user_message = (
            f"Multiple characters matched '{query}': {choices}. "
            "Retry using the exact character ID or pass `world_id`."
        )
        super().__init__(self.user_message)


def list_owned_active_worlds_map(repo: CantinaRepository, user_id: str) -> dict[str, WorldRecord]:
    """Return active owned worlds keyed by world ID."""
    return {w.id: w for w in repo.list_worlds(owner_id=user_id)}


def resolve_world_filter(
    worlds_by_id: dict[str, WorldRecord],
    world_query: str | None,
) -> WorldRecord | None:
    """Resolve an optional world ID or name filter against active owned worlds."""
    q = (world_query or "").strip()
    if not q:
        return None
    if q in worlds_by_id:
        return worlds_by_id[q]
    q_cf = q.casefold()
    for world in worlds_by_id.values():
        if world.name.strip().casefold() == q_cf:
            return world
    for world in worlds_by_id.values():
        if q_cf in world.name.casefold():
            return world
    return None


def list_accessible_characters(
    repo: CantinaRepository,
    user_id: str,
    *,
    include_bundled: bool = True,
    world_id: str | None = None,
    worlds_by_id: dict[str, WorldRecord] | None = None,
) -> tuple[list[CharacterRecord], dict[str, WorldRecord]]:
    """Return owned non-deleted characters across library and active-world bundled cast."""
    active_worlds = worlds_by_id if worlds_by_id is not None else list_owned_active_worlds_map(repo, user_id)
    raw_world_filter = (world_id or "").strip() or None
    matched_world: WorldRecord | None = None
    if raw_world_filter is not None:
        matched_world = resolve_world_filter(active_worlds, raw_world_filter)
        if matched_world is None:
            return [], active_worlds

    scope_arg = None if (include_bundled or matched_world is not None) else "library"
    raw_chars = repo.list_characters(owner_id=user_id, character_scope=scope_arg)
    out: list[CharacterRecord] = []
    for char in raw_chars:
        if char.pending_deletion or char.origin_campaign_id is not None:
            continue
        if char.character_scope == "world_bundled":
            if not char.world_id or char.world_id not in active_worlds:
                continue
        if matched_world is not None and char.world_id != matched_world.id:
            continue
        out.append(char)
    return out, active_worlds


def _format_candidate(
    char: CharacterRecord, worlds_by_id: dict[str, WorldRecord]
) -> dict[str, str | None]:
    w = worlds_by_id.get(char.world_id) if char.world_id else None
    return {
        "id": char.id,
        "name": char.name,
        "scope": char.character_scope,
        "world_id": char.world_id,
        "world_name": w.name if w else None,
    }


def resolve_owned_character(
    repo: CantinaRepository,
    user_id: str,
    id_or_name: str,
    *,
    world_id: str | None = None,
    allow_substring: bool = False,
) -> tuple[CharacterRecord | None, dict[str, WorldRecord]]:
    """Resolve one accessible character by exact ID or disambiguated name."""
    q = id_or_name.strip()
    if not q:
        return None, list_owned_active_worlds_map(repo, user_id)

    chars, worlds_by_id = list_accessible_characters(
        repo,
        user_id,
        include_bundled=True,
        world_id=world_id,
    )

    def _load_full(char_id: str) -> CharacterRecord | None:
        try:
            full = repo.get_character(char_id, owner_id=user_id)
        except KeyError:
            return None
        if full.pending_deletion or full.origin_campaign_id is not None:
            return None
        if full.character_scope == "world_bundled" and (
            not full.world_id or full.world_id not in worlds_by_id
        ):
            return None
        return full

    exact_id = next((c for c in chars if c.id == q), None)
    if exact_id is not None:
        return _load_full(exact_id.id), worlds_by_id

    q_cf = q.casefold()
    exact_names = [c for c in chars if c.name.strip().casefold() == q_cf]
    if len(exact_names) == 1:
        return _load_full(exact_names[0].id), worlds_by_id
    if len(exact_names) > 1:
        raise AmbiguousCharacterLookupError(
            q, [_format_candidate(c, worlds_by_id) for c in exact_names]
        )

    if allow_substring:
        sub_matches = [c for c in chars if q_cf in c.name.casefold()]
        if len(sub_matches) == 1:
            return _load_full(sub_matches[0].id), worlds_by_id
        if len(sub_matches) > 1:
            raise AmbiguousCharacterLookupError(
                q, [_format_candidate(c, worlds_by_id) for c in sub_matches]
            )

    return None, worlds_by_id


def character_scope_metadata(
    char: CharacterRecord, worlds_by_id: dict[str, WorldRecord]
) -> dict[str, Any]:
    """Return compact scope/world metadata dict for tool listing results."""
    w = worlds_by_id.get(char.world_id) if char.world_id else None
    return {
        "scope": char.character_scope,
        "world_id": char.world_id,
        "world_name": w.name if w else None,
    }
