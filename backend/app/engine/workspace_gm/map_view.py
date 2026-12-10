"""Bounded, hierarchy-aware World map serializer with container filtering and pagination."""

from __future__ import annotations

from collections import deque
from typing import Any

from app.schemas.world import LocationContainer, LocationNode, WorldRecord

LARGE_MAP_DIRECTORY_THRESHOLD = 12
MAX_MAP_ASSET_CHARS = 14000
_ROOT_FILTER_TOKENS: frozenset[str] = frozenset({"root", "__root__", "unassigned", "none"})


def _build_location_counts(world: WorldRecord) -> dict[str, int]:
    """Count direct locations per container ID."""
    counts: dict[str, int] = {}
    for loc in world.locations:
        if loc.container_id:
            counts[loc.container_id] = counts.get(loc.container_id, 0) + 1
    return counts


def _resolve_container_filter(
    world: WorldRecord, raw_query: str
) -> tuple[list[LocationContainer], set[str], bool]:
    """Resolve a container ID or name into matched containers, descendant IDs, and root-only flag."""
    q = raw_query.strip()
    q_cf = q.casefold()
    if q_cf in _ROOT_FILTER_TOKENS:
        return [], set(), True

    containers = list(world.containers or [])
    seeds = [c for c in containers if c.id == q]
    if not seeds:
        seeds = [c for c in containers if c.name.strip().casefold() == q_cf]
    if not seeds and q_cf:
        seeds = [c for c in containers if q_cf in c.name.strip().casefold()]
    if not seeds:
        return [], set(), False

    children_by_parent: dict[str, list[LocationContainer]] = {}
    for cont in containers:
        if cont.parent_container_id:
            children_by_parent.setdefault(cont.parent_container_id, []).append(cont)

    target_ids: set[str] = set()
    queue: deque[LocationContainer] = deque(seeds)
    while queue:
        cur = queue.popleft()
        if cur.id in target_ids:
            continue
        target_ids.add(cur.id)
        for child in children_by_parent.get(cur.id, ()):
            if child.id not in target_ids:
                queue.append(child)

    ordered = [c for c in containers if c.id in target_ids]
    return ordered, target_ids, False


def _resolve_location_filter(world: WorldRecord, raw_query: str) -> list[LocationNode]:
    """Resolve a location ID or name into matching location nodes."""
    q = raw_query.strip()
    q_cf = q.casefold()
    exact_id = [loc for loc in world.locations if loc.id == q]
    if exact_id:
        return exact_id
    exact_name = [loc for loc in world.locations if loc.name.strip().casefold() == q_cf]
    if exact_name:
        return exact_name
    if not q_cf:
        return []
    return [loc for loc in world.locations if q_cf in loc.name.strip().casefold()]


def _serialize_lore_refs(lore_nodes: list[Any], limit: int = 10) -> list[dict[str, Any]]:
    return [
        {
            "id": ln.id,
            "title": ln.title,
            "category": ln.category,
            "entity_tags": list(ln.entity_tags),
        }
        for ln in lore_nodes[:limit]
    ]


def _serialize_compact_container(
    cont: LocationContainer, counts: dict[str, int], *, desc_limit: int = 0
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": cont.id,
        "name": cont.name,
        "depth": cont.depth,
        "parent_container_id": cont.parent_container_id,
        "location_count": counts.get(cont.id, 0),
    }
    if desc_limit > 0:
        out["description"] = cont.description[:desc_limit]
        out["environmental_tags"] = list(cont.environmental_tags)
    return out


def _serialize_full_container(
    cont: LocationContainer, counts: dict[str, int], *, desc_limit: int = 1200
) -> dict[str, Any]:
    return {
        "id": cont.id,
        "name": cont.name,
        "depth": cont.depth,
        "parent_container_id": cont.parent_container_id,
        "location_count": counts.get(cont.id, 0),
        "description": cont.description[:desc_limit],
        "environmental_tags": list(cont.environmental_tags),
        "lore_nodes": _serialize_lore_refs(cont.lore_nodes) if int(cont.depth) == 1 else [],
    }


def _serialize_full_location(
    loc: LocationNode,
    *,
    summary_limit: int = 400,
    desc_limit: int = 1200,
    start_limit: int = 500,
) -> dict[str, Any]:
    return {
        "id": loc.id,
        "name": loc.name,
        "container_id": loc.container_id,
        "summary": loc.summary[:summary_limit],
        "is_starting_location": loc.is_starting_location,
        "is_character_starting_location": bool(loc.is_character_starting_location),
        "description": loc.description[:desc_limit],
        "environmental_tags": list(loc.environmental_tags),
        "starting_message": loc.starting_message[:start_limit],
        "lore_nodes": _serialize_lore_refs(loc.lore_nodes),
    }


