"""World read queries, scoped lore/prop hydration, and payload diff helpers."""

from __future__ import annotations

import json
import sqlite3
import sys
from typing import Any

from app.db.repos.base import utc_now_iso
from app.db.seed_catalog import compute_seed_update_info
from app.schemas.world import (
    MAX_EDGE_DISTANCE_METERS,
    LocationContainer,
    LocationEdge,
    LocationNode,
    LocationProp,
    LoreNode,
    WorldGlobalRules,
    WorldRecord,
    WorldUpdatePayload,
    extract_world_unsupported_fields,
    normalize_compass_direction,
    normalize_edge_distance_mode,
    normalize_edge_is_vertical,
    normalize_edge_obstacles,
    normalize_edge_speed_modifier,
    normalize_edge_travel_mode,
)


def _canonical_lore_tuples(lore_nodes: list[LoreNode]) -> list[tuple[Any, ...]]:
    return [
        (
            ln.id,
            ln.title,
            ln.category,
            ln.content,
            list(ln.entity_tags or []),
            ln.event_timestamp,
            bool(ln.is_major_event),
        )
        for ln in lore_nodes
    ]


_DEFAULT_UTC_NOW_ISO = utc_now_iso


def _worlds_now_iso() -> str:
    """Resolve utc_now_iso dynamically through app.db.repos.worlds for test monkeypatching."""
    worlds_mod = sys.modules.get("app.db.repos.worlds")
    fn = getattr(worlds_mod, "utc_now_iso", _DEFAULT_UTC_NOW_ISO) if worlds_mod is not None else _DEFAULT_UTC_NOW_ISO
    if fn is not _DEFAULT_UTC_NOW_ISO:
        return fn()
    return _DEFAULT_UTC_NOW_ISO()


def _world_payload_differs(
    orig: WorldRecord,
    payload: WorldUpdatePayload,
    base_locations: list[LocationNode],
    base_edges: list[LocationEdge],
    effective_unsupported: dict[str, Any],
) -> bool:
    """Return True if persisted world fields differ between orig and payload."""
    if orig.name != payload.name:
        return True
    if orig.global_rules.model_dump() != payload.global_rules.model_dump():
        return True
    if (orig.unsupported_fields or {}) != (effective_unsupported or {}):
        return True
    if _canonical_lore_tuples(orig.lore_nodes) != _canonical_lore_tuples(payload.lore_nodes):
        return True

    orig_conts = sorted(
        (
            (
                c.id,
                c.parent_container_id,
                int(c.depth),
                c.name,
                c.description or "",
                list(c.environmental_tags or []),
                c.ui_x,
                c.ui_y,
                dict(c.ghost_coords or {}),
                c.icon,
                c.image_media_id,
                _canonical_lore_tuples(c.lore_nodes),
            )
            for c in orig.containers
        ),
        key=lambda x: str(x[0]),
    )
    new_conts = sorted(
        (
            (
                c.id,
                c.parent_container_id,
                int(c.depth),
                c.name,
                c.description or "",
                list(c.environmental_tags or []),
                c.ui_x,
                c.ui_y,
                dict(c.ghost_coords or {}),
                c.icon,
                c.image_media_id,
                _canonical_lore_tuples(c.lore_nodes),
            )
            for c in payload.containers
        ),
        key=lambda x: str(x[0]),
    )
    if orig_conts != new_conts:
        return True

    def _loc_tuples(locs: list[LocationNode]) -> list[tuple[Any, ...]]:
        return sorted(
            (
                (
                    loc.id,
                    loc.container_id,
                    bool(loc.is_entry_exit),
                    loc.name,
                    loc.summary or "",
                    loc.description or "",
                    list(loc.environmental_tags or []),
                    bool(loc.is_starting_location),
                    bool(getattr(loc, "is_character_starting_location", False)) and not bool(loc.is_starting_location),
                    loc.starting_message or "",
                    loc.ui_x,
                    loc.ui_y,
                    loc.icon,
                    loc.image_media_id,
                    loc.anchor_location_id,
                    _canonical_lore_tuples(loc.lore_nodes),
                    [
                        (p.id, p.name, p.note or "", list(p.flags or []), p.lore_id, bool(p.is_hidden))
                        for p in (loc.props or [])
                    ],
                )
                for loc in locs
            ),
            key=lambda x: str(x[0]),
        )

    if _loc_tuples(orig.locations) != _loc_tuples(base_locations):
        return True

    def _edge_tuples(edges: list[LocationEdge]) -> list[tuple[Any, ...]]:
        return sorted(
            (
                e.from_location_id,
                e.to_location_id,
                e.direction_label,
                normalize_compass_direction(e.compass_direction),
                max(1, min(MAX_EDGE_DISTANCE_METERS, int(e.distance_meters))),
                normalize_edge_speed_modifier(e.speed_modifier),
                normalize_edge_travel_mode(e.travel_mode),
                normalize_edge_obstacles(e.obstacles),
                bool(e.is_blocked),
                bool(e.is_secret),
                normalize_edge_distance_mode(getattr(e, "distance_mode", "flexible")),
                normalize_edge_is_vertical(getattr(e, "is_vertical", False)),
            )
            for e in edges
        )

    if _edge_tuples(orig.edges) != _edge_tuples(base_edges):
        return True
    return False


