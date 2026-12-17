"""Connection-scoped world graph and lore replacement helpers for update_world."""

from __future__ import annotations

import json
import sqlite3
import uuid

import numpy as np

from app.db.repos.base import (
    _remap_character_items_for_world_update,
    format_lore_vector_fields,
)
from app.db.repos.character_routine_helpers import remap_and_prune_character_default_routine
from app.db.repos.worlds.cast_lifecycle import clone_world_bundled_cast_conn
from app.db.repos.worlds.read import _world_payload_differs
from app.db.vector_store import current_embedding_fingerprint
from app.schemas.world import (
    MAX_EDGE_DISTANCE_METERS,
    LocationContainer,
    LocationEdge,
    LocationNode,
    WorldRecord,
    WorldUpdatePayload,
    normalize_compass_direction,
    normalize_edge_distance_mode,
    normalize_edge_is_vertical,
    normalize_edge_obstacles,
    normalize_edge_speed_modifier,
    normalize_edge_travel_mode,
    pick_available_compass_direction,
    remap_ghost_coords_dict,
    sanitize_location_anchors,
    sanitize_world_unsupported_fields,
)


class WorldsUpdateGraphMixin:
    """Connection-scoped spatial graph, lore, and CoW fork helpers used by update_world."""

    @staticmethod
    def _prepare_world_update_target_conn(
        conn: sqlite3.Connection,
        *,
        world_id: str,
        orig: WorldRecord,
        payload: WorldUpdatePayload,
        base_locations: list[LocationNode],
        base_edges: list[LocationEdge],
        owner_id: str | None,
        now: str,
    ) -> tuple[str, bool, int, set[str]]:
        """Prepare in-place overwrite or silent CoW fork and return (target_world_id, reuse_ids, campaigns_using, valid_image_media_ids)."""
        w_owner_row = conn.execute(
            "SELECT owner_id, seed_key, seed_version, seed_modified, dismissed_seed_version FROM worlds WHERE id = ?",
            (world_id,),
        ).fetchone()
        w_owner_keys = w_owner_row.keys() if w_owner_row else ()
        effective_owner_id = (
            w_owner_row["owner_id"] if w_owner_row and "owner_id" in w_owner_keys else owner_id
        )
        seed_key = w_owner_row["seed_key"] if w_owner_row else None
        seed_version = w_owner_row["seed_version"] if w_owner_row else None
        prev_seed_modified = int(w_owner_row["seed_modified"] or 0) if w_owner_row else 0
        dismissed_seed_version = (
            w_owner_row["dismissed_seed_version"]
            if w_owner_row and "dismissed_seed_version" in w_owner_keys
            else None
        )
        usage_row = conn.execute("SELECT COUNT(*) AS cnt FROM campaigns WHERE world_id = ?", (world_id,)).fetchone()
        campaigns_using = int(usage_row["cnt"]) if usage_row else 0
        reuse_ids = campaigns_using == 0
        effective_unsupported = sanitize_world_unsupported_fields(
            orig.unsupported_fields if payload.unsupported_fields is None else payload.unsupported_fields,
            strict=True,
        )
        unsupported_json = json.dumps(effective_unsupported)
        if not seed_key:
            next_seed_modified = prev_seed_modified
        elif prev_seed_modified:
            next_seed_modified = 1
        else:
            next_seed_modified = (
                1
                if _world_payload_differs(orig, payload, base_locations, base_edges, effective_unsupported)
                else 0
            )

        if reuse_ids:
            # In-place update (zero active campaigns reference this world)
            target_world_id = world_id
            conn.execute(
                "UPDATE worlds SET name = ?, global_rules_json = ?, unsupported_fields_json = ?, seed_modified = ? WHERE id = ?",
                (payload.name, payload.global_rules.model_dump_json(), unsupported_json, next_seed_modified, target_world_id),
            )
            conn.execute("DELETE FROM location_edges WHERE world_id = ? AND created_at_turn_id IS NULL", (target_world_id,))
            conn.execute("DELETE FROM location_props WHERE world_id = ? AND campaign_id IS NULL", (target_world_id,))
            conn.execute("DELETE FROM location_nodes WHERE world_id = ? AND created_at_turn_id IS NULL", (target_world_id,))
            conn.execute("DELETE FROM lore_nodes WHERE world_id = ? AND campaign_id IS NULL", (target_world_id,))
            conn.execute("DELETE FROM location_containers WHERE world_id = ?", (target_world_id,))
            conn.execute(
                """
                DELETE FROM vector_entries
                WHERE world_id = ?
                  AND source_type IN ('lore', 'location_lore', 'container_lore')
                  AND (campaign_id IS NULL OR campaign_id = '')
                """,
                (target_world_id,),
            )
        else:
            # Silent Copy-on-Write fork: freeze old world for running campaigns & mark pending_deletion = 1
            conn.execute("UPDATE worlds SET pending_deletion = 1 WHERE id = ?", (world_id,))
            target_world_id = f"world_{uuid.uuid4().hex[:10]}"
            conn.execute(
                """
                INSERT INTO worlds (
                    id, owner_id, name, global_rules_json, unsupported_fields_json,
                    seed_key, seed_version, seed_modified, dismissed_seed_version,
                    pending_deletion, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    target_world_id, effective_owner_id, payload.name, payload.global_rules.model_dump_json(),
                    unsupported_json, seed_key, seed_version, next_seed_modified, dismissed_seed_version, now,
                ),
            )

        valid_image_media_ids = {
            r["media_id"]
            for r in conn.execute(
                """
                SELECT wml.media_id
                FROM world_media_links wml
                JOIN media_assets ma ON ma.id = wml.media_id
                WHERE wml.world_id = ? AND ma.media_type = 'image'
                """,
                (world_id,),
            ).fetchall()
        }
        if not reuse_ids:
            conn.execute(
                """
                INSERT OR IGNORE INTO world_media_links (world_id, media_id, sort_order, label_override, created_at)
                SELECT ?, media_id, sort_order, label_override, created_at
                FROM world_media_links
                WHERE world_id = ?
                """,
                (target_world_id, world_id),
            )
        return target_world_id, reuse_ids, campaigns_using, valid_image_media_ids

    @staticmethod
    def _insert_remapped_containers_conn(
        conn: sqlite3.Connection,
        *,
        target_world_id: str,
        sorted_containers: list[LocationContainer],
        loc_id_map: dict[str, str],
        valid_new_loc_ids: set[str],
        valid_image_media_ids: set[str],
        reuse_ids: bool,
        now: str,
    ) -> tuple[dict[str, str], list[LocationContainer]]:
        """Persist remapped containers and return (cont_id_map, remapped_container_models)."""
        existing_taken_cont_ids = {r["id"] for r in conn.execute("SELECT id FROM location_containers").fetchall()}
        cont_id_map: dict[str, str] = {}
        remapped_conts: list[LocationContainer] = []
        for cont in sorted_containers:
            can_reuse_cont = (
                reuse_ids and bool(cont.id) and not cont.id.startswith("new_") and cont.id not in existing_taken_cont_ids
            )
            new_cont_id = cont.id if can_reuse_cont else f"cont_{uuid.uuid4().hex[:10]}"
            existing_taken_cont_ids.add(new_cont_id)
            cont_id_map[cont.id] = new_cont_id
            mapped_parent_id = cont_id_map.get(cont.parent_container_id) if cont.parent_container_id else None
            remapped_conts.append(
                cont.model_copy(
                    update={"id": new_cont_id, "world_id": target_world_id, "parent_container_id": mapped_parent_id}
                )
            )
            cont_media_id = cont.image_media_id if cont.image_media_id and cont.image_media_id in valid_image_media_ids else None
            ghost_coords_json = json.dumps(
                remap_ghost_coords_dict(getattr(cont, "ghost_coords", {}), loc_id_map, valid_ids=valid_new_loc_ids)
            )
            conn.execute(
                """
                INSERT INTO location_containers (
                    id, world_id, created_at_turn_id, parent_container_id, depth, name,
                    description, environmental_tags_json, ui_x, ui_y, ghost_coords_json, icon, image_media_id, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_cont_id, target_world_id, cont.created_at_turn_id if can_reuse_cont else None,
                    mapped_parent_id, cont.depth, cont.name, cont.description,
                    json.dumps(cont.environmental_tags), cont.ui_x, cont.ui_y, ghost_coords_json,
                    cont.icon, cont_media_id, now,
                ),
            )
        return cont_id_map, remapped_conts

    def _replace_world_containers_and_locations_conn(
        self,
        conn: sqlite3.Connection,
        *,
        target_world_id: str,
        sorted_containers: list[LocationContainer],
        base_locations: list[LocationNode],
        valid_image_media_ids: set[str],
        reuse_ids: bool,
        now: str,
    ) -> tuple[dict[str, str], dict[str, str]]:
        """Insert remapped containers, sanitize anchor references, and insert location nodes."""
        existing_taken_loc_ids = {r["id"] for r in conn.execute("SELECT id FROM location_nodes").fetchall()}
        loc_id_map: dict[str, str] = {}
        for loc in base_locations:
            can_reuse_loc = (
                reuse_ids and bool(loc.id) and not loc.id.startswith("new_") and loc.id not in existing_taken_loc_ids
            )
            new_loc_id = loc.id if can_reuse_loc else f"loc_{uuid.uuid4().hex[:10]}"
            existing_taken_loc_ids.add(new_loc_id)
            loc_id_map[loc.id] = new_loc_id

        cont_id_map, remapped_conts_for_anchors = self._insert_remapped_containers_conn(
            conn,
            target_world_id=target_world_id,
            sorted_containers=sorted_containers,
            loc_id_map=loc_id_map,
            valid_new_loc_ids=set(loc_id_map.values()),
            valid_image_media_ids=valid_image_media_ids,
            reuse_ids=reuse_ids,
            now=now,
        )

        has_start = any(loc.is_starting_location for loc in base_locations)
        remapped_locs_for_anchors: list[tuple[LocationNode, str | None, int, int, int, str]] = []
        sanitized_loc_models: list[LocationNode] = []
        for idx, loc in enumerate(base_locations):
            new_loc_id = loc_id_map[loc.id]
            is_start = 1 if (loc.is_starting_location or (not has_start and idx == 0)) else 0
            is_char_start = (
                0 if is_start else (1 if getattr(loc, "is_character_starting_location", False) else 0)
            )
            is_portal = 1 if getattr(loc, "is_entry_exit", False) else 0
            starting_msg = getattr(loc, "starting_message", "") or ""
            mapped_loc_cont = cont_id_map.get(loc.container_id) if loc.container_id else None
            loc_media_id = loc.image_media_id if loc.image_media_id and loc.image_media_id in valid_image_media_ids else None
            raw_anchor = getattr(loc, "anchor_location_id", None)
            mapped_anchor = loc_id_map.get(raw_anchor) if raw_anchor else None
            sanitized_loc = loc.model_copy(
                update={
                    "id": new_loc_id,
                    "world_id": target_world_id,
                    "container_id": mapped_loc_cont,
                    "anchor_location_id": mapped_anchor,
                    "is_character_starting_location": bool(is_char_start),
                }
            )
            sanitized_loc_models.append(sanitized_loc)
            remapped_locs_for_anchors.append(
                (sanitized_loc, loc_media_id, is_start, is_char_start, is_portal, starting_msg)
            )

        sanitize_location_anchors(remapped_conts_for_anchors, sanitized_loc_models)

        for sanitized_loc, loc_media_id, is_start, is_char_start, is_portal, starting_msg in remapped_locs_for_anchors:
            conn.execute(
                """
                INSERT INTO location_nodes (
                    id, world_id, created_at_turn_id, superseded_at_turn_id, container_id, name, summary,
                    description, environmental_tags_json, is_starting_location, is_character_starting_location,
                    is_entry_exit, starting_message, ui_x, ui_y, icon, image_media_id, anchor_location_id
                )
                VALUES (?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sanitized_loc.id, target_world_id, sanitized_loc.container_id, sanitized_loc.name,
                    sanitized_loc.summary, sanitized_loc.description, json.dumps(sanitized_loc.environmental_tags),
                    is_start, is_char_start, is_portal, starting_msg,
                    sanitized_loc.ui_x, sanitized_loc.ui_y, sanitized_loc.icon,
                    loc_media_id, sanitized_loc.anchor_location_id,
                ),
            )
        return loc_id_map, cont_id_map

    def _replace_world_edges_and_repoint_chars_conn(
        self,
        conn: sqlite3.Connection,
        *,
        source_world_id: str,
        target_world_id: str,
        base_edges: list[LocationEdge],
        loc_id_map: dict[str, str],
        reuse_ids: bool,
        char_default_locs: list[sqlite3.Row] = (),  # type: ignore[assignment]
        char_default_routines: list[sqlite3.Row] = (),  # type: ignore[assignment]
    ) -> set[tuple[str, str]]:
        """Insert remapped location edges and repoint active template characters & default spawns."""
        existing_taken_edge_ids = {r["id"] for r in conn.execute("SELECT id FROM location_edges").fetchall()}
        occupied_from: dict[str, set[str]] = {}
        valid_edge_pairs: set[tuple[str, str]] = set()
        for edge in base_edges:
            from_id = loc_id_map.get(edge.from_location_id)
            to_id = loc_id_map.get(edge.to_location_id)
            if not from_id or not to_id:
                continue
            valid_edge_pairs.add((from_id, to_id))
            can_reuse_edge = (
                reuse_ids and bool(edge.id) and not edge.id.startswith("new_") and edge.id not in existing_taken_edge_ids
            )
            new_edge_id = edge.id if can_reuse_edge else f"edge_{uuid.uuid4().hex[:10]}"
            existing_taken_edge_ids.add(new_edge_id)
            occ = occupied_from.setdefault(from_id, set())
            preferred_dir = normalize_compass_direction(edge.compass_direction, edge.direction_label)
            cdir = (
                preferred_dir
                if getattr(edge, "compass_direction", None)
                else pick_available_compass_direction(preferred_dir, occ)
            )
            occ.add(cdir)
            conn.execute(
                """
                INSERT INTO location_edges (
                    id, world_id, from_location_id, to_location_id,
                    direction_label, compass_direction, distance_meters,
                    speed_modifier, travel_mode, obstacles_json,
                    is_blocked, is_secret, distance_mode, is_vertical, created_at_turn_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    new_edge_id, target_world_id, from_id, to_id, edge.direction_label, cdir,
                    max(1, min(MAX_EDGE_DISTANCE_METERS, int(edge.distance_meters))),
                    normalize_edge_speed_modifier(edge.speed_modifier),
                    normalize_edge_travel_mode(edge.travel_mode),
                    json.dumps(normalize_edge_obstacles(edge.obstacles)),
                    1 if edge.is_blocked else 0,
                    1 if edge.is_secret else 0,
                    normalize_edge_distance_mode(getattr(edge, "distance_mode", "flexible")),
                    1 if normalize_edge_is_vertical(getattr(edge, "is_vertical", False)) else 0,
                ),
            )

        valid_loc_ids = set(loc_id_map.values())
        if not reuse_ids:
            # Repoint active (non-deleted) library characters to the new world version
            conn.execute(
                "UPDATE characters SET world_id = ? WHERE world_id = ? AND character_scope = 'library' AND pending_deletion = 0",
                (target_world_id, source_world_id),
            )
            conn.execute(
                """
                UPDATE vector_entries
                SET world_id = ?
                WHERE world_id = ?
                  AND source_type = 'character_shard'
                  AND character_id IN (
                      SELECT id FROM characters WHERE world_id = ? AND character_scope = 'library' AND pending_deletion = 0
                  )
                """,
                (target_world_id, source_world_id, target_world_id),
            )
            clone_world_bundled_cast_conn(
                conn,
                self,
                source_world_id=source_world_id,
                target_world_id=target_world_id,
                loc_id_map=loc_id_map,
                valid_loc_ids=valid_loc_ids,
                valid_edge_pairs=valid_edge_pairs,
                mark_source_pending_deletion=True,
            )

        if char_default_locs:
            valid_char_start_ids = {
                str(r["id"])
                for r in conn.execute(
                    """
                    SELECT id FROM location_nodes
                    WHERE world_id = ? AND created_at_turn_id IS NULL AND superseded_at_turn_id IS NULL
                      AND is_starting_location = 0 AND is_character_starting_location = 1
                    """,
                    (target_world_id,),
                ).fetchall()
            }
            for cr in char_default_locs:
                c_scope = str(cr["character_scope"]) if "character_scope" in cr.keys() else "library"
                if not reuse_ids and c_scope == "world_bundled":
                    continue
                allowed_locs = valid_loc_ids if c_scope == "world_bundled" else valid_char_start_ids
                mapped_loc_id = loc_id_map.get(str(cr["default_starting_location_id"]))
                next_default_loc = mapped_loc_id if mapped_loc_id in allowed_locs else None
                conn.execute(
                    "UPDATE characters SET default_starting_location_id = ? WHERE id = ?",
                    (next_default_loc, str(cr["id"])),
                )

        if char_default_routines:
            for cr in char_default_routines:
                c_scope = str(cr["character_scope"]) if "character_scope" in cr.keys() else "library"
                if not reuse_ids and c_scope == "world_bundled":
                    continue
                next_routine_json = remap_and_prune_character_default_routine(
                    cr["default_routine_json"],
                    valid_loc_ids=valid_loc_ids,
                    valid_edge_pairs=valid_edge_pairs,
                    loc_id_map=loc_id_map,
                )
                conn.execute(
                    "UPDATE characters SET default_routine_json = ? WHERE id = ?",
                    (next_routine_json, str(cr["id"])),
                )
        return valid_edge_pairs

    def _replace_world_level_lore_and_remap_items_conn(
        self,
        conn: sqlite3.Connection,
        *,
        target_world_id: str,
        payload: WorldUpdatePayload,
        campaigns_using: int,
        existing_taken_lore_ids: set[str],
        existing_lore_blobs: dict[tuple[str, str, str], bytes],
        lore_embeddings: dict[int, np.ndarray] | None,
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None,
        loc_id_map: dict[str, str] | None = None,
        valid_edge_pairs: set[tuple[str, str]] | None = None,
    ) -> tuple[dict[str, str], set[str]]:
        """Insert world-level lore nodes/vectors and remap ItemInstance `lore_id`/`unlocks_links`."""
        artifact_id_map: dict[str, str] = {}
        valid_new_artifact_ids: set[str] = set()
        for idx, lore in enumerate(payload.lore_nodes):
            can_reuse_id = (
                campaigns_using == 0
                and bool(lore.id)
                and not lore.id.startswith("new_")
                and lore.id not in existing_taken_lore_ids
            )
            lore_id = lore.id if can_reuse_id else f"lore_{uuid.uuid4().hex[:10]}"
            existing_taken_lore_ids.add(lore_id)
            if lore.category == "artifact":
                valid_new_artifact_ids.add(lore_id)
                if lore.id:
                    artifact_id_map[lore.id] = lore_id
            tags_json = json.dumps(lore.entity_tags)
            w_is_major = 1 if (lore.category == "history" and bool(lore.is_major_event)) else 0
            w_ev_ts = lore.event_timestamp if lore.category == "history" else None
            conn.execute(
                """
                INSERT INTO lore_nodes (
                    id, world_id, location_id, campaign_id, is_major_event, event_timestamp,
                    title, category, content, entity_tags_json
                )
                VALUES (?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lore_id, target_world_id, w_is_major, w_ev_ts,
                    lore.title, lore.category, lore.content, tags_json,
                ),
            )
            vec_title, vec_keywords = format_lore_vector_fields(
                "world", "", lore.title, lore.category, w_ev_ts, lore.entity_tags
            )
            vec_kw_json = json.dumps(vec_keywords)
            blob_key = (vec_title, lore.content, vec_kw_json)
            if blob_key in existing_lore_blobs:
                conn.execute(
                    """
                    INSERT INTO vector_entries (
                        id, source_type, world_id, location_id, character_id, campaign_id,
                        anchor_turn_id, title, content, keywords_json, embedding_blob, embedding_fingerprint
                    )
                    VALUES (?, 'lore', ?, NULL, NULL, NULL, NULL, ?, ?, ?, ?, ?)
                    """,
                    (
                        lore_id,
                        target_world_id,
                        vec_title,
                        lore.content,
                        vec_kw_json,
                        existing_lore_blobs[blob_key],
                        current_embedding_fingerprint(),
                    ),
                )
            else:
                precomputed = (
                    lore_embeddings.get(idx)
                    if lore_embeddings and idx in lore_embeddings
                    else (precomputed_embeddings.get(blob_key) if precomputed_embeddings else None)
                )
                self.vector_store.upsert_entry(
                    entry_id=lore_id,
                    source_type="lore",
                    world_id=target_world_id,
                    title=vec_title,
                    content=lore.content,
                    keywords=vec_keywords,
                    embedding=precomputed,
                    conn=conn,
                )

        world_char_rows = conn.execute(
            "SELECT id, equipped_json, inventory_json FROM characters WHERE world_id = ? AND origin_campaign_id IS NULL AND pending_deletion = 0",
            (target_world_id,),
        ).fetchall()
        for wc in world_char_rows:
            remapped_eq, eq_changed = _remap_character_items_for_world_update(
                wc["equipped_json"] or "[]",
                artifact_id_map,
                valid_new_artifact_ids,
                loc_id_map=loc_id_map,
                valid_edge_pairs=valid_edge_pairs,
            )
            remapped_inv, inv_changed = _remap_character_items_for_world_update(
                wc["inventory_json"] or "[]",
                artifact_id_map,
                valid_new_artifact_ids,
                loc_id_map=loc_id_map,
                valid_edge_pairs=valid_edge_pairs,
            )
            if eq_changed or inv_changed:
                conn.execute(
                    "UPDATE characters SET equipped_json = ?, inventory_json = ? WHERE id = ?",
                    (remapped_eq, remapped_inv, wc["id"]),
                )
        return artifact_id_map, valid_new_artifact_ids

    def _replace_location_lore_conn(
        self,
        conn: sqlite3.Connection,
        *,
        target_world_id: str,
        base_locations: list[LocationNode],
        loc_id_map: dict[str, str],
        reuse_ids: bool,
        campaigns_using: int,
        artifact_id_map: dict[str, str],
        valid_new_artifact_ids: set[str],
        existing_taken_lore_ids: set[str],
        existing_lore_blobs: dict[tuple[str, str, str], bytes],
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None,
        valid_edge_pairs: set[tuple[str, str]] | None = None,
    ) -> None:
        """Insert base location props and location-level lore nodes with non-secret vectors."""
        existing_taken_prop_ids = {r["id"] for r in conn.execute("SELECT id FROM location_props").fetchall()}
        valid_loc_ids = set(loc_id_map.values())
        for loc in base_locations:
            mapped_loc_id = loc_id_map.get(loc.id)
            if not mapped_loc_id:
                continue
            for p_idx, prop in enumerate(getattr(loc, "props", None) or []):
                can_reuse_prop_id = (
                    reuse_ids and bool(prop.id) and not prop.id.startswith("new_") and prop.id not in existing_taken_prop_ids
                )
                prop_id = prop.id if can_reuse_prop_id else f"prop_{uuid.uuid4().hex[:10]}"
                existing_taken_prop_ids.add(prop_id)
                mapped_lore_id: str | None = None
                if prop.lore_id:
                    cand = artifact_id_map.get(prop.lore_id, prop.lore_id)
                    if cand in valid_new_artifact_ids:
                        mapped_lore_id = cand
                prop_flags = [f for f in prop.flags if f != "artifact"]
                if mapped_lore_id:
                    prop_flags.append("artifact")
                prop_links: list[dict[str, object]] = []
                for ov in (getattr(prop, "unlocks_links", None) or []):
                    m_src = loc_id_map.get(ov.from_location_id, ov.from_location_id)
                    m_dst = loc_id_map.get(ov.to_location_id, ov.to_location_id)
                    if not m_src or not m_dst or m_src == m_dst:
                        continue
                    if m_src not in valid_loc_ids or m_dst not in valid_loc_ids:
                        continue
                    if valid_edge_pairs is not None and (m_src, m_dst) not in valid_edge_pairs and (
                        not ov.bidirectional or (m_dst, m_src) not in valid_edge_pairs
                    ):
                        continue
                    prop_links.append(
                        {
                            "from_location_id": m_src,
                            "to_location_id": m_dst,
                            "bidirectional": bool(ov.bidirectional),
                        }
                    )
                conn.execute(
                    """
                    INSERT INTO location_props (
                        id, world_id, location_id, campaign_id, name, note, directives, flags_json, lore_id, unlocks_links_json, is_hidden, sort_order
                    )
                    VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        prop_id, target_world_id, mapped_loc_id, prop.name, prop.note,
                        getattr(prop, "directives", "") or "",
                        json.dumps(prop_flags), mapped_lore_id, json.dumps(prop_links),
                        1 if prop.is_hidden else 0, p_idx,
                    ),
                )
            for loc_lore in loc.lore_nodes:
                can_reuse_loc_lore_id = (
                    campaigns_using == 0
                    and bool(loc_lore.id)
                    and not loc_lore.id.startswith("new_")
                    and loc_lore.id not in existing_taken_lore_ids
                )
                loc_lore_id = loc_lore.id if can_reuse_loc_lore_id else f"lore_{uuid.uuid4().hex[:10]}"
                existing_taken_lore_ids.add(loc_lore_id)
                loc_tags_json = json.dumps(loc_lore.entity_tags)
                loc_is_major = 1 if (loc_lore.category == "history" and bool(loc_lore.is_major_event)) else 0
                loc_ev_ts = loc_lore.event_timestamp if loc_lore.category == "history" else None
                conn.execute(
                    """
                    INSERT INTO lore_nodes (
                        id, world_id, location_id, campaign_id, is_major_event, event_timestamp,
                        title, category, content, entity_tags_json
                    )
                    VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        loc_lore_id, target_world_id, mapped_loc_id, loc_is_major, loc_ev_ts,
                        loc_lore.title, loc_lore.category, loc_lore.content, loc_tags_json,
                    ),
                )
                if loc_lore.category != "secret":
                    vec_title, vec_keywords = format_lore_vector_fields(
                        "location", loc.name, loc_lore.title, loc_lore.category, loc_ev_ts, loc_lore.entity_tags
                    )
                    vec_kw_json = json.dumps(vec_keywords)
                    blob_key = (vec_title, loc_lore.content, vec_kw_json)
                    if blob_key in existing_lore_blobs:
                        conn.execute(
                            """
                            INSERT INTO vector_entries (
                                id, source_type, world_id, location_id, character_id, campaign_id,
                                anchor_turn_id, title, content, keywords_json, embedding_blob, embedding_fingerprint
                            )
                            VALUES (?, 'location_lore', ?, ?, NULL, NULL, NULL, ?, ?, ?, ?, ?)
                            """,
                            (
                                loc_lore_id,
                                target_world_id,
                                mapped_loc_id,
                                vec_title,
                                loc_lore.content,
                                vec_kw_json,
                                existing_lore_blobs[blob_key],
                                current_embedding_fingerprint(),
                            ),
                        )
                    else:
                        pre_vec = precomputed_embeddings.get(blob_key) if precomputed_embeddings else None
                        self.vector_store.upsert_entry(
                            entry_id=loc_lore_id,
                            source_type="location_lore",
                            world_id=target_world_id,
                            location_id=mapped_loc_id,
                            title=vec_title,
                            content=loc_lore.content,
                            keywords=vec_keywords,
                            embedding=pre_vec,
                            conn=conn,
                        )

    def _replace_container_lore_conn(
        self,
        conn: sqlite3.Connection,
        *,
        target_world_id: str,
        sorted_containers: list[LocationContainer],
        cont_id_map: dict[str, str],
        reuse_ids: bool,
        existing_taken_lore_ids: set[str],
        existing_lore_blobs: dict[tuple[str, str, str], bytes],
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None,
    ) -> None:
        """Insert base Level-1 container lore nodes and non-secret container_lore vectors."""
        for cont in sorted_containers:
            if cont.depth != 1:
                continue
            mapped_cont_id = cont_id_map.get(cont.id)
            if not mapped_cont_id:
                continue
            for cont_lore in cont.lore_nodes:
                can_reuse_cont_lore_id = (
                    reuse_ids
                    and bool(cont_lore.id)
                    and not cont_lore.id.startswith("new_")
                    and cont_lore.id not in existing_taken_lore_ids
                )
                cont_lore_id = cont_lore.id if can_reuse_cont_lore_id else f"lore_{uuid.uuid4().hex[:10]}"
                existing_taken_lore_ids.add(cont_lore_id)
                cont_tags_json = json.dumps(cont_lore.entity_tags)
                c_ev_ts = cont_lore.event_timestamp if cont_lore.category == "history" else None
                conn.execute(
                    """
                    INSERT INTO lore_nodes (
                        id, world_id, location_id, container_id, campaign_id, is_major_event, event_timestamp,
                        title, category, content, entity_tags_json
                    )
                    VALUES (?, ?, NULL, ?, NULL, 0, ?, ?, ?, ?, ?)
                    """,
                    (
                        cont_lore_id, target_world_id, mapped_cont_id, c_ev_ts,
                        cont_lore.title, cont_lore.category, cont_lore.content, cont_tags_json,
                    ),
                )
                if cont_lore.category != "secret":
                    vec_title, vec_keywords = format_lore_vector_fields(
                        "container", cont.name, cont_lore.title, cont_lore.category, c_ev_ts, cont_lore.entity_tags
                    )
                    vec_kw_json = json.dumps(vec_keywords)
                    blob_key = (vec_title, cont_lore.content, vec_kw_json)
                    if blob_key in existing_lore_blobs:
                        conn.execute(
                            """
                            INSERT INTO vector_entries (
                                id, source_type, world_id, location_id, container_id, character_id, campaign_id,
                                anchor_turn_id, title, content, keywords_json, embedding_blob, embedding_fingerprint
                            )
                            VALUES (?, 'container_lore', ?, NULL, ?, NULL, NULL, NULL, ?, ?, ?, ?, ?)
                            """,
                            (
                                cont_lore_id,
                                target_world_id,
                                mapped_cont_id,
                                vec_title,
                                cont_lore.content,
                                vec_kw_json,
                                existing_lore_blobs[blob_key],
                                current_embedding_fingerprint(),
                            ),
                        )
                    else:
                        pre_vec = precomputed_embeddings.get(blob_key) if precomputed_embeddings else None
                        self.vector_store.upsert_entry(
                            entry_id=cont_lore_id,
                            source_type="container_lore",
                            world_id=target_world_id,
                            container_id=mapped_cont_id,
                            title=vec_title,
                            content=cont_lore.content,
                            keywords=vec_keywords,
                            embedding=pre_vec,
                            conn=conn,
                        )