def _serialize_directory_location(loc: LocationNode) -> dict[str, Any]:
    return {
        "id": loc.id,
        "name": loc.name,
        "container_id": loc.container_id,
        "is_starting_location": loc.is_starting_location,
        "is_character_starting_location": bool(loc.is_character_starting_location),
        "summary": loc.summary[:90],
        "description_preview": loc.description[:90],
    }


def serialize_world_map(
    world: WorldRecord,
    *,
    container_id: str | None = None,
    location_id: str | None = None,
    offset: int = 0,
    limit: int | None = None,
) -> dict[str, Any]:
    """Serialize a World's spatial map as a complete directory or filtered/paginated detail slice."""
    counts = _build_location_counts(world)
    base: dict[str, Any] = {
        "id": world.id,
        "name": world.name,
        "total_containers": len(world.containers),
        "total_locations": len(world.locations),
        "edge_count": len(world.edges),
    }
    safe_offset = max(0, int(offset))

    if location_id and location_id.strip():
        matched_locs = _resolve_location_filter(world, location_id)
        if not matched_locs:
            return {
                **base,
                "filter_error": f"No location matched '{location_id.strip()}'.",
                "locations": [
                    {"id": loc.id, "name": loc.name, "container_id": loc.container_id}
                    for loc in world.locations[:120]
                ],
            }
        parent_ids = {loc.container_id for loc in matched_locs if loc.container_id}
        parent_conts = [c for c in world.containers if c.id in parent_ids]
        return {
            **base,
            "view": "location_detail",
            "containers": [_serialize_full_container(c, counts) for c in parent_conts],
            "locations": [_serialize_full_location(loc) for loc in matched_locs[:10]],
        }

    if container_id and container_id.strip():
        matched_conts, target_ids, root_only = _resolve_container_filter(world, container_id)
        if not root_only and not matched_conts:
            return {
                **base,
                "filter_error": f"No container matched '{container_id.strip()}'.",
                "containers": [_serialize_compact_container(c, counts) for c in world.containers[:60]],
            }
        matched_locs = (
            [loc for loc in world.locations if not loc.container_id]
            if root_only
            else [loc for loc in world.locations if loc.container_id in target_ids]
        )
        eff_limit = min(max(limit if limit is not None else 20, 1), 20)
        page_locs = matched_locs[safe_offset : safe_offset + eff_limit]
        next_off = safe_offset + len(page_locs)
        return {
            **base,
            "view": "container_detail",
            "containers": [_serialize_full_container(c, counts) for c in matched_conts[:20]],
            "locations": [_serialize_full_location(loc) for loc in page_locs],
            "matched_locations": len(matched_locs),
            "offset": safe_offset,
            "returned_locations": len(page_locs),
            "has_more": next_off < len(matched_locs),
            "next_offset": next_off if next_off < len(matched_locs) else None,
        }

    if safe_offset > 0 or limit is not None:
        eff_limit = min(max(limit if limit is not None else 10, 1), 20)
        page_locs = world.locations[safe_offset : safe_offset + eff_limit]
        next_off = safe_offset + len(page_locs)
        return {
            **base,
            "view": "locations_page",
            "containers": [_serialize_compact_container(c, counts) for c in world.containers[:60]],
            "locations": [
                _serialize_full_location(loc, summary_limit=300, desc_limit=900, start_limit=400)
                for loc in page_locs
            ],
            "offset": safe_offset,
            "limit": eff_limit,
            "returned_locations": len(page_locs),
            "has_more": next_off < len(world.locations),
            "next_offset": next_off if next_off < len(world.locations) else None,
        }

    if len(world.locations) <= LARGE_MAP_DIRECTORY_THRESHOLD:
        return {
            **base,
            "view": "full",
            "containers": [
                _serialize_full_container(c, counts, desc_limit=400) for c in world.containers
            ],
            "locations": [
                _serialize_full_location(loc, summary_limit=250, desc_limit=450, start_limit=300)
                for loc in world.locations
            ],
        }

    return {
        **base,
        "view": "directory",
        "note": (
            "Large map directory: showing all containers and locations with hierarchy IDs and short previews. "
            "Call get_asset(kind='world', section='map', container_id='<id>') or use offset/limit to read full descriptions."
        ),
        "containers": [
            _serialize_compact_container(c, counts, desc_limit=160) for c in world.containers[:60]
        ],
        "locations": [_serialize_directory_location(loc) for loc in world.locations[:120]],
    }