class WorldsReadMixin:
    """World retrieval, scoped lore/prop resolution, and listing queries."""

    @staticmethod
    def _load_tombstoned_lore_ids(
        conn: sqlite3.Connection,
        campaign_id: str | None,
        valid_turn_ids: set[str] | None = None,
    ) -> set[str]:
        if not campaign_id:
            return set()
        if valid_turn_ids is not None and not valid_turn_ids:
            return set()
        try:
            if valid_turn_ids is not None:
                placeholders = ",".join("?" for _ in valid_turn_ids)
                rows = conn.execute(
                    f"""
                    SELECT lore_id FROM campaign_lore_tombstones
                    WHERE campaign_id = ? AND turn_id IN ({placeholders})
                    """,
                    [campaign_id, *valid_turn_ids],
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT lore_id FROM campaign_lore_tombstones WHERE campaign_id = ?",
                    (campaign_id,),
                ).fetchall()
            return {r["lore_id"] for r in rows}
        except sqlite3.OperationalError:
            return set()

    def _resolve_world_lore_list(
        self,
        conn: sqlite3.Connection,
        world_id: str,
        *,
        campaign_id: str | None = None,
        valid_turn_ids: set[str] | None = None,
    ) -> list[LoreNode]:
        """Hydrate world-level LoreNodes with branch-safe campaign CoW additions and tombstones."""
        if campaign_id:
            tombstoned_ids = self._load_tombstoned_lore_ids(conn, campaign_id, valid_turn_ids)
            lore_rows = conn.execute(
                """
                SELECT * FROM lore_nodes
                WHERE world_id = ? AND location_id IS NULL AND container_id IS NULL
                  AND (campaign_id IS NULL OR campaign_id = ?)
                ORDER BY rowid ASC
                """,
                (world_id, campaign_id),
            ).fetchall()
        else:
            tombstoned_ids = set()
            lore_rows = conn.execute(
                """
                SELECT * FROM lore_nodes
                WHERE world_id = ? AND location_id IS NULL AND container_id IS NULL AND campaign_id IS NULL
                ORDER BY rowid ASC
                """,
                (world_id,),
            ).fetchall()

        result: list[LoreNode] = []
        for r in lore_rows:
            if r["id"] in tombstoned_ids:
                continue
            r_keys = r.keys()
            r_camp = r["campaign_id"]
            r_turn = r["created_at_turn_id"] if "created_at_turn_id" in r_keys else None
            if r_camp is not None:
                if r_camp != campaign_id:
                    continue
                if valid_turn_ids is not None and r_turn is not None and r_turn not in valid_turn_ids:
                    continue
            result.append(self._row_to_lore_node(r))
        return result

    def _resolve_scoped_lore_map(
        self,
        conn: sqlite3.Connection,
        scope_col: str,
        scope_ids: list[str] | set[str],
        override_table: str,
        campaign_id: str | None = None,
        valid_turn_ids: set[str] | None = None,
    ) -> dict[str, list[LoreNode]]:
        """Hydrate per-entity LoreNodes (location_id or container_id) with branch-safe campaign CoW precedence."""
        clean_ids = [sid for sid in scope_ids if sid]
        if not clean_ids:
            return {}

        placeholders = ",".join("?" for _ in clean_ids)
        overridden_ids: set[str] = set()
        tombstoned_ids: set[str] = set()
        if campaign_id:
            ov_rows = conn.execute(
                f"""
                SELECT {scope_col} FROM {override_table}
                WHERE campaign_id = ? AND {scope_col} IN ({placeholders})
                """,
                [campaign_id, *clean_ids],
            ).fetchall()
            overridden_ids = {r[scope_col] for r in ov_rows}
            tombstoned_ids = self._load_tombstoned_lore_ids(conn, campaign_id, valid_turn_ids)
            lore_rows = conn.execute(
                f"""
                SELECT * FROM lore_nodes
                WHERE {scope_col} IN ({placeholders})
                  AND (campaign_id IS NULL OR campaign_id = ?)
                ORDER BY rowid ASC
                """,
                [*clean_ids, campaign_id],
            ).fetchall()
        else:
            lore_rows = conn.execute(
                f"""
                SELECT * FROM lore_nodes
                WHERE {scope_col} IN ({placeholders})
                  AND campaign_id IS NULL
                ORDER BY rowid ASC
                """,
                clean_ids,
            ).fetchall()

        result: dict[str, list[LoreNode]] = {sid: [] for sid in clean_ids}
        for r in lore_rows:
            sid = r[scope_col]
            if not sid or sid not in result:
                continue
            if r["id"] in tombstoned_ids:
                continue
            r_keys = r.keys()
            r_camp = r["campaign_id"]
            r_turn = r["created_at_turn_id"] if "created_at_turn_id" in r_keys else None
            if r_camp is not None:
                if r_camp != campaign_id:
                    continue
                if valid_turn_ids is not None and r_turn is not None and r_turn not in valid_turn_ids:
                    continue
            if sid in overridden_ids:
                if r_camp == campaign_id:
                    result[sid].append(self._row_to_lore_node(r))
            else:
                if r_camp is None or r_camp == campaign_id:
                    result[sid].append(self._row_to_lore_node(r))
        return result

    def _resolve_location_lore_map(
        self,
        conn: sqlite3.Connection,
        location_ids: list[str] | set[str],
        campaign_id: str | None = None,
        valid_turn_ids: set[str] | None = None,
    ) -> dict[str, list[LoreNode]]:
        """Hydrate per-location LoreNodes with branch-safe campaign CoW precedence."""
        return self._resolve_scoped_lore_map(
            conn,
            "location_id",
            location_ids,
            "campaign_location_lore_overrides",
            campaign_id=campaign_id,
            valid_turn_ids=valid_turn_ids,
        )

    def _resolve_container_lore_map(
        self,
        conn: sqlite3.Connection,
        container_ids: list[str] | set[str],
        campaign_id: str | None = None,
        valid_turn_ids: set[str] | None = None,
    ) -> dict[str, list[LoreNode]]:
        """Hydrate per-container LoreNodes with branch-safe campaign CoW precedence."""
        return self._resolve_scoped_lore_map(
            conn,
            "container_id",
            container_ids,
            "campaign_container_lore_overrides",
            campaign_id=campaign_id,
            valid_turn_ids=valid_turn_ids,
        )

    @staticmethod
    def _row_to_location_prop(r: sqlite3.Row) -> LocationProp:
        try:
            flags = json.loads(r["flags_json"] or "[]")
        except Exception:
            flags = []
        raw_links = []
        if "unlocks_links_json" in r.keys() and r["unlocks_links_json"]:
            try:
                parsed = json.loads(r["unlocks_links_json"] or "[]")
                if isinstance(parsed, list):
                    raw_links = parsed
            except Exception:
                raw_links = []
        return LocationProp(
            id=r["id"],
            name=r["name"],
            note=r["note"] or "",
            directives=(r["directives"] or "") if "directives" in r.keys() else "",
            flags=flags if isinstance(flags, list) else [],
            lore_id=r["lore_id"] or None,
            unlocks_links=raw_links,
            is_hidden=bool(r["is_hidden"]),
            auto_spawned=False,
        )

    def _resolve_location_props_map(
        self,
        conn: sqlite3.Connection,
        location_ids: list[str] | set[str],
        campaign_id: str | None = None,
    ) -> dict[str, list[LocationProp]]:
        """Hydrate authored portable LocationProps per location_id."""
        clean_ids = [sid for sid in location_ids if sid]
        if not clean_ids:
            return {}
        placeholders = ",".join("?" for _ in clean_ids)
        try:
            if campaign_id:
                rows = conn.execute(
                    f"""
                    SELECT * FROM location_props
                    WHERE location_id IN ({placeholders})
                      AND (campaign_id IS NULL OR campaign_id = ?)
                    ORDER BY sort_order ASC, rowid ASC
                    """,
                    [*clean_ids, campaign_id],
                ).fetchall()
            else:
                rows = conn.execute(
                    f"""
                    SELECT * FROM location_props
                    WHERE location_id IN ({placeholders})
                      AND campaign_id IS NULL
                    ORDER BY sort_order ASC, rowid ASC
                    """,
                    clean_ids,
                ).fetchall()
        except sqlite3.OperationalError:
            return {sid: [] for sid in clean_ids}

        result: dict[str, list[LocationProp]] = {sid: [] for sid in clean_ids}
        for r in rows:
            lid = r["location_id"]
            if lid in result:
                result[lid].append(self._row_to_location_prop(r))
        return result

    def list_worlds(
        self,
        include_pending_deletion: bool = False,
        owner_id: str | None = None,
    ) -> list[WorldRecord]:
        conn = self._connect()
        try:
            if owner_id is not None:
                if include_pending_deletion:
                    rows = conn.execute(
                        "SELECT id FROM worlds WHERE owner_id = ? ORDER BY created_at DESC, rowid DESC",
                        (owner_id,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT id FROM worlds WHERE owner_id = ? AND pending_deletion = 0 ORDER BY created_at DESC, rowid DESC",
                        (owner_id,),
                    ).fetchall()
            else:
                if include_pending_deletion:
                    rows = conn.execute(
                        "SELECT id FROM worlds ORDER BY created_at DESC, rowid DESC"
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT id FROM worlds WHERE pending_deletion = 0 ORDER BY created_at DESC, rowid DESC"
                    ).fetchall()
        finally:
            conn.close()
        return [self.get_world(r["id"], base_only=True) for r in rows]

    def _filter_visible_containers_and_locations_conn(
        self,
        conn: sqlite3.Connection,
        *,
        campaign_id: str | None,
        valid_turn_ids: set[str] | None,
        base_only: bool,
        container_rows: list[sqlite3.Row],
        loc_rows: list[sqlite3.Row],
    ) -> tuple[list[LocationContainer], list[LocationNode]]:
        """Filter container/location rows by branch visibility and apply campaign overrides."""
        containers: list[LocationContainer] = []
        for r in container_rows:
            c_turn = r["created_at_turn_id"] if "created_at_turn_id" in r.keys() else None
            if base_only and c_turn is not None:
                continue
            if valid_turn_ids is not None and c_turn is not None and c_turn not in valid_turn_ids:
                continue
            containers.append(self._row_to_container(r))

        locations: list[LocationNode] = []
        for r in loc_rows:
            c_turn = r["created_at_turn_id"]
            sup_turn = r["superseded_at_turn_id"] if "superseded_at_turn_id" in r.keys() else None
            if base_only and c_turn is not None:
                continue
            if valid_turn_ids is not None:
                if c_turn is not None and c_turn not in valid_turn_ids:
                    continue
                if sup_turn is not None and sup_turn in valid_turn_ids:
                    continue
            elif not base_only and sup_turn is not None:
                continue
            locations.append(self._row_to_location(r))

        if not base_only and campaign_id:
            containers, locations = self._apply_campaign_spatial_overrides(
                conn,
                campaign_id=campaign_id,
                valid_turn_ids=valid_turn_ids,
                containers=containers,
                locations=locations,
            )
        return containers, locations

    def _hydrate_world_lore_props_and_media_conn(
        self,
        conn: sqlite3.Connection,
        world_id: str,
        containers: list[LocationContainer],
        locations: list[LocationNode],
        *,
        campaign_id: str | None,
        valid_turn_ids: set[str] | None,
        base_only: bool,
    ) -> list[Any]:
        """Attach container/location lore, location props, and media items to hydrated nodes."""
        eff_camp = None if base_only else campaign_id
        eff_turns = None if base_only else valid_turn_ids
        cont_lore_map = self._resolve_container_lore_map(
            conn,
            [c.id for c in containers if c.depth == 1],
            campaign_id=eff_camp,
            valid_turn_ids=eff_turns,
        )
        for c in containers:
            if c.depth == 1:
                c.lore_nodes = cont_lore_map.get(c.id, [])

        loc_lore_map = self._resolve_location_lore_map(
            conn,
            [loc.id for loc in locations],
            campaign_id=eff_camp,
            valid_turn_ids=eff_turns,
        )
        loc_props_map = self._resolve_location_props_map(
            conn,
            [loc.id for loc in locations],
            campaign_id=eff_camp,
        )
        for loc in locations:
            loc.lore_nodes = loc_lore_map.get(loc.id, [])
            loc.props = loc_props_map.get(loc.id, [])

        media_items = self._resolve_world_media_items(conn, world_id)
        media_by_id = {m.id: m for m in media_items}
        self._hydrate_entities_media(containers, media_by_id)
        self._hydrate_entities_media(locations, media_by_id)
        return media_items

    @staticmethod
    def _build_world_seed_update_conn(
        conn: sqlite3.Connection,
        world_id: str,
        w_row: sqlite3.Row,
        *,
        campaign_id: str | None,
        valid_turn_ids: set[str] | None,
        is_pending_del: bool,
    ) -> Any:
        """Compute seed update availability metadata for base-world views."""
        w_keys = w_row.keys()
        seed_key_val = w_row["seed_key"] if "seed_key" in w_keys else None
        if not (campaign_id is None and valid_turn_ids is None and not is_pending_del and seed_key_val):
            return None
        camp_cnt_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM campaigns WHERE world_id = ?",
            (world_id,),
        ).fetchone()
        char_cnt_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM characters WHERE world_id = ? AND origin_campaign_id IS NULL AND pending_deletion = 0",
            (world_id,),
        ).fetchone()
        custom_media_row = conn.execute(
            """
            SELECT 1 FROM world_media_links wml
            JOIN media_assets ma ON ma.id = wml.media_id
            WHERE wml.world_id = ?
              AND (ma.is_public = 0 OR COALESCE(ma.seed_key, '') != ?)
            LIMIT 1
            """,
            (world_id, str(seed_key_val)),
        ).fetchone()
        return compute_seed_update_info(
            seed_key=str(seed_key_val),
            entity_type="world",
            current_version=w_row["seed_version"] if "seed_version" in w_keys else None,
            seed_modified=w_row["seed_modified"] if "seed_modified" in w_keys else 0,
            dismissed_version=w_row["dismissed_seed_version"] if "dismissed_seed_version" in w_keys else None,
            has_custom_media=custom_media_row is not None,
            active_campaigns_count=int(camp_cnt_row["cnt"]) if camp_cnt_row else 0,
            linked_characters_count=int(char_cnt_row["cnt"]) if char_cnt_row else 0,
        )

    def _build_visible_world_edges(
        self,
        edge_rows: list[sqlite3.Row],
        visible_loc_ids: set[str],
        *,
        valid_turn_ids: set[str] | None,
        base_only: bool,
    ) -> list[LocationEdge]:
        """Filter persisted edge rows to visible locations and branch state."""
        edges: list[LocationEdge] = []
        for r in edge_rows:
            c_turn = r["created_at_turn_id"]
            sup_turn = r["superseded_at_turn_id"] if "superseded_at_turn_id" in r.keys() else None
            if base_only and c_turn is not None:
                continue
            if valid_turn_ids is not None:
                if c_turn is not None and c_turn not in valid_turn_ids:
                    continue
                if sup_turn is not None and sup_turn in valid_turn_ids:
                    continue
            elif not base_only and sup_turn is not None:
                continue
            if r["from_location_id"] not in visible_loc_ids or r["to_location_id"] not in visible_loc_ids:
                continue
            edges.append(self._row_to_edge(r))
        return edges

    def get_world(
        self,
        world_id: str,
        valid_turn_ids: set[str] | None = None,
        base_only: bool = False,
        owner_id: str | None = None,
        campaign_id: str | None = None,
    ) -> WorldRecord:
        conn = self._connect()
        try:
            if owner_id is not None:
                w_row = conn.execute(
                    "SELECT * FROM worlds WHERE id = ? AND owner_id = ?",
                    (world_id, owner_id),
                ).fetchone()
            else:
                w_row = conn.execute("SELECT * FROM worlds WHERE id = ?", (world_id,)).fetchone()
            if not w_row:
                raise KeyError(f"World '{world_id}' not found")

            container_rows = conn.execute(
                """
                SELECT * FROM location_containers
                WHERE world_id = ?
                ORDER BY depth DESC, rowid ASC
                """,
                (world_id,),
            ).fetchall()
            loc_rows = conn.execute(
                "SELECT * FROM location_nodes WHERE world_id = ?", (world_id,)
            ).fetchall()
            edge_rows = conn.execute(
                "SELECT * FROM location_edges WHERE world_id = ?", (world_id,)
            ).fetchall()
            lore_nodes = self._resolve_world_lore_list(
                conn,
                world_id,
                campaign_id=None if base_only else campaign_id,
                valid_turn_ids=None if base_only else valid_turn_ids,
            )
            containers, locations = self._filter_visible_containers_and_locations_conn(
                conn,
                campaign_id=campaign_id,
                valid_turn_ids=valid_turn_ids,
                base_only=base_only,
                container_rows=container_rows,
                loc_rows=loc_rows,
            )
            media_items = self._hydrate_world_lore_props_and_media_conn(
                conn,
                world_id,
                containers,
                locations,
                campaign_id=campaign_id,
                valid_turn_ids=valid_turn_ids,
                base_only=base_only,
            )
            w_keys = w_row.keys()
            is_pending_del = bool(w_row["pending_deletion"]) if "pending_deletion" in w_keys else False
            bundled_cast_row = conn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM characters
                WHERE world_id = ? AND character_scope = 'world_bundled' AND origin_campaign_id IS NULL AND pending_deletion = 0
                """,
                (world_id,),
            ).fetchone()
            bundled_cast_count = int(bundled_cast_row["cnt"]) if bundled_cast_row else 0
            seed_update = self._build_world_seed_update_conn(
                conn,
                world_id,
                w_row,
                campaign_id=campaign_id,
                valid_turn_ids=valid_turn_ids,
                is_pending_del=is_pending_del,
            )
        finally:
            conn.close()

        edges = self._build_visible_world_edges(
            edge_rows,
            {loc.id for loc in locations},
            valid_turn_ids=valid_turn_ids,
            base_only=base_only,
        )
        raw_rules_dict = json.loads(w_row["global_rules_json"] or "{}")
        stored_unsupported = json.loads(
            w_row["unsupported_fields_json"]
            if "unsupported_fields_json" in w_keys and w_row["unsupported_fields_json"]
            else "{}"
        )
        unsupported_fields = extract_world_unsupported_fields(
            {
                "global_rules": raw_rules_dict if isinstance(raw_rules_dict, dict) else {},
                "unsupported_fields": stored_unsupported if isinstance(stored_unsupported, dict) else {},
            }
        )
        return WorldRecord(
            id=w_row["id"],
            name=w_row["name"],
            global_rules=WorldGlobalRules.model_validate(raw_rules_dict),
            pending_deletion=is_pending_del,
            created_at=w_row["created_at"],
            bundled_cast_count=bundled_cast_count,
            containers=containers,
            locations=locations,
            edges=edges,
            lore_nodes=lore_nodes,
            media=media_items,
            unsupported_fields=unsupported_fields,
            seed_update=seed_update,
        )

    def count_campaigns_using_world(self, world_id: str) -> int:
        """Return the number of active campaigns referencing this world ID."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM campaigns WHERE world_id = ?",
                (world_id,),
            ).fetchone()
            return int(row["cnt"]) if row else 0
        finally:
            conn.close()
