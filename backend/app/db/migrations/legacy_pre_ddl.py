"""Pre-DDL legacy schema upgrades required before executing schema.sql."""

from __future__ import annotations

import sqlite3

from app.db.migrations.legacy_lore import migrate_lore_schema_and_legacy_rows


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _ensure_pre_ddl_location_containers_and_nodes(conn: sqlite3.Connection) -> None:
    if _table_exists(conn, "worlds"):
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS location_containers (
                id TEXT PRIMARY KEY,
                world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
                created_at_turn_id TEXT NULL,
                parent_container_id TEXT NULL REFERENCES location_containers(id) ON DELETE CASCADE,
                depth INTEGER NOT NULL CHECK(depth BETWEEN 1 AND 4),
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                environmental_tags_json TEXT NOT NULL DEFAULT '[]',
                ui_x REAL NULL,
                ui_y REAL NULL,
                ghost_coords_json TEXT NOT NULL DEFAULT '{}',
                icon TEXT NULL,
                created_at TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.commit()

    if _table_exists(conn, "location_nodes"):
        existing_loc_cols = _table_columns(conn, "location_nodes")
        if "container_id" not in existing_loc_cols:
            conn.execute(
                "ALTER TABLE location_nodes ADD COLUMN container_id TEXT NULL "
                "REFERENCES location_containers(id) ON DELETE SET NULL"
            )
        if "is_entry_exit" not in existing_loc_cols:
            conn.execute(
                "ALTER TABLE location_nodes ADD COLUMN is_entry_exit INTEGER NOT NULL "
                "DEFAULT 0 CHECK(is_entry_exit IN (0, 1))"
            )
        conn.commit()


def _ensure_pre_ddl_vector_entries(conn: sqlite3.Connection) -> None:
    if not _table_exists(conn, "vector_entries"):
        return
    existing_vec_cols = _table_columns(conn, "vector_entries")
    for col_name, col_ddl in (
        ("location_id", "TEXT NULL"),
        ("container_id", "TEXT NULL"),
        ("embedding_fingerprint", "TEXT NULL"),
        ("emotional_weight", "REAL NULL"),
    ):
        if col_name not in existing_vec_cols:
            conn.execute(f"ALTER TABLE vector_entries ADD COLUMN {col_name} {col_ddl}")
            conn.commit()
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_vector_entries_campaign_source "
        "ON vector_entries(campaign_id, source_type)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_vector_entries_source_char "
        "ON vector_entries(source_type, character_id)"
    )
    conn.commit()


def _ensure_pre_ddl_campaigns_and_users(conn: sqlite3.Connection) -> None:
    if _table_exists(conn, "campaigns"):
        existing_camp_cols = _table_columns(conn, "campaigns")
        if "persona_id" not in existing_camp_cols:
            conn.execute(
                "ALTER TABLE campaigns ADD COLUMN persona_id TEXT NULL "
                "REFERENCES personas(id) ON DELETE SET NULL"
            )
        if "persona_snapshot_json" not in existing_camp_cols:
            conn.execute("ALTER TABLE campaigns ADD COLUMN persona_snapshot_json TEXT NULL")
        conn.commit()

    if not _table_exists(conn, "users"):
        return
    existing_user_cols = _table_columns(conn, "users")
    sessions_exists = _table_exists(conn, "user_sessions")
    if "last_login_at" not in existing_user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN last_login_at TEXT NULL")
        if sessions_exists:
            conn.execute(
                """
                UPDATE users
                SET last_login_at = (
                    SELECT MAX(s.created_at)
                    FROM user_sessions s
                    WHERE s.user_id = users.id
                )
                WHERE last_login_at IS NULL
                """
            )
    if "last_active_at" not in existing_user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN last_active_at TEXT NULL")
        if sessions_exists:
            session_cols = _table_columns(conn, "user_sessions")
            activity_col = (
                "last_active_at"
                if "last_active_at" in session_cols
                else ("last_seen_at" if "last_seen_at" in session_cols else "created_at")
            )
            conn.execute(
                f"""
                UPDATE users
                SET last_active_at = COALESCE(
                    (SELECT MAX(s.{activity_col}) FROM user_sessions s WHERE s.user_id = users.id),
                    created_at
                )
                WHERE last_active_at IS NULL
                """
            )
        else:
            conn.execute(
                "UPDATE users SET last_active_at = created_at WHERE last_active_at IS NULL"
            )
    if "active_theme_id" not in existing_user_cols:
        conn.execute(
            "ALTER TABLE users ADD COLUMN active_theme_id TEXT NOT NULL DEFAULT 'builtin_scifi'"
        )
    conn.commit()


def _ensure_pre_ddl_characters(conn: sqlite3.Connection) -> None:
    if not _table_exists(conn, "characters"):
        return
    existing_char_cols = _table_columns(conn, "characters")
    if "character_scope" not in existing_char_cols:
        conn.execute(
            "ALTER TABLE characters ADD COLUMN character_scope TEXT NOT NULL DEFAULT 'library' "
            "CHECK (character_scope IN ('library', 'world_bundled'))"
        )
    if "address_aliases_json" not in existing_char_cols:
        conn.execute(
            "ALTER TABLE characters ADD COLUMN address_aliases_json TEXT NOT NULL DEFAULT '[]'"
        )
    if "origin_campaign_id" not in existing_char_cols:
        conn.execute(
            "ALTER TABLE characters ADD COLUMN origin_campaign_id TEXT NULL"
        )
    conn.commit()


def run_pre_ddl_legacy_upgrades(conn: sqlite3.Connection) -> None:
    """Execute pre-schema.sql upgrades so indexes in schema.sql always succeed on legacy DBs."""
    _ensure_pre_ddl_location_containers_and_nodes(conn)
    migrate_lore_schema_and_legacy_rows(conn)
    _ensure_pre_ddl_vector_entries(conn)
    _ensure_pre_ddl_characters(conn)
    _ensure_pre_ddl_campaigns_and_users(conn)
