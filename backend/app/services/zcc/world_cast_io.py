"""World-bundled cast helpers for .zcc archive export, inspection, and import."""

from __future__ import annotations

from collections import Counter
from typing import Any

from app.db.repository import CantinaRepository
from app.schemas.character import CharacterScope


def normalize_imported_character_scope(raw_scope: Any) -> CharacterScope:
    """Normalize imported character_scope, defaulting unknown values to 'library'."""
    if isinstance(raw_scope, str):
        cleaned = raw_scope.strip()
        if cleaned == "world_bundled":
            return "world_bundled"
        if cleaned == "campaign_persona":
            return "campaign_persona"
    return "library"


def collect_world_bundled_cast_ids_for_worlds(
    repo: CantinaRepository,
    *,
    exported_world_ids: set[str],
    already_included_ids: set[str],
    owner_id: str,
) -> list[str]:
    """Return ordered active world_bundled character IDs for exported worlds not yet listed."""
    out: list[str] = []
    seen = set(already_included_ids)
    for w_id in sorted(exported_world_ids):
        try:
            cast = repo.list_world_cast(w_id, owner_id=owner_id)
        except Exception:
            continue
        for member in cast:
            if member.id not in seen:
                seen.add(member.id)
                out.append(member.id)
    return out


def count_bundled_cast_by_world(characters_raw: list[dict[str, Any]]) -> dict[str, int]:
    """Count world_bundled character entries per source world_id for ImportInspectResponse."""
    counts: Counter[str] = Counter()
    for c in characters_raw:
        if not isinstance(c, dict):
            continue
        if normalize_imported_character_scope(c.get("character_scope")) != "world_bundled":
            continue
        if str(c.get("origin_campaign_id") or "").strip():
            continue
        wid = str(c.get("world_id") or "").strip()
        if wid:
            counts[wid] += 1
    return dict(counts)
