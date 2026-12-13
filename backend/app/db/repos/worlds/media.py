"""World media attachment CRUD, hydration, ownership, and delete-impact queries."""

from __future__ import annotations

import sqlite3
from typing import Any

from app.db.repos.worlds.read import _worlds_now_iso
from app.db.repos.worlds.cast_lifecycle import count_active_bundled_cast_conn
from app.schemas.world import WorldMediaItem, WorldRecord, WorldUpdatePayload


class WorldsMediaMixin:
    """World media attachment linking, ordering, hydration, and cleanup helpers."""

    def _resolve_world_media_items(
        self, conn: sqlite3.Connection, world_id: str
    ) -> list[WorldMediaItem]:
        """Return ordered WorldMediaItems linked to world_id whose files exist on disk (with linked videos)."""
        rows = conn.execute(
            """
            SELECT ma.*,
                   COALESCE(NULLIF(wml.label_override, ''), ma.label) AS effective_label,
                   wml.sort_order
            FROM world_media_links wml
            JOIN media_assets ma ON ma.id = wml.media_id
            WHERE wml.world_id = ? AND ma.media_type != 'video'
            ORDER BY wml.sort_order ASC, ma.created_at ASC
            """,
            (world_id,),
        ).fetchall()
        valid_rows = [r for r in rows if self._asset_file_exists(r)]
        videos_by_parent = self.get_linked_videos_map(
            conn, [str(r["id"]) for r in valid_rows]
        )
        items: list[WorldMediaItem] = []
        for r in valid_rows:
            m_type = str(r["media_type"])
            vid = videos_by_parent.get(str(r["id"]))
            items.append(
                WorldMediaItem(
                    id=r["id"],
                    media_type=m_type,
                    url=self.build_public_or_asset_url(r),
                    label=r["effective_label"] or "",
                    mime_type=r["mime_type"] or "image/webp",
                    byte_size=int(r["byte_size"] or 0),
                    sort_order=int(r["sort_order"] or 0),
                    is_public=bool(r["is_public"]) if "is_public" in r.keys() else False,
                    created_at=r["created_at"] or "",
                    video_asset_id=vid["id"] if vid else None,
                    video_url=f"/api/media/assets/{vid['id']}" if vid else None,
                    video_mime_type=vid["mime_type"] if vid else None,
                    video_byte_size=int(vid["byte_size"] or 0) if vid else None,
                )
            )
        return items

    @staticmethod
    def _hydrate_entities_media(
        entities: list[Any],
        media_by_id: dict[str, WorldMediaItem],
    ) -> None:
        """Populate image_url/image_label/video_url/video_mime_type on containers or locations."""
        for ent in entities:
            mid = getattr(ent, "image_media_id", None)
            if not mid:
                ent.image_url = None
                ent.image_label = None
                ent.video_url = None
                ent.video_mime_type = None
                continue
            item = media_by_id.get(mid)
            if item is None or item.media_type != "image":
                ent.image_media_id = None
                ent.image_url = None
                ent.image_label = None
                ent.video_url = None
                ent.video_mime_type = None
                continue
            ent.image_url = item.url
            ent.image_label = item.label
            ent.video_url = item.video_url
            ent.video_mime_type = item.video_mime_type

    def _ensure_writable_world_id(
        self, world_id: str, owner_id: str | None = None
    ) -> str:
        """Return world_id if unused by campaigns, or CoW-fork first so running campaigns stay isolated."""
        orig = self.get_world(world_id, base_only=True, owner_id=owner_id)
        conn = self._connect()
        try:
            usage_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM campaigns WHERE world_id = ?",
                (world_id,),
            ).fetchone()
            campaigns_using = int(usage_row["cnt"]) if usage_row else 0
        finally:
            conn.close()
        if campaigns_using == 0:
            return world_id
        forked = self.update_world(
            world_id,
            WorldUpdatePayload(
                name=orig.name,
                global_rules=orig.global_rules,
                containers=orig.containers,
                locations=orig.locations,
                edges=orig.edges,
                lore_nodes=orig.lore_nodes,
                unsupported_fields=orig.unsupported_fields,
            ),
            owner_id=owner_id,
        )
        return forked.id

    def list_user_world_media_files(self, user_id: str) -> list[tuple[str, str]]:
        """Return deduplicated (category_dir, filename) pairs for private world media owned by user_id."""
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT media_type, filename FROM media_assets WHERE owner_id = ? AND entity_scope = 'world' AND is_public = 0",
                (user_id,),
            ).fetchall()
            return [
                ("videos" if r["media_type"] == "video" else ("audio" if r["media_type"] == "audio" else "images"), r["filename"])
                for r in rows
            ]
        finally:
            conn.close()

    def list_active_world_media_filenames(self, category: str = "images") -> set[str]:
        """Return all persisted world media filenames for the given category directory."""
        m_type = "video" if category == "videos" else ("audio" if category == "audio" else "image")
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT filename FROM media_assets WHERE entity_scope = 'world' AND media_type = ?",
                (m_type,),
            ).fetchall()
            return {r["filename"] for r in rows}
        finally:
            conn.close()

    def user_can_access_world_media(
        self, user_id: str, category: str, filename: str
    ) -> bool:
        """Return True if the world media asset is public, owned by user_id, or linked to user_id's world/campaign."""
        m_type = "video" if category == "videos" else ("audio" if category == "audio" else "image")
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT 1
                FROM media_assets ma
                WHERE ma.media_type = ? AND ma.filename = ? AND ma.is_public = 1
                UNION
                SELECT 1
                FROM media_assets ma
                WHERE ma.media_type = ? AND ma.filename = ? AND ma.owner_id = ?
                UNION
                SELECT 1
                FROM media_assets ma
                JOIN world_media_links wml ON wml.media_id = COALESCE(ma.parent_image_id, ma.id)
                JOIN worlds w ON w.id = wml.world_id
                WHERE ma.media_type = ? AND ma.filename = ? AND w.owner_id = ?
                UNION
                SELECT 1
                FROM media_assets ma
                JOIN world_media_links wml ON wml.media_id = COALESCE(ma.parent_image_id, ma.id)
                JOIN campaigns c ON c.world_id = wml.world_id
                WHERE ma.media_type = ? AND ma.filename = ? AND c.owner_id = ?
                LIMIT 1
                """,
                (
                    m_type, filename,
                    m_type, filename, user_id,
                    m_type, filename, user_id,
                    m_type, filename, user_id,
                ),
            ).fetchone()
            return row is not None
        finally:
            conn.close()

    def add_world_media(
        self,
        world_id: str,
        *,
        media_id: str,
        filename: str,
        label: str,
        mime_type: str,
        byte_size: int,
        media_type: str = "image",
        owner_id: str | None = None,
    ) -> WorldRecord:
        """Attach a newly uploaded world media asset to world_id (CoW-forking if campaigns exist)."""
        target_world_id = self._ensure_writable_world_id(world_id, owner_id=owner_id)
        now = _worlds_now_iso()
        clean_label = label.strip()
        conn = self._connect()
        try:
            w_row = conn.execute(
                "SELECT owner_id FROM worlds WHERE id = ?",
                (target_world_id,),
            ).fetchone()
            eff_owner_id = w_row["owner_id"] if w_row else owner_id
            max_sort_row = conn.execute(
                "SELECT COALESCE(MAX(sort_order), -1) AS max_s FROM world_media_links WHERE world_id = ?",
                (target_world_id,),
            ).fetchone()
            next_sort = int(max_sort_row["max_s"]) + 1 if max_sort_row else 0
            conn.execute(
                """
                INSERT INTO media_assets (
                    id, owner_id, entity_scope, media_type, role, filename, label,
                    mime_type, byte_size, is_public, seed_key, parent_image_id, created_at
                )
                VALUES (?, ?, 'world', ?, 'world_scene', ?, ?, ?, ?, 0, NULL, NULL, ?)
                """,
                (
                    media_id,
                    eff_owner_id,
                    media_type,
                    filename,
                    clean_label,
                    mime_type,
                    int(byte_size),
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO world_media_links (world_id, media_id, sort_order, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (target_world_id, media_id, next_sort, now),
            )
            conn.execute(
                "UPDATE worlds SET seed_modified = 1 WHERE id = ? AND seed_key IS NOT NULL",
                (target_world_id,),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_world(target_world_id, base_only=True, owner_id=owner_id)

    def link_existing_world_media_asset(
        self,
        world_id: str,
        media_id: str,
        owner_id: str | None = None,
    ) -> WorldRecord:
        """Link an already-registered media_assets row to world_id (CoW-forking if campaigns exist)."""
        target_world_id = self._ensure_writable_world_id(world_id, owner_id=owner_id)
        now = _worlds_now_iso()
        conn = self._connect()
        try:
            max_sort_row = conn.execute(
                "SELECT COALESCE(MAX(sort_order), -1) AS max_s FROM world_media_links WHERE world_id = ?",
                (target_world_id,),
            ).fetchone()
            next_sort = int(max_sort_row["max_s"]) + 1 if max_sort_row else 0
            conn.execute(
                """
                INSERT OR IGNORE INTO world_media_links (world_id, media_id, sort_order, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (target_world_id, media_id, next_sort, now),
            )
            conn.execute(
                "UPDATE worlds SET seed_modified = 1 WHERE id = ? AND seed_key IS NOT NULL",
                (target_world_id,),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_world(target_world_id, base_only=True, owner_id=owner_id)

    def update_world_media_label(
        self,
        world_id: str,
        media_id: str,
        label: str,
        owner_id: str | None = None,
    ) -> WorldRecord:
        """Update a world media item's display label (CoW-forking if campaigns reference world_id)."""
        target_world_id = self._ensure_writable_world_id(world_id, owner_id=owner_id)
        conn = self._connect()
        try:
            link = conn.execute(
                """
                SELECT ma.is_public
                FROM world_media_links wml
                JOIN media_assets ma ON ma.id = wml.media_id
                WHERE wml.world_id = ? AND wml.media_id = ?
                """,
                (target_world_id, media_id),
            ).fetchone()
            if not link:
                raise KeyError(f"Media '{media_id}' not found on world '{target_world_id}'")
            clean_label = label.strip()
            if link["is_public"]:
                conn.execute(
                    "UPDATE world_media_links SET label_override = ? WHERE world_id = ? AND media_id = ?",
                    (clean_label, target_world_id, media_id),
                )
            else:
                conn.execute(
                    "UPDATE media_assets SET label = ? WHERE id = ?",
                    (clean_label, media_id),
                )
            conn.execute(
                "UPDATE worlds SET seed_modified = 1 WHERE id = ? AND seed_key IS NOT NULL",
                (target_world_id,),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_world(target_world_id, base_only=True, owner_id=owner_id)

    def reorder_world_media(
        self,
        world_id: str,
        ordered_media_ids: list[str],
        owner_id: str | None = None,
    ) -> WorldRecord:
        """Update sort_order of media items on world_id (CoW-forking if campaigns reference world_id)."""
        target_world_id = self._ensure_writable_world_id(world_id, owner_id=owner_id)
        conn = self._connect()
        try:
            existing_rows = conn.execute(
                """
                SELECT media_id
                FROM world_media_links
                WHERE world_id = ?
                ORDER BY sort_order ASC, created_at ASC
                """,
                (target_world_id,),
            ).fetchall()
            existing_ids = [r["media_id"] for r in existing_rows]
            existing_set = set(existing_ids)
            ordered_clean: list[str] = []
            seen: set[str] = set()
            for mid in ordered_media_ids:
                if mid in existing_set and mid not in seen:
                    seen.add(mid)
                    ordered_clean.append(mid)
            for mid in existing_ids:
                if mid not in seen:
                    seen.add(mid)
                    ordered_clean.append(mid)
            for idx, mid in enumerate(ordered_clean):
                conn.execute(
                    "UPDATE world_media_links SET sort_order = ? WHERE world_id = ? AND media_id = ?",
                    (idx, target_world_id, mid),
                )
            conn.execute(
                "UPDATE worlds SET seed_modified = 1 WHERE id = ? AND seed_key IS NOT NULL",
                (target_world_id,),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_world(target_world_id, base_only=True, owner_id=owner_id)

    def get_world_media_usage_summary(
        self,
        world_id: str,
        media_id: str,
        owner_id: str | None = None,
    ) -> dict[str, Any]:
        """Count owner-scoped active campaigns referencing media_id (plus public-asset & linked-video status)."""
        self.get_world(world_id, base_only=True, owner_id=owner_id)
        conn = self._connect()
        try:
            w_row = conn.execute(
                "SELECT owner_id FROM worlds WHERE id = ?",
                (world_id,),
            ).fetchone()
            effective_owner = w_row["owner_id"] if w_row else owner_id
            link = conn.execute(
                """
                SELECT ma.is_public
                FROM world_media_links wml
                JOIN media_assets ma ON ma.id = wml.media_id
                WHERE wml.world_id = ? AND wml.media_id = ?
                """,
                (world_id, media_id),
            ).fetchone()
            if not link:
                raise KeyError(f"Media '{media_id}' not found on world '{world_id}'")
            is_public = bool(link["is_public"])
            vid_row = conn.execute(
                "SELECT * FROM media_assets WHERE parent_image_id = ? AND media_type = 'video'",
                (media_id,),
            ).fetchone()
            has_linked_video = bool(vid_row and self._asset_file_exists(vid_row))
            video_byte_size = int(vid_row["byte_size"] or 0) if has_linked_video and vid_row else 0
            if is_public:
                if effective_owner is not None:
                    row = conn.execute(
                        "SELECT COUNT(*) AS cnt FROM campaigns WHERE world_id = ? AND owner_id = ?",
                        (world_id, effective_owner),
                    ).fetchone()
                else:
                    row = conn.execute(
                        "SELECT COUNT(*) AS cnt FROM campaigns WHERE world_id = ?",
                        (world_id,),
                    ).fetchone()
            elif effective_owner is not None:
                row = conn.execute(
                    """
                    SELECT COUNT(DISTINCT camp.id) AS cnt
                    FROM campaigns camp
                    JOIN world_media_links wml ON wml.world_id = camp.world_id
                    WHERE wml.media_id = ? AND camp.owner_id = ?
                    """,
                    (media_id, effective_owner),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT COUNT(DISTINCT camp.id) AS cnt
                    FROM campaigns camp
                    JOIN world_media_links wml ON wml.world_id = camp.world_id
                    WHERE wml.media_id = ?
                    """,
                    (media_id,),
                ).fetchone()
            campaigns_using = int(row["cnt"]) if row else 0
            return {
                "world_id": world_id,
                "media_id": media_id,
                "campaigns_using": campaigns_using,
                "is_public": is_public,
                "has_linked_video": has_linked_video,
                "video_byte_size": video_byte_size,
            }
        finally:
            conn.close()

    def get_world_delete_impact(
        self, world_id: str, owner_id: str | None = None
    ) -> dict[str, Any]:
        """Return direct campaign count and owner-scoped sibling CoW-fork campaigns sharing private media."""
        self.get_world(world_id, base_only=True, owner_id=owner_id)
        conn = self._connect()
        try:
            w_row = conn.execute(
                "SELECT owner_id FROM worlds WHERE id = ?",
                (world_id,),
            ).fetchone()
            effective_owner = w_row["owner_id"] if w_row else owner_id
            direct_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM campaigns WHERE world_id = ?",
                (world_id,),
            ).fetchone()
            if effective_owner is not None:
                sibling_row = conn.execute(
                    """
                    SELECT COUNT(DISTINCT camp.id) AS cnt
                    FROM campaigns camp
                    JOIN world_media_links wml_other ON wml_other.world_id = camp.world_id
                    JOIN world_media_links wml_self ON wml_self.media_id = wml_other.media_id
                    JOIN media_assets ma ON ma.id = wml_self.media_id
                    WHERE wml_self.world_id = ?
                      AND camp.world_id != ?
                      AND camp.owner_id = ?
                      AND ma.is_public = 0
                    """,
                    (world_id, world_id, effective_owner),
                ).fetchone()
            else:
                sibling_row = conn.execute(
                    """
                    SELECT COUNT(DISTINCT camp.id) AS cnt
                    FROM campaigns camp
                    JOIN world_media_links wml_other ON wml_other.world_id = camp.world_id
                    JOIN world_media_links wml_self ON wml_self.media_id = wml_other.media_id
                    JOIN media_assets ma ON ma.id = wml_self.media_id
                    WHERE wml_self.world_id = ?
                      AND camp.world_id != ?
                      AND ma.is_public = 0
                    """,
                    (world_id, world_id),
                ).fetchone()
            media_row = conn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM world_media_links wml
                JOIN media_assets ma ON ma.id = wml.media_id
                WHERE wml.world_id = ? AND ma.is_public = 0
                """,
                (world_id,),
            ).fetchone()
            bundled_cast_count = count_active_bundled_cast_conn(conn, world_id)
            return {
                "world_id": world_id,
                "campaigns_using": int(direct_row["cnt"]) if direct_row else 0,
                "sibling_campaigns_sharing_media": int(sibling_row["cnt"]) if sibling_row else 0,
                "media_count": int(media_row["cnt"]) if media_row else 0,
                "bundled_cast_count": bundled_cast_count,
            }
        finally:
            conn.close()

    def delete_world_media(
        self,
        world_id: str,
        media_id: str,
        owner_id: str | None = None,
    ) -> WorldRecord:
        """Detach public media (CoW-forking if campaigns exist) or hard-delete private world media (+ linked video) to reclaim quota."""
        self.get_world(world_id, base_only=True, owner_id=owner_id)
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT ma.*
                FROM world_media_links wml
                JOIN media_assets ma ON ma.id = wml.media_id
                WHERE wml.world_id = ? AND ma.id = ?
                """,
                (world_id, media_id),
            ).fetchone()
            if not row:
                raise KeyError(f"Media '{media_id}' not found on world '{world_id}'")
            is_public = bool(row["is_public"])
            deleted_rows: list[dict[str, Any]] = []
            if not is_public:
                deleted_rows.append(dict(row))
                for vr in conn.execute(
                    "SELECT * FROM media_assets WHERE parent_image_id = ?",
                    (media_id,),
                ).fetchall():
                    deleted_rows.append(dict(vr))
        finally:
            conn.close()

        if is_public:
            target_world_id = self._ensure_writable_world_id(world_id, owner_id=owner_id)
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE location_nodes SET image_media_id = NULL WHERE world_id = ? AND image_media_id = ?",
                    (target_world_id, media_id),
                )
                conn.execute(
                    "UPDATE location_containers SET image_media_id = NULL WHERE world_id = ? AND image_media_id = ?",
                    (target_world_id, media_id),
                )
                conn.execute(
                    "DELETE FROM world_media_links WHERE world_id = ? AND media_id = ?",
                    (target_world_id, media_id),
                )
                conn.execute(
                    "UPDATE worlds SET seed_modified = 1 WHERE id = ? AND seed_key IS NOT NULL",
                    (target_world_id,),
                )
                conn.commit()
            finally:
                conn.close()
            return self.get_world(target_world_id, base_only=True, owner_id=owner_id)

        conn = self._connect()
        try:
            conn.execute(
                "UPDATE location_nodes SET image_media_id = NULL WHERE image_media_id = ?",
                (media_id,),
            )
            conn.execute(
                "UPDATE location_containers SET image_media_id = NULL WHERE image_media_id = ?",
                (media_id,),
            )
            conn.execute("DELETE FROM media_assets WHERE id = ? AND is_public = 0", (media_id,))
            conn.execute(
                "UPDATE worlds SET seed_modified = 1 WHERE id = ? AND seed_key IS NOT NULL",
                (world_id,),
            )
            conn.commit()
        finally:
            conn.close()

        for dr in deleted_rows:
            self._unlink_asset_file(dr)

        return self.get_world(world_id, base_only=True, owner_id=owner_id)
