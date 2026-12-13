"""Spatial hierarchy validators, reachability checks, and unsupported-field cleaners."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.schemas.unsupported import sanitize_unsupported_fields_dict
from app.schemas.world.drafts import LocationContainerDraft, LocationNodeCommitDraft
from app.schemas.world.entities import (
    LocationContainer,
    LocationEdge,
    LocationNode,
    LoreNode,
)


def _enforce_world_level_lore_nodes(nodes: list[LoreNode]) -> list[LoreNode]:
    for node in nodes:
        if node.location_id is not None or node.container_id is not None:
            raise ValueError(
                "World-level lore_nodes must not set location_id or container_id; attach scoped lore to LocationNode or LocationContainer."
            )
        if node.category == "secret":
            raise ValueError("Category 'secret' is not allowed on world-level lore entries.")
    return nodes


def validate_container_hierarchy_integrity(
    *,
    world_id: str | None,
    containers: Sequence[LocationContainer | LocationContainerDraft],
    locations: Sequence[LocationNode | LocationNodeCommitDraft],
) -> None:
    """Validate container ID uniqueness, world scoping, dangling references, depth monotonicity, and absence of cycles."""
    c_by_id: dict[str, LocationContainer | LocationContainerDraft] = {}
    for c in containers:
        if c.id in c_by_id:
            raise ValueError(f"Duplicate container ID '{c.id}'.")
        c_world_id = getattr(c, "world_id", "")
        if world_id and c_world_id and c_world_id != world_id:
            raise ValueError(
                f"Container '{c.name}' world_id '{c_world_id}' does not match world '{world_id}'."
            )
        c_by_id[c.id] = c

    for loc in locations:
        if loc.container_id and loc.container_id not in c_by_id:
            raise ValueError(
                f"Location '{loc.name}' references non-existent container '{loc.container_id}'."
            )

    for c in containers:
        if c.parent_container_id:
            if c.parent_container_id not in c_by_id:
                raise ValueError(
                    f"Container '{c.name}' references non-existent parent '{c.parent_container_id}'."
                )
            parent = c_by_id[c.parent_container_id]
            if parent.depth <= c.depth:
                raise ValueError(
                    f"Container '{c.name}' (depth {c.depth}) parent '{parent.name}' must have strictly higher depth (found {parent.depth})."
                )

    for c in containers:
        curr = c
        visited: set[str] = set()
        while curr.parent_container_id:
            if curr.id in visited:
                raise ValueError(f"Cycle detected in container hierarchy involving '{curr.name}'.")
            visited.add(curr.id)
            curr = c_by_id[curr.parent_container_id]


def sanitize_location_anchors(
    containers: Sequence[LocationContainer | LocationContainerDraft],
    locations: Sequence[LocationNode | LocationNodeCommitDraft],
) -> None:
    """Clear invalid, self-referential, root-level, or intra-container `anchor_location_id` fields in place."""
    children_by_parent: dict[str | None, list[str]] = {}
    for c in containers:
        children_by_parent.setdefault(c.parent_container_id, []).append(c.id)

    descendant_cache: dict[str, set[str]] = {}

    def _subtree_ids(root_id: str) -> set[str]:
        if root_id in descendant_cache:
            return descendant_cache[root_id]
        result: set[str] = {root_id}
        stack = [root_id]
        while stack:
            curr = stack.pop()
            for child_id in children_by_parent.get(curr, ()):
                if child_id not in result:
                    result.add(child_id)
                    stack.append(child_id)
        descendant_cache[root_id] = result
        return result

    loc_by_id = {
        getattr(loc, "id", None) or getattr(loc, "key", None): loc
        for loc in locations
        if (getattr(loc, "id", None) or getattr(loc, "key", None))
    }

    for loc in locations:
        anchor_id = getattr(loc, "anchor_location_id", None)
        if isinstance(anchor_id, str):
            anchor_id = anchor_id.strip() or None
        else:
            anchor_id = None
        if not anchor_id or not loc.container_id:
            loc.anchor_location_id = None
            continue
        loc_key = getattr(loc, "id", None) or getattr(loc, "key", None)
        target = loc_by_id.get(anchor_id)
        if target is None or anchor_id == loc_key:
            loc.anchor_location_id = None
            continue
        own_subtree = _subtree_ids(loc.container_id)
        if target.container_id and target.container_id in own_subtree:
            loc.anchor_location_id = None
            continue
        loc.anchor_location_id = anchor_id


def validate_world_reachability(
    locations: list[LocationNode],
    edges: list[LocationEdge],
) -> None:
    """Validate bidirectional reachability from the Starting Hub to every location in the graph."""
    if not locations:
        return
    loc_by_id = {loc.id: loc for loc in locations}
    starters = [loc.id for loc in locations if loc.is_starting_location]
    if len(starters) != 1:
        raise ValueError(
            f"World must have exactly one Starting Location (found {len(starters)})."
        )
    start_id = starters[0]

    fwd_adj: dict[str, list[str]] = {loc_id: [] for loc_id in loc_by_id}
    rev_adj: dict[str, list[str]] = {loc_id: [] for loc_id in loc_by_id}
    for edge in edges:
        if edge.from_location_id in loc_by_id and edge.to_location_id in loc_by_id:
            fwd_adj[edge.from_location_id].append(edge.to_location_id)
            rev_adj[edge.to_location_id].append(edge.from_location_id)

    def _bfs(adj: dict[str, list[str]]) -> set[str]:
        visited: set[str] = {start_id}
        queue = [start_id]
        idx = 0
        while idx < len(queue):
            curr = queue[idx]
            idx += 1
            for nxt in adj.get(curr, ()):
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        return visited

    fwd_reachable = _bfs(fwd_adj)
    rev_reachable = _bfs(rev_adj)
    unreachable = [
        loc.name or loc.id
        for loc in locations
        if loc.id not in fwd_reachable or loc.id not in rev_reachable
    ]
    if unreachable:
        preview = ", ".join(unreachable[:5])
        suffix = f" (+{len(unreachable) - 5} more)" if len(unreachable) > 5 else ""
        raise ValueError(
            f"All locations must connect to and from Starting Hub '{loc_by_id[start_id].name}': unreachable {preview}{suffix}."
        )


CANONICAL_WORLD_GLOBAL_RULE_KEYS: frozenset[str] = frozenset(
    {
        "genre",
        "tone",
        "setting_overview",
        "tech_or_magic_rules",
        "starting_timestamp",
        "describe_on_first_visit",
        "auto_spawn_props_on_search_crit",
        "auto_extract_party_routines",
        "auto_extract_appointments",
        "remote_comms_enabled",
        "remote_comms_medium",
    }
)


LEGACY_DEPRECATED_WORLD_GLOBAL_RULE_KEYS: frozenset[str] = frozenset(
    {"narrative_style", "sensory_profile", "taboos_and_limits"}
)


WORLD_GLOBAL_RULE_GENRE_ALIASES: tuple[str, ...] = (
    "genre_and_tone",
    "genre_tone",
    "genre_setting",
)


WORLD_GLOBAL_RULE_TONE_ALIASES: tuple[str, ...] = (
    "mood",
    "atmosphere",
    "narrative_tone",
)


CANONICAL_WORLD_RECORD_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "name",
        "global_rules",
        "pending_deletion",
        "created_at",
        "containers",
        "locations",
        "edges",
        "lore_nodes",
        "media",
        "bundled_cast_count",
        "unsupported_fields",
        "seed_update",
    }
)


CANONICAL_CONTAINER_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "world_id",
        "created_at_turn_id",
        "parent_container_id",
        "depth",
        "name",
        "description",
        "environmental_tags",
        "ui_x",
        "ui_y",
        "icon",
        "image_media_id",
        "image_url",
        "image_label",
        "video_url",
        "video_mime_type",
        "lore_nodes",
        "created_at",
    }
)


CANONICAL_LOCATION_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "world_id",
        "created_at_turn_id",
        "superseded_at_turn_id",
        "container_id",
        "is_entry_exit",
        "name",
        "summary",
        "description",
        "environmental_tags",
        "is_starting_location",
        "is_character_starting_location",
        "is_hub",  # Legacy pre-multi-edge key stripped/ignored on import without spurious warnings
        "starting_message",
        "ui_x",
        "ui_y",
        "icon",
        "anchor_location_id",
        "image_media_id",
        "image_url",
        "image_label",
        "video_url",
        "video_mime_type",
        "is_visited",
        "lore_nodes",
        "props",
    }
)


CANONICAL_LOCATION_PROP_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "name",
        "note",
        "flags",
        "lore_id",
        "is_hidden",
        "auto_spawned",
    }
)


CANONICAL_EDGE_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "world_id",
        "from_location_id",
        "to_location_id",
        "direction_label",
        "compass_direction",
        "distance_meters",
        "travel_minutes",  # Legacy v0.35.x key auto-converted (* 70) on import without spurious warnings
        "speed_modifier",
        "travel_mode",
        "obstacles",
        "is_blocked",
        "is_secret",
        "distance_mode",
        "is_vertical",
        "is_locked_or_hidden",  # Legacy v0.36.x key auto-converted to is_blocked without spurious warnings
        "created_at_turn_id",
        "superseded_at_turn_id",
    }
)


CANONICAL_LORE_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "world_id",
        "location_id",
        "container_id",
        "campaign_id",
        "created_at_turn_id",
        "origin_lore_id",
        "is_major_event",
        "event_timestamp",
        "title",
        "category",
        "content",
        "entity_tags",
    }
)


def sanitize_world_unsupported_fields(
    raw: Any,
    *,
    strict: bool = False,
) -> dict[str, Any]:
    """Validate and bound arbitrary extension/legacy keys in world unsupported_fields."""
    return sanitize_unsupported_fields_dict(
        raw,
        blocked_keys=CANONICAL_WORLD_RECORD_KEYS,
        strict=strict,
    )


def extract_world_unsupported_fields(
    raw_world_dict: dict[str, Any],
    *,
    strict: bool = False,
) -> dict[str, Any]:
    """Extract top-level unknown world keys and legacy/unknown global_rules keys into unsupported_fields."""
    raw_unsupported: dict[str, Any] = {}
    nested_ext = raw_world_dict.get("unsupported_fields")
    if isinstance(nested_ext, dict):
        for k, v in nested_ext.items():
            if isinstance(k, str) and k not in CANONICAL_WORLD_RECORD_KEYS:
                raw_unsupported[k] = v

    for k, v in raw_world_dict.items():
        if not isinstance(k, str) or k in CANONICAL_WORLD_RECORD_KEYS:
            continue
        raw_unsupported[k] = v

    raw_rules = raw_world_dict.get("global_rules")
    if isinstance(raw_rules, dict):
        raw_genre = str(raw_rules.get("genre") or "").strip()
        raw_tone = str(raw_rules.get("tone") or "").strip()

        consumed_aliases: set[str] = set()
        effective_genre = raw_genre
        if not effective_genre:
            for alias in WORLD_GLOBAL_RULE_GENRE_ALIASES:
                val = raw_rules.get(alias)
                if isinstance(val, str) and val.strip():
                    effective_genre = val.strip()
                    consumed_aliases.add(alias)
                    break

        effective_tone = raw_tone
        if not effective_tone:
            for alias in WORLD_GLOBAL_RULE_TONE_ALIASES:
                val = raw_rules.get(alias)
                if isinstance(val, str) and val.strip():
                    effective_tone = val.strip()
                    consumed_aliases.add(alias)
                    break

        for rk, rv in raw_rules.items():
            if not isinstance(rk, str) or rk in CANONICAL_WORLD_GLOBAL_RULE_KEYS:
                continue
            if rk in consumed_aliases:
                continue
            if rk in WORLD_GLOBAL_RULE_GENRE_ALIASES and isinstance(rv, str) and rv.strip() == effective_genre:
                continue
            if rk in WORLD_GLOBAL_RULE_TONE_ALIASES and isinstance(rv, str) and rv.strip() == effective_tone:
                continue
            raw_unsupported[f"global_rules.{rk}"] = rv

    return sanitize_world_unsupported_fields(raw_unsupported, strict=strict)


def find_nested_world_unsupported_keys(raw_world_dict: dict[str, Any]) -> list[str]:
    """Identify unrecognized keys on nested world sub-entities for non-blocking import warnings."""
    found: list[str] = []

    def _scan(items: Any, prefix: str, allowed: frozenset[str]) -> None:
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            for k in item.keys():
                if isinstance(k, str) and k not in allowed:
                    label = f"{prefix}.{k}"
                    if label not in found:
                        found.append(label)

    _scan(raw_world_dict.get("containers"), "containers", CANONICAL_CONTAINER_KEYS)
    _scan(raw_world_dict.get("locations"), "locations", CANONICAL_LOCATION_KEYS)
    _scan(raw_world_dict.get("edges"), "edges", CANONICAL_EDGE_KEYS)
    _scan(raw_world_dict.get("lore_nodes"), "lore_nodes", CANONICAL_LORE_KEYS)

    for cont in raw_world_dict.get("containers") or []:
        if isinstance(cont, dict):
            _scan(cont.get("lore_nodes"), "containers.lore_nodes", CANONICAL_LORE_KEYS)
    for loc in raw_world_dict.get("locations") or []:
        if isinstance(loc, dict):
            _scan(loc.get("lore_nodes"), "locations.lore_nodes", CANONICAL_LORE_KEYS)
            _scan(loc.get("props"), "locations.props", CANONICAL_LOCATION_PROP_KEYS)
    return found
