"""Campaign spatial overrides, Clerk location mutations, and SQLite row mappers."""

from __future__ import annotations

from collections.abc import Iterable
import json
import sqlite3
from typing import Any

from app.schemas.world import (
    DEFAULT_EDGE_SPEED_MODIFIER,
    DEFAULT_FALLBACK_DISTANCE_METERS,
    MAX_EDGE_DISTANCE_METERS,
    WALKING_METERS_PER_MINUTE,
    LocationContainer,
    LocationEdge,
    LocationNode,
    LoreNode,
    canonical_edge_pair_key,
    normalize_compass_direction,
    normalize_edge_distance_mode,
    normalize_edge_is_vertical,
    normalize_edge_obstacles,
    normalize_edge_speed_modifier,
    normalize_edge_travel_mode,
    parse_ghost_coords_json,
)


class CampaignSpatialHydrationMixin:
    """Revealed edge resolution, runtime overrides, clerk mutations, and spatial row mappers."""

    def _resolve_revealed_edge_state(
        self,
        world_id: str,
        revealed_edge_ids: Iterable[str],
        *,
        conn: sqlite3.Connection | None = None,
    ) -> tuple[set[str], set[tuple[str, str]]]:
        """Resolve exact revealed edge IDs and canonical endpoint pairs across active & superseded rows."""
        id_set = {str(eid) for eid in (revealed_edge_ids or ()) if eid}
        if not id_set:
            return set(), set()

        own_conn = conn is None
        active_conn = self._connect() if own_conn else conn
        try:
            placeholders = ",".join("?" for _ in id_set)
            rows = active_conn.execute(
                f"""
                SELECT from_location_id, to_location_id
                FROM location_edges
                WHERE world_id = ? AND id IN ({placeholders})
                """,
                (world_id, *sorted(id_set)),
            ).fetchall()
            pairs = {
                canonical_edge_pair_key(r["from_location_id"], r["to_location_id"])
                for r in rows
            }
            return id_set, pairs
        finally:
            if own_conn:
                active_conn.close()

    @staticmethod
    def _compute_remapped_edge_id_list(
        conn: sqlite3.Connection,
        *,
        world_id: str,
        existing_ids: list[str],
        remapped_edges: list[tuple[str, str]],
        new_edge_pairs: dict[str, tuple[str, str]],
    ) -> list[str] | None:
        if not existing_ids:
            return None
        id_set = set(existing_ids)
        placeholders = ",".join("?" for _ in id_set)
        revealed_rows = conn.execute(
            f"""
            SELECT from_location_id, to_location_id
            FROM location_edges
            WHERE world_id = ? AND id IN ({placeholders})
            """,
            (world_id, *sorted(id_set)),
        ).fetchall()
        revealed_pairs = {
            canonical_edge_pair_key(r["from_location_id"], r["to_location_id"])
            for r in revealed_rows
        }
        new_ids_to_add: list[str] = []
        for old_eid, new_eid in remapped_edges:
            if old_eid in id_set:
                new_ids_to_add.append(new_eid)
                continue
            pair = new_edge_pairs.get(new_eid)
            if pair is not None and pair in revealed_pairs:
                new_ids_to_add.append(new_eid)
        if not new_ids_to_add:
            return None
        return list(dict.fromkeys([*existing_ids, *new_ids_to_add]))

    @classmethod
    def _remap_revealed_edge_ids_in_snapshot(
        cls,
        conn: sqlite3.Connection,
        *,
        turn_id: str,
        world_id: str,
        remapped_edges: list[tuple[str, str]],
    ) -> None:
        """Preserve reveal state when CoW edge supersession replaces an already-revealed edge ID."""
        if not remapped_edges:
            return
        new_edge_pairs: dict[str, tuple[str, str]] = {}
        for _, new_eid in remapped_edges:
            if new_eid in new_edge_pairs:
                continue
            edge_row = conn.execute(
                "SELECT from_location_id, to_location_id FROM location_edges WHERE id = ?",
                (new_eid,),
            ).fetchone()
            if edge_row:
                new_edge_pairs[new_eid] = canonical_edge_pair_key(
                    edge_row["from_location_id"], edge_row["to_location_id"]
                )

        ws_row = conn.execute(
            "SELECT revealed_edge_ids_json FROM world_state_snapshots WHERE turn_id = ?",
            (turn_id,),
        ).fetchone()
        if ws_row and ws_row["revealed_edge_ids_json"]:
            try:
                existing_ids = [
                    str(eid)
                    for eid in json.loads(ws_row["revealed_edge_ids_json"] or "[]")
                    if eid
                ]
            except Exception:
                existing_ids = []
            merged = cls._compute_remapped_edge_id_list(
                conn,
                world_id=world_id,
                existing_ids=existing_ids,
                remapped_edges=remapped_edges,
                new_edge_pairs=new_edge_pairs,
            )
            if merged is not None:
                conn.execute(
                    "UPDATE world_state_snapshots SET revealed_edge_ids_json = ? WHERE turn_id = ?",
                    (json.dumps(merged), turn_id),
                )

        cs_rows = conn.execute(
            "SELECT character_id, discovered_state_json FROM character_states WHERE turn_id = ?",
            (turn_id,),
        ).fetchall()
        for cs_row in cs_rows:
            raw_disc = cs_row["discovered_state_json"] if "discovered_state_json" in cs_row.keys() else None
            if not raw_disc or raw_disc == "{}":
                continue
            try:
                disc_obj = json.loads(raw_disc)
            except Exception:
                continue
            if not isinstance(disc_obj, dict):
                continue
            char_rev = [str(eid) for eid in (disc_obj.get("revealed_edge_ids") or ()) if eid]
            merged_char = cls._compute_remapped_edge_id_list(
                conn,
                world_id=world_id,
                existing_ids=char_rev,
                remapped_edges=remapped_edges,
                new_edge_pairs=new_edge_pairs,
            )
            if merged_char is not None:
                disc_obj["revealed_edge_ids"] = merged_char
                conn.execute(
                    "UPDATE character_states SET discovered_state_json = ? WHERE turn_id = ? AND character_id = ?",
                    (json.dumps(disc_obj), turn_id, cs_row["character_id"]),
                )

    @staticmethod
    def _apply_campaign_spatial_overrides(
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        valid_turn_ids: set[str] | None,
        containers: list[LocationContainer],
        locations: list[LocationNode],
    ) -> tuple[list[LocationContainer], list[LocationNode]]:
        """Overlay branch-scoped spatial, cosmetic, and unvisited-metadata overrides chronologically."""
        if valid_turn_ids is not None and not valid_turn_ids:
            return containers, locations
        table_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='campaign_spatial_overrides'"
        ).fetchone()
        if not table_exists:
            return containers, locations

        rows = conn.execute(
            """
            SELECT o.*
            FROM campaign_spatial_overrides o
            JOIN turn_nodes t ON t.id = o.turn_id
            WHERE o.campaign_id = ?
            ORDER BY t.depth_index ASC, o.rowid ASC
            """,
            (campaign_id,),
        ).fetchall()
        if not rows:
            return containers, locations

        cont_by_id = {c.id: c for c in containers}
        loc_by_id = {loc.id: loc for loc in locations}
        superseded_loc_ids: set[str] = set()

        for r in rows:
            if valid_turn_ids is not None and r["turn_id"] not in valid_turn_ids:
                continue
            etype = r["entity_type"]
            eid = r["entity_id"]
            meta: dict[str, Any] = {}
            if r["metadata_override_json"]:
                try:
                    parsed = json.loads(r["metadata_override_json"])
                    if isinstance(parsed, dict):
                        meta = parsed
                except Exception:
                    meta = {}

            if etype == "container" and eid in cont_by_id:
                cont = cont_by_id[eid]
                cont.parent_container_id = r["parent_id"]
                cont.ui_x = r["ui_x"]
                cont.ui_y = r["ui_y"]
                cont.icon = r["icon"]
                if "name" in meta and isinstance(meta["name"], str) and meta["name"].strip():
                    cont.name = meta["name"].strip()
                if "description" in meta and isinstance(meta["description"], str):
                    cont.description = meta["description"]
                if "environmental_tags" in meta and isinstance(meta["environmental_tags"], list):
                    cont.environmental_tags = [
                        str(t) for t in meta["environmental_tags"] if str(t).strip()
                    ]
                if "ghost_coords" in meta and isinstance(meta["ghost_coords"], dict):
                    cont.ghost_coords = parse_ghost_coords_json(meta["ghost_coords"])
            elif etype == "location" and eid in loc_by_id:
                if meta.get("superseded"):
                    superseded_loc_ids.add(eid)
                    continue
                superseded_loc_ids.discard(eid)
                loc = loc_by_id[eid]
                loc.container_id = r["parent_id"]
                if r["is_entry_exit"] is not None:
                    loc.is_entry_exit = bool(r["is_entry_exit"])
                loc.ui_x = r["ui_x"]
                loc.ui_y = r["ui_y"]
                loc.icon = r["icon"]
                if "name" in meta and isinstance(meta["name"], str) and meta["name"].strip():
                    loc.name = meta["name"].strip()
                if "summary" in meta and isinstance(meta["summary"], str):
                    loc.summary = meta["summary"]
                if "description" in meta and isinstance(meta["description"], str):
                    loc.description = meta["description"]
                if "environmental_tags" in meta and isinstance(meta["environmental_tags"], list):
                    loc.environmental_tags = [
                        str(t) for t in meta["environmental_tags"] if str(t).strip()
                    ]
                if "starting_message" in meta and isinstance(meta["starting_message"], str):
                    loc.starting_message = meta["starting_message"]
                if "anchor_location_id" in meta:
                    raw_anchor = meta["anchor_location_id"]
                    loc.anchor_location_id = str(raw_anchor).strip() or None if isinstance(raw_anchor, str) else None

        if superseded_loc_ids:
            locations = [loc for loc in locations if loc.id not in superseded_loc_ids]
        return containers, locations

    def apply_clerk_location_mutation(
        self,
        *,
        campaign_id: str,
        turn_id: str,
        location: LocationNode,
        updated_description: str | None = None,
        tags_added: list[str] | None = None,
        tags_removed: list[str] | None = None,
    ) -> tuple[str, list[str], list[str], list[str]]:
        """Persist a branch-safe Clerk physical mutation via campaign_spatial_overrides without clobbering spatial layout.

        Returns (final_description, final_tags, applied_added, applied_removed).
        """
        final_desc = (
            updated_description.strip()
            if updated_description and updated_description.strip()
            else location.description
        )
        remove_lower = {t.strip().lower() for t in (tags_removed or []) if t and t.strip()}
        applied_removed: list[str] = []
        final_tags: list[str] = []
        seen_lower: set[str] = set()
        for existing in location.environmental_tags or []:
            clean = existing.strip()
            if not clean:
                continue
            low = clean.lower()
            if low in remove_lower:
                applied_removed.append(clean)
                continue
            if low not in seen_lower:
                seen_lower.add(low)
                final_tags.append(clean)
        applied_added: list[str] = []
        for add_t in tags_added or []:
            clean = add_t.strip()[:64]
            if not clean:
                continue
            low = clean.lower()
            if low not in seen_lower:
                seen_lower.add(low)
                final_tags.append(clean)
                applied_added.append(clean)

        conn = self._connect()
        try:
            existing_row = conn.execute(
                """
                SELECT parent_id, is_entry_exit, ui_x, ui_y, icon, metadata_override_json
                FROM campaign_spatial_overrides
                WHERE turn_id = ? AND campaign_id = ? AND entity_type = 'location' AND entity_id = ?
                """,
                (turn_id, campaign_id, location.id),
            ).fetchone()
            meta: dict[str, Any] = {}
            if existing_row and existing_row["metadata_override_json"]:
                try:
                    parsed = json.loads(existing_row["metadata_override_json"])
                    if isinstance(parsed, dict):
                        meta = dict(parsed)
                except Exception:
                    meta = {}

            parent_id = existing_row["parent_id"] if existing_row else location.container_id
            is_entry_exit = (
                existing_row["is_entry_exit"]
                if existing_row and existing_row["is_entry_exit"] is not None
                else (1 if location.is_entry_exit else 0)
            )
            ui_x = existing_row["ui_x"] if existing_row else location.ui_x
            ui_y = existing_row["ui_y"] if existing_row else location.ui_y
            icon = existing_row["icon"] if existing_row else location.icon

            meta["description"] = final_desc
            meta["environmental_tags"] = final_tags

            conn.execute(
                """
                INSERT OR REPLACE INTO campaign_spatial_overrides (
                    turn_id, campaign_id, entity_type, entity_id, parent_id,
                    is_entry_exit, ui_x, ui_y, icon, metadata_override_json
                )
                VALUES (?, ?, 'location', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    turn_id,
                    campaign_id,
                    location.id,
                    parent_id,
                    is_entry_exit,
                    ui_x,
                    ui_y,
                    icon,
                    json.dumps(meta),
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return final_desc, final_tags, applied_added, applied_removed

    @staticmethod
    def _row_to_lore_node(r: sqlite3.Row) -> LoreNode:
        keys = r.keys()
        return LoreNode(
            id=r["id"],
            world_id=r["world_id"],
            location_id=r["location_id"] if "location_id" in keys else None,
            container_id=r["container_id"] if "container_id" in keys else None,
            campaign_id=r["campaign_id"] if "campaign_id" in keys else None,
            created_at_turn_id=r["created_at_turn_id"] if "created_at_turn_id" in keys else None,
            origin_lore_id=r["origin_lore_id"] if "origin_lore_id" in keys else None,
            is_major_event=bool(r["is_major_event"]) if "is_major_event" in keys else False,
            event_timestamp=r["event_timestamp"] if "event_timestamp" in keys else None,
            title=r["title"],
            category=r["category"],
            content=r["content"],
            entity_tags=json.loads(r["entity_tags_json"] or "[]"),
        )

    @staticmethod
    def _row_to_container(r: sqlite3.Row) -> LocationContainer:
        keys = r.keys()
        return LocationContainer(
            id=r["id"],
            world_id=r["world_id"],
            created_at_turn_id=r["created_at_turn_id"] if "created_at_turn_id" in keys else None,
            parent_container_id=r["parent_container_id"] if "parent_container_id" in keys else None,
            depth=r["depth"],
            name=r["name"],
            description=r["description"] if "description" in keys and r["description"] else "",
            environmental_tags=json.loads(r["environmental_tags_json"] or "[]"),
            ui_x=r["ui_x"] if "ui_x" in keys else None,
            ui_y=r["ui_y"] if "ui_y" in keys else None,
            ghost_coords=(
                parse_ghost_coords_json(r["ghost_coords_json"])
                if "ghost_coords_json" in keys
                else {}
            ),
            icon=r["icon"] if "icon" in keys else None,
            image_media_id=r["image_media_id"] if "image_media_id" in keys else None,
            anchor_location_id=r["anchor_location_id"] if "anchor_location_id" in keys else None,
        )

    @staticmethod
    def _row_to_location(r: sqlite3.Row) -> LocationNode:
        keys = r.keys()
        return LocationNode(
            id=r["id"],
            world_id=r["world_id"],
            created_at_turn_id=r["created_at_turn_id"],
            superseded_at_turn_id=r["superseded_at_turn_id"] if "superseded_at_turn_id" in keys else None,
            container_id=r["container_id"] if "container_id" in keys else None,
            name=r["name"],
            summary=r["summary"],
            description=r["description"],
            environmental_tags=json.loads(r["environmental_tags_json"] or "[]"),
            is_starting_location=bool(r["is_starting_location"]),
            is_character_starting_location=(
                False
                if bool(r["is_starting_location"])
                else (
                    bool(r["is_character_starting_location"])
                    if "is_character_starting_location" in keys
                    else False
                )
            ),
            is_entry_exit=bool(r["is_entry_exit"]) if "is_entry_exit" in keys else False,
            starting_message=r["starting_message"] if "starting_message" in keys and r["starting_message"] else "",
            ui_x=r["ui_x"] if "ui_x" in keys else None,
            ui_y=r["ui_y"] if "ui_y" in keys else None,
            icon=r["icon"] if "icon" in keys else None,
            image_media_id=r["image_media_id"] if "image_media_id" in keys else None,
            anchor_location_id=r["anchor_location_id"] if "anchor_location_id" in keys else None,
        )

    @staticmethod
    def _row_to_edge(r: sqlite3.Row) -> LocationEdge:
        keys = r.keys()
        raw_cdir = r["compass_direction"] if "compass_direction" in keys else None
        cdir = normalize_compass_direction(raw_cdir, r["direction_label"])
        if "distance_meters" in keys and r["distance_meters"] is not None:
            distance_meters = max(1, min(MAX_EDGE_DISTANCE_METERS, int(r["distance_meters"])))
        elif "travel_minutes" in keys and r["travel_minutes"] is not None:
            distance_meters = max(
                1,
                min(
                    MAX_EDGE_DISTANCE_METERS,
                    int(r["travel_minutes"]) * WALKING_METERS_PER_MINUTE,
                ),
            )
        else:
            distance_meters = DEFAULT_FALLBACK_DISTANCE_METERS

        raw_obs: Any = []
        if "obstacles_json" in keys and r["obstacles_json"]:
            try:
                raw_obs = json.loads(r["obstacles_json"] or "[]")
            except Exception:
                raw_obs = []
        legacy_locked = (
            bool(r["is_locked_or_hidden"])
            if "is_locked_or_hidden" in keys and r["is_locked_or_hidden"] is not None
            else False
        )
        is_blocked = (
            bool(r["is_blocked"])
            if "is_blocked" in keys and r["is_blocked"] is not None
            else legacy_locked
        )
        is_secret = (
            bool(r["is_secret"])
            if "is_secret" in keys and r["is_secret"] is not None
            else False
        )
        return LocationEdge(
            id=r["id"],
            world_id=r["world_id"],
            from_location_id=r["from_location_id"],
            to_location_id=r["to_location_id"],
            direction_label=r["direction_label"],
            compass_direction=cdir,
            distance_meters=distance_meters,
            speed_modifier=normalize_edge_speed_modifier(
                r["speed_modifier"] if "speed_modifier" in keys else DEFAULT_EDGE_SPEED_MODIFIER
            ),
            travel_mode=normalize_edge_travel_mode(
                r["travel_mode"] if "travel_mode" in keys else None
            ),
            obstacles=normalize_edge_obstacles(raw_obs),
            is_blocked=is_blocked,
            is_secret=is_secret,
            distance_mode=normalize_edge_distance_mode(
                r["distance_mode"] if "distance_mode" in keys else "flexible"
            ),
            is_vertical=normalize_edge_is_vertical(
                r["is_vertical"] if "is_vertical" in keys else False
            ),
            created_at_turn_id=r["created_at_turn_id"],
            superseded_at_turn_id=r["superseded_at_turn_id"] if "superseded_at_turn_id" in keys else None,
        )
