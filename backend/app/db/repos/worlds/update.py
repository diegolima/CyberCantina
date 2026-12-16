"""World CoW update orchestrators and pending-deletion lifecycle operations."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import numpy as np

from app.db.repos.base import (
    _compute_missing_embeddings,
    format_lore_vector_fields,
)
from app.db.repos.worlds.cast_lifecycle import (
    mark_world_cast_pending_deletion_conn,
    prune_unreferenced_world_bundled_cast_conn,
)
from app.db.repos.worlds.read import _worlds_now_iso
from app.db.vector_store import combine_entry_text, current_embedding_fingerprint
from app.schemas.world import WorldRecord, WorldUpdatePayload


class WorldsUpdateMixin:
    """In-place/CoW world updates and soft/hard world deletion lifecycle."""

    @staticmethod
    def _load_existing_world_lore_blobs_conn(
        conn: sqlite3.Connection, world_id: str
    ) -> dict[tuple[str, str, str], bytes]:
        """Cache existing world, location, and container lore vector blobs matching active fingerprint."""
        active_fp = current_embedding_fingerprint()
        vec_rows = conn.execute(
            """
            SELECT title, content, keywords_json, embedding_blob
            FROM vector_entries
            WHERE world_id = ?
              AND source_type IN ('lore', 'location_lore', 'container_lore')
              AND (campaign_id IS NULL OR campaign_id = '')
              AND (embedding_fingerprint IS NULL OR embedding_fingerprint = ?)
            """,
            (world_id, active_fp),
        ).fetchall()
        return {
            (r["title"], r["content"], r["keywords_json"]): bytes(r["embedding_blob"])
            for r in vec_rows
        }

    def update_world(
        self,
        world_id: str,
        payload: WorldUpdatePayload,
        lore_embeddings: dict[int, np.ndarray] | None = None,
        owner_id: str | None = None,
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None = None,
        *,
        out_maps: dict[str, Any] | None = None,
    ) -> WorldRecord:
        """Update a world in-place if unused, or silently fork a new Copy-on-Write version if used by campaigns."""
        orig = self.get_world(world_id, base_only=True, owner_id=owner_id)
        now = _worlds_now_iso()
        conn = self._connect()
        try:
            existing_lore_blobs = self._load_existing_world_lore_blobs_conn(conn, world_id)
            base_locations = [loc for loc in payload.locations if not loc.created_at_turn_id]
            if not base_locations:
                base_locations = orig.locations
            base_edges = [edge for edge in payload.edges if not edge.created_at_turn_id]
            sorted_containers = sorted(payload.containers, key=lambda c: c.depth, reverse=True)

            char_default_locs = conn.execute(
                """
                SELECT id, character_scope, default_starting_location_id
                FROM characters
                WHERE world_id = ? AND origin_campaign_id IS NULL AND pending_deletion = 0 AND default_starting_location_id IS NOT NULL
                """,
                (world_id,),
            ).fetchall()
            char_default_routines = conn.execute(
                """
                SELECT id, character_scope, default_routine_json
                FROM characters
                WHERE world_id = ? AND origin_campaign_id IS NULL AND pending_deletion = 0 AND default_routine_json IS NOT NULL
                """,
                (world_id,),
            ).fetchall()

            target_world_id, reuse_ids, campaigns_using, valid_image_media_ids = (
                self._prepare_world_update_target_conn(
                    conn,
                    world_id=world_id,
                    orig=orig,
                    payload=payload,
                    base_locations=base_locations,
                    base_edges=base_edges,
                    owner_id=owner_id,
                    now=now,
                )
            )
            loc_id_map, cont_id_map = self._replace_world_containers_and_locations_conn(
                conn,
                target_world_id=target_world_id,
                sorted_containers=sorted_containers,
                base_locations=base_locations,
                valid_image_media_ids=valid_image_media_ids,
                reuse_ids=reuse_ids,
                now=now,
            )
            valid_edge_pairs = self._replace_world_edges_and_repoint_chars_conn(
                conn,
                source_world_id=world_id,
                target_world_id=target_world_id,
                base_edges=base_edges,
                loc_id_map=loc_id_map,
                reuse_ids=reuse_ids,
                char_default_locs=char_default_locs,
                char_default_routines=char_default_routines,
            )

            existing_taken_lore_ids = {r["id"] for r in conn.execute("SELECT id FROM lore_nodes").fetchall()}
            artifact_id_map, valid_new_artifact_ids = self._replace_world_level_lore_and_remap_items_conn(
                conn,
                target_world_id=target_world_id,
                payload=payload,
                campaigns_using=campaigns_using,
                existing_taken_lore_ids=existing_taken_lore_ids,
                existing_lore_blobs=existing_lore_blobs,
                lore_embeddings=lore_embeddings,
                precomputed_embeddings=precomputed_embeddings,
                loc_id_map=loc_id_map,
                valid_edge_pairs=valid_edge_pairs,
            )
            self._replace_location_lore_conn(
                conn,
                target_world_id=target_world_id,
                base_locations=base_locations,
                loc_id_map=loc_id_map,
                reuse_ids=reuse_ids,
                campaigns_using=campaigns_using,
                artifact_id_map=artifact_id_map,
                valid_new_artifact_ids=valid_new_artifact_ids,
                existing_taken_lore_ids=existing_taken_lore_ids,
                existing_lore_blobs=existing_lore_blobs,
                precomputed_embeddings=precomputed_embeddings,
                valid_edge_pairs=valid_edge_pairs,
            )
            self._replace_container_lore_conn(
                conn,
                target_world_id=target_world_id,
                sorted_containers=sorted_containers,
                cont_id_map=cont_id_map,
                reuse_ids=reuse_ids,
                existing_taken_lore_ids=existing_taken_lore_ids,
                existing_lore_blobs=existing_lore_blobs,
                precomputed_embeddings=precomputed_embeddings,
            )
            conn.commit()
            if out_maps is not None:
                out_maps["loc_id_map"] = loc_id_map
                out_maps["valid_edge_pairs"] = valid_edge_pairs
                out_maps["artifact_id_map"] = artifact_id_map
                out_maps["valid_new_artifact_ids"] = valid_new_artifact_ids
        finally:
            conn.close()

        return self.get_world(target_world_id, base_only=True)

    async def aupdate_world(
        self,
        world_id: str,
        payload: WorldUpdatePayload,
        owner_id: str | None = None,
    ) -> WorldRecord:
        """Asynchronously pre-compute embeddings strictly for uncached world, location, and container lore."""
        # Validate world existence & ownership first before incurring embedding I/O
        orig = self.get_world(world_id, base_only=True, owner_id=owner_id)
        conn = self._connect()
        try:
            existing_blobs = self._load_existing_world_lore_blobs_conn(conn, world_id)
        finally:
            conn.close()

        items_to_embed: list[tuple[tuple[str, str, str], str]] = []
        for lore in payload.lore_nodes:
            w_ev_ts = lore.event_timestamp if lore.category == "history" else None
            vec_title, vec_keywords = format_lore_vector_fields(
                "world", "", lore.title, lore.category, w_ev_ts, lore.entity_tags
            )
            tags_json = json.dumps(vec_keywords)
            items_to_embed.append(
                (
                    (vec_title, lore.content, tags_json),
                    combine_entry_text(vec_title, lore.content, vec_keywords),
                )
            )

        base_locations = [loc for loc in payload.locations if not loc.created_at_turn_id]
        if not base_locations:
            base_locations = orig.locations
        for loc in base_locations:
            for loc_lore in loc.lore_nodes:
                if loc_lore.category == "secret":
                    continue
                l_ev_ts = loc_lore.event_timestamp if loc_lore.category == "history" else None
                vec_title, vec_keywords = format_lore_vector_fields(
                    "location", loc.name, loc_lore.title, loc_lore.category, l_ev_ts, loc_lore.entity_tags
                )
                vec_kw_json = json.dumps(vec_keywords)
                items_to_embed.append(
                    (
                        (vec_title, loc_lore.content, vec_kw_json),
                        combine_entry_text(vec_title, loc_lore.content, vec_keywords),
                    )
                )

        for cont in payload.containers:
            if cont.depth != 1:
                continue
            for cont_lore in cont.lore_nodes:
                if cont_lore.category == "secret":
                    continue
                c_ev_ts = cont_lore.event_timestamp if cont_lore.category == "history" else None
                vec_title, vec_keywords = format_lore_vector_fields(
                    "container", cont.name, cont_lore.title, cont_lore.category, c_ev_ts, cont_lore.entity_tags
                )
                vec_kw_json = json.dumps(vec_keywords)
                items_to_embed.append(
                    (
                        (vec_title, cont_lore.content, vec_kw_json),
                        combine_entry_text(vec_title, cont_lore.content, vec_keywords),
                    )
                )

        precomputed = await _compute_missing_embeddings(items_to_embed, existing_blobs)
        return self.update_world(
            world_id,
            payload,
            owner_id=owner_id,
            precomputed_embeddings=precomputed,
        )

    def mark_world_pending_deletion(
        self, world_id: str, owner_id: str | None = None
    ) -> dict[str, int | str | bool]:
        """Soft-delete a world by marking pending_deletion = 1 and counting campaigns using it."""
        conn = self._connect()
        try:
            if owner_id is not None:
                row = conn.execute(
                    "SELECT id FROM worlds WHERE id = ? AND owner_id = ?",
                    (world_id, owner_id),
                ).fetchone()
            else:
                row = conn.execute("SELECT id FROM worlds WHERE id = ?", (world_id,)).fetchone()
            if not row:
                raise KeyError(f"World '{world_id}' not found")

            conn.execute("UPDATE worlds SET pending_deletion = 1 WHERE id = ?", (world_id,))
            mark_world_cast_pending_deletion_conn(conn, world_id)
            usage_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM campaigns WHERE world_id = ?",
                (world_id,),
            ).fetchone()
            campaigns_using = int(usage_row["cnt"]) if usage_row else 0
            conn.commit()
        finally:
            conn.close()

        return {
            "world_id": world_id,
            "pending_deletion": True,
            "campaigns_using": campaigns_using,
        }

    def prune_pending_deletion_worlds(self) -> list[str]:
        """Hard-delete worlds marked pending_deletion = 1 that are no longer referenced by any campaign."""
        conn = self._connect()
        pruned_ids: list[str] = []
        try:
            rows = conn.execute(
                """
                SELECT w.id
                FROM worlds w
                WHERE w.pending_deletion = 1
                  AND NOT EXISTS (
                      SELECT 1 FROM campaigns camp WHERE camp.world_id = w.id
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM characters c
                      WHERE c.world_id = w.id
                        AND c.character_scope = 'world_bundled'
                        AND (
                            EXISTS (SELECT 1 FROM campaign_characters cc WHERE cc.character_id = c.id)
                            OR EXISTS (SELECT 1 FROM campaigns c2 WHERE c2.character_id = c.id)
                            OR EXISTS (SELECT 1 FROM character_states cs WHERE cs.character_id = c.id)
                        )
                  )
                """
            ).fetchall()

            for r in rows:
                w_id = r["id"]
                # Delete world, location & container lore vectors; preserve character backstory shards by detaching world_id
                conn.execute(
                    "DELETE FROM vector_entries WHERE world_id = ? AND source_type IN ('lore', 'location_lore', 'container_lore')",
                    (w_id,),
                )
                conn.execute(
                    "UPDATE vector_entries SET world_id = NULL WHERE world_id = ? AND source_type = 'character_shard'",
                    (w_id,),
                )
                prune_unreferenced_world_bundled_cast_conn(conn, self, w_id)
                conn.execute("DELETE FROM worlds WHERE id = ?", (w_id,))
                pruned_ids.append(w_id)

            orphan_media_rows = []
            if pruned_ids:
                orphan_media_rows = self.gc_unreferenced_world_assets(conn)
                conn.commit()
        finally:
            conn.close()

        for mr in orphan_media_rows:
            self._unlink_asset_file(mr)

        return pruned_ids
