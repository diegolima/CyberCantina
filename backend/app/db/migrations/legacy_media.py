"""Legacy media_assets unification and theme-scope CHECK migrations."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import sqlite3
import uuid

from app.db.migrations.registry import MigrationContext
from app.db.repos.base import utc_now_iso
from app.security.media_path import (
    PathTraversalError,
    safe_resolve_asset_file_path,
    safe_resolve_media_file_path,
    safe_resolve_persona_media_file_path,
    safe_resolve_world_media_file_path,
)

_CHAR_URL_RE = re.compile(
    r"^/api/media/characters/([a-zA-Z0-9_-]+)/(portraits|gallery)/([a-zA-Z0-9_.-]+)$"
)
_PERSONA_URL_RE = re.compile(
    r"^/api/media/personas/([a-zA-Z0-9_-]+)/(portraits|gallery)/([a-zA-Z0-9_.-]+)$"
)

_WORLD_MEDIA_FK_REBUILDS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    (
        "world_media_links",
        """
        CREATE TABLE world_media_links_migrated (
            world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
            media_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
            sort_order INTEGER NOT NULL DEFAULT 0,
            label_override TEXT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (world_id, media_id)
        )
        """,
        "world_id, media_id, sort_order, label_override, created_at",
        (
            "CREATE INDEX IF NOT EXISTS idx_world_media_links_media ON world_media_links(media_id)",
        ),
    ),
    (
        "location_containers",
        """
        CREATE TABLE location_containers_migrated (
            id TEXT PRIMARY KEY,
            world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
            created_at_turn_id TEXT NULL,
            parent_container_id TEXT NULL REFERENCES location_containers(id) ON DELETE CASCADE,
            depth INTEGER NOT NULL CHECK (depth BETWEEN 1 AND 4),
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            environmental_tags_json TEXT NOT NULL DEFAULT '[]',
            ui_x REAL NULL,
            ui_y REAL NULL,
            ghost_coords_json TEXT NOT NULL DEFAULT '{}',
            icon TEXT NULL,
            image_media_id TEXT NULL REFERENCES media_assets(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL
        )
        """,
        "id, world_id, created_at_turn_id, parent_container_id, depth, name, description, "
        "environmental_tags_json, ui_x, ui_y, ghost_coords_json, icon, image_media_id, created_at",
        (
            "CREATE INDEX IF NOT EXISTS idx_location_containers_world ON location_containers(world_id)",
            "CREATE INDEX IF NOT EXISTS idx_location_containers_parent ON location_containers(parent_container_id)",
        ),
    ),
    (
        "location_nodes",
        """
        CREATE TABLE location_nodes_migrated (
            id TEXT PRIMARY KEY,
            world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
            created_at_turn_id TEXT NULL,
            superseded_at_turn_id TEXT NULL,
            container_id TEXT NULL REFERENCES location_containers(id) ON DELETE SET NULL,
            is_entry_exit INTEGER NOT NULL DEFAULT 0,
            name TEXT NOT NULL,
            summary TEXT NOT NULL,
            description TEXT NOT NULL,
            environmental_tags_json TEXT NOT NULL DEFAULT '[]',
            is_starting_location INTEGER NOT NULL DEFAULT 0,
            is_character_starting_location INTEGER NOT NULL DEFAULT 0,
            is_hub INTEGER NOT NULL DEFAULT 0,
            starting_message TEXT NOT NULL DEFAULT '',
            ui_x REAL NULL,
            ui_y REAL NULL,
            icon TEXT NULL,
            image_media_id TEXT NULL REFERENCES media_assets(id) ON DELETE SET NULL,
            anchor_location_id TEXT NULL
        )
        """,
        "id, world_id, created_at_turn_id, superseded_at_turn_id, container_id, is_entry_exit, "
        "name, summary, description, environmental_tags_json, is_starting_location, "
        "is_character_starting_location, is_hub, starting_message, ui_x, ui_y, icon, "
        "image_media_id, anchor_location_id",
        (
            "CREATE INDEX IF NOT EXISTS idx_location_nodes_world ON location_nodes(world_id)",
            "CREATE INDEX IF NOT EXISTS idx_location_nodes_container ON location_nodes(world_id, container_id)",
        ),
    ),
)


def _migrate_legacy_world_media_table(conn: sqlite3.Connection, media_dir: Path) -> None:
    has_world_media = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='world_media'"
    ).fetchone()
    if not has_world_media:
        return

    wm_cols = {r["name"] for r in conn.execute("PRAGMA table_info(world_media)").fetchall()}
    is_pub_expr = "is_public" if "is_public" in wm_cols else "0"
    seed_expr = "seed_key" if "seed_key" in wm_cols else "NULL"
    wm_rows = conn.execute(
        f"""
        SELECT id, owner_id, media_type, filename, label, mime_type, byte_size,
               {is_pub_expr} AS is_public, {seed_expr} AS seed_key, created_at
        FROM world_media
        """
    ).fetchall()

    world_media_sources_to_unlink: list[tuple[Path, Path]] = []
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        conn.execute("BEGIN IMMEDIATE;")
        for r in wm_rows:
            m_type = str(r["media_type"] or "image")
            fname = str(r["filename"])
            is_pub = int(r["is_public"] or 0)
            byte_sz = int(r["byte_size"] or 0)
            if not is_pub:
                cat = "audio" if m_type == "audio" else "images"
                try:
                    src = safe_resolve_world_media_file_path(media_dir, cat, fname)
                    dst = safe_resolve_asset_file_path(media_dir, cat, fname)
                    if src.is_file() and not dst.is_file():
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dst)
                    if dst.is_file():
                        byte_sz = dst.stat().st_size
                        if src.is_file() and src != dst:
                            world_media_sources_to_unlink.append((src, dst))
                except (PathTraversalError, ValueError, OSError):
                    pass

            conn.execute(
                """
                INSERT OR IGNORE INTO media_assets (
                    id, owner_id, entity_scope, media_type, role, filename, label,
                    mime_type, byte_size, is_public, seed_key, parent_image_id,
                    duration_ms, width, height, created_at
                )
                VALUES (?, ?, 'world', ?, 'world_scene', ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, NULL, ?)
                """,
                (
                    r["id"],
                    r["owner_id"],
                    m_type,
                    fname,
                    r["label"] or "",
                    r["mime_type"] or "image/webp",
                    byte_sz,
                    is_pub,
                    r["seed_key"],
                    r["created_at"] or utc_now_iso(),
                ),
            )

        for tbl_name, create_sql, copy_cols, index_sqls in _WORLD_MEDIA_FK_REBUILDS:
            ddl_row = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                (tbl_name,),
            ).fetchone()
            if ddl_row and "world_media" in (ddl_row["sql"] or ""):
                mig_tbl = f"{tbl_name}_migrated"
                conn.execute(f"DROP TABLE IF EXISTS {mig_tbl}")
                conn.execute(create_sql)
                conn.execute(
                    f"INSERT INTO {mig_tbl} ({copy_cols}) SELECT {copy_cols} FROM {tbl_name}"
                )
                conn.execute(f"DROP TABLE {tbl_name}")
                conn.execute(f"ALTER TABLE {mig_tbl} RENAME TO {tbl_name}")
                for idx_sql in index_sqls:
                    conn.execute(idx_sql)

        conn.execute("DROP TABLE IF EXISTS world_media")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")

    for src, dst in world_media_sources_to_unlink:
        try:
            if src.is_file() and src != dst:
                src.unlink(missing_ok=True)
        except OSError:
            pass


def _ensure_post_media_location_column(conn: sqlite3.Connection) -> None:
    post_loc_cols = {
        r["name"] for r in conn.execute("PRAGMA table_info(location_nodes)").fetchall()
    }
    if "is_character_starting_location" not in post_loc_cols:
        conn.execute(
            "ALTER TABLE location_nodes ADD COLUMN is_character_starting_location INTEGER NOT NULL DEFAULT 0"
        )
        conn.commit()


class _LegacyMediaUrlMigrator:
    """Copy legacy private character/persona files into media_assets and rewrite URLs."""

    def __init__(self, conn: sqlite3.Connection, media_dir: Path) -> None:
        self.conn = conn
        self.media_dir = media_dir
        self.migrated_cache: dict[tuple[str, str, str, str], str] = {}
        self.sources_to_unlink: list[tuple[Path, Path]] = []
        self.now = utc_now_iso()

    def migrate_file(
        self,
        *,
        scope: str,
        owner_id: str | None,
        entity_id: str,
        cat: str,
        fname: str,
        preferred_id: str | None = None,
    ) -> str | None:
        cache_key = (scope, entity_id, cat, fname)
        if cache_key in self.migrated_cache:
            return self.migrated_cache[cache_key]
        try:
            if scope == "character":
                src = safe_resolve_media_file_path(self.media_dir, entity_id, cat, fname)
            else:
                src = safe_resolve_persona_media_file_path(self.media_dir, entity_id, cat, fname)
        except (PathTraversalError, ValueError):
            return None
        if not src.is_file():
            return None

        stem_id = preferred_id or Path(fname).stem
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", stem_id):
            stem_id = f"{'por' if cat == 'portraits' else 'img'}_{uuid.uuid4().hex[:10]}"
        existing = self.conn.execute(
            "SELECT id FROM media_assets WHERE id = ?", (stem_id,)
        ).fetchone()
        asset_id = (
            f"{'por' if cat == 'portraits' else 'img'}_{uuid.uuid4().hex[:10]}"
            if existing
            else stem_id
        )
        dst_fname = f"{asset_id}.webp"
        dst = safe_resolve_asset_file_path(self.media_dir, "images", dst_fname)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        self.sources_to_unlink.append((src, dst))
        byte_sz = dst.stat().st_size
        role = "portrait" if cat == "portraits" else "album"
        self.conn.execute(
            """
            INSERT INTO media_assets (
                id, owner_id, entity_scope, media_type, role, filename, label,
                mime_type, byte_size, is_public, seed_key, parent_image_id,
                duration_ms, width, height, created_at
            )
            VALUES (?, ?, ?, 'image', ?, ?, '', 'image/webp', ?, 0, NULL, NULL, NULL, NULL, NULL, ?)
            """,
            (asset_id, owner_id, scope, role, dst_fname, byte_sz, self.now),
        )
        new_url = f"/api/media/assets/{asset_id}"
        self.migrated_cache[cache_key] = new_url
        return new_url

    def _rewrite_gallery_list(
        self,
        gallery: object,
        *,
        pattern: re.Pattern[str],
        scope: str,
        owner_id: str | None,
    ) -> bool:
        if not isinstance(gallery, list):
            return False
        changed = False
        for item in gallery:
            if not isinstance(item, dict):
                continue
            m = pattern.fullmatch(str(item.get("url") or "").strip())
            if not m:
                continue
            new_u = self.migrate_file(
                scope=scope,
                owner_id=owner_id,
                entity_id=m.group(1),
                cat=m.group(2),
                fname=m.group(3),
                preferred_id=str(item.get("id") or "") or None,
            )
            if new_u:
                item["url"] = new_u
                item["id"] = new_u.rsplit("/", 1)[-1]
                changed = True
        return changed

    def migrate_characters(self) -> None:
        for cr in self.conn.execute(
            "SELECT id, owner_id, portraits_json, gallery_json FROM characters"
        ).fetchall():
            changed = False
            p_map = json.loads(cr["portraits_json"] or "{}")
            if isinstance(p_map, dict):
                for emo, raw_u in list(p_map.items()):
                    m = _CHAR_URL_RE.fullmatch(str(raw_u or "").strip())
                    if m:
                        new_u = self.migrate_file(
                            scope="character",
                            owner_id=cr["owner_id"],
                            entity_id=m.group(1),
                            cat=m.group(2),
                            fname=m.group(3),
                        )
                        if new_u:
                            p_map[emo] = new_u
                            changed = True
            g_list = json.loads(cr["gallery_json"] or "[]")
            if self._rewrite_gallery_list(
                g_list, pattern=_CHAR_URL_RE, scope="character", owner_id=cr["owner_id"]
            ):
                changed = True
            if changed:
                self.conn.execute(
                    "UPDATE characters SET portraits_json = ?, gallery_json = ? WHERE id = ?",
                    (json.dumps(p_map), json.dumps(g_list), cr["id"]),
                )

    def migrate_personas_and_snapshots(self) -> None:
        for pr in self.conn.execute(
            "SELECT id, owner_id, portrait_url, gallery_json FROM personas"
        ).fetchall():
            changed = False
            p_url = pr["portrait_url"]
            m_p = _PERSONA_URL_RE.fullmatch(str(p_url or "").strip())
            if m_p:
                new_u = self.migrate_file(
                    scope="persona",
                    owner_id=pr["owner_id"],
                    entity_id=m_p.group(1),
                    cat=m_p.group(2),
                    fname=m_p.group(3),
                )
                if new_u:
                    p_url = new_u
                    changed = True
            g_list = json.loads(pr["gallery_json"] or "[]")
            if self._rewrite_gallery_list(
                g_list, pattern=_PERSONA_URL_RE, scope="persona", owner_id=pr["owner_id"]
            ):
                changed = True
            if changed:
                self.conn.execute(
                    "UPDATE personas SET portrait_url = ?, gallery_json = ? WHERE id = ?",
                    (p_url, json.dumps(g_list), pr["id"]),
                )

        for camp_r in self.conn.execute(
            "SELECT id, owner_id, persona_snapshot_json FROM campaigns WHERE persona_snapshot_json IS NOT NULL"
        ).fetchall():
            try:
                snap = json.loads(camp_r["persona_snapshot_json"])
            except Exception:
                continue
            if not isinstance(snap, dict):
                continue
            changed = False
            m_p = _PERSONA_URL_RE.fullmatch(str(snap.get("portrait_url") or "").strip())
            if m_p:
                new_u = self.migrate_file(
                    scope="persona",
                    owner_id=camp_r["owner_id"],
                    entity_id=m_p.group(1),
                    cat=m_p.group(2),
                    fname=m_p.group(3),
                )
                if new_u:
                    snap["portrait_url"] = new_u
                    changed = True
            if self._rewrite_gallery_list(
                snap.get("gallery"),
                pattern=_PERSONA_URL_RE,
                scope="persona",
                owner_id=camp_r["owner_id"],
            ):
                changed = True
            if changed:
                self.conn.execute(
                    "UPDATE campaigns SET persona_snapshot_json = ? WHERE id = ?",
                    (json.dumps(snap), camp_r["id"]),
                )


def migrate_to_unified_media_assets(ctx: MigrationContext) -> None:
    """Idempotently migrate legacy world_media and per-entity character/persona media into media_assets."""
    _migrate_legacy_world_media_table(ctx.conn, ctx.media_dir)
    _ensure_post_media_location_column(ctx.conn)
    migrator = _LegacyMediaUrlMigrator(ctx.conn, ctx.media_dir)
    migrator.migrate_characters()
    migrator.migrate_personas_and_snapshots()
    ctx.conn.commit()
    for src, dst in migrator.sources_to_unlink:
        try:
            if src.is_file() and src != dst:
                src.unlink(missing_ok=True)
        except OSError:
            pass


def migrate_media_assets_theme_scope(conn: sqlite3.Connection) -> None:
    """Idempotently rebuild media_assets when CHECK constraints lack 'theme' / 'theme_bg'."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='media_assets'"
    ).fetchone()
    if not row:
        return
    ddl_sql = str(row["sql"] or "")
    if "'theme'" in ddl_sql and "'theme_bg'" in ddl_sql:
        return

    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        conn.execute("BEGIN IMMEDIATE;")
        conn.execute("DROP TABLE IF EXISTS media_assets_migrated;")
        conn.execute(
            """
            CREATE TABLE media_assets_migrated (
                id TEXT PRIMARY KEY,
                owner_id TEXT NULL REFERENCES users(id) ON DELETE CASCADE,
                entity_scope TEXT NOT NULL CHECK (entity_scope IN ('character', 'persona', 'world', 'theme')),
                media_type TEXT NOT NULL CHECK (media_type IN ('image', 'video', 'audio')),
                role TEXT NOT NULL CHECK (role IN ('portrait', 'album', 'world_scene', 'linked_video', 'theme_bg')),
                filename TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                mime_type TEXT NOT NULL,
                byte_size INTEGER NOT NULL DEFAULT 0,
                is_public INTEGER NOT NULL DEFAULT 0,
                seed_key TEXT NULL,
                parent_image_id TEXT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
                duration_ms INTEGER NULL,
                width INTEGER NULL,
                height INTEGER NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO media_assets_migrated (
                id, owner_id, entity_scope, media_type, role, filename, label,
                mime_type, byte_size, is_public, seed_key, parent_image_id,
                duration_ms, width, height, created_at
            )
            SELECT
                id, owner_id, entity_scope, media_type, role, filename, label,
                mime_type, byte_size, is_public, seed_key, parent_image_id,
                duration_ms, width, height, created_at
            FROM media_assets
            """
        )
        conn.execute("DROP TABLE media_assets;")
        conn.execute("ALTER TABLE media_assets_migrated RENAME TO media_assets;")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_media_assets_owner ON media_assets(owner_id)"
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_media_assets_parent_image
                ON media_assets(parent_image_id)
                WHERE parent_image_id IS NOT NULL
            """
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")

    fk_violations = conn.execute("PRAGMA foreign_key_check").fetchall()
    if fk_violations:
        raise RuntimeError("Foreign key check failed after media_assets migration.")
