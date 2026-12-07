"""Legacy `lore_nodes` schema rebuild and category/tag sanitization."""

from __future__ import annotations

from dataclasses import dataclass
import json
import sqlite3

from app.schemas.world import normalize_and_validate_entity_tags, normalize_lore_category


@dataclass(frozen=True)
class _LoreMigrationContext:
    existing_rows: list[sqlite3.Row]
    valid_world_ids: set[str]
    valid_loc_ids: set[str]
    valid_container_ids: set[str]
    valid_camp_ids: set[str]
    has_vec: bool
    vec_cols: set[str]


def _needs_lore_migration(conn: sqlite3.Connection) -> bool:
    lore_ddl_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='lore_nodes'"
    ).fetchone()
    if not lore_ddl_row:
        return False
    ddl_sql = lore_ddl_row["sql"] or ""
    up_to_date = (
        "campaign_id" in ddl_sql
        and "location_id" in ddl_sql
        and "container_id" in ddl_sql
        and "created_at_turn_id" in ddl_sql
        and "origin_lore_id" in ddl_sql
        and "is_major_event" in ddl_sql
        and "event_timestamp" in ddl_sql
        and "json_array_length(entity_tags_json)" in ddl_sql
        and "'artifact'" in ddl_sql
        and "'figure'" in ddl_sql
        and "'threat'" in ddl_sql
        and "campaign_id IS NULL OR location_id IS NOT NULL OR container_id IS NOT NULL" not in ddl_sql
    )
    return not up_to_date


def _load_lore_migration_context(conn: sqlite3.Connection) -> _LoreMigrationContext:
    existing_rows = conn.execute("SELECT * FROM lore_nodes").fetchall()
    valid_world_ids = {r["id"] for r in conn.execute("SELECT id FROM worlds").fetchall()}
    has_locs = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='location_nodes'"
    ).fetchone()
    valid_loc_ids = (
        {r["id"] for r in conn.execute("SELECT id FROM location_nodes").fetchall()}
        if has_locs
        else set()
    )
    has_containers = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='location_containers'"
    ).fetchone()
    valid_container_ids = (
        {r["id"] for r in conn.execute("SELECT id FROM location_containers").fetchall()}
        if has_containers
        else set()
    )
    has_camps = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='campaigns'"
    ).fetchone()
    valid_camp_ids = (
        {r["id"] for r in conn.execute("SELECT id FROM campaigns").fetchall()}
        if has_camps
        else set()
    )
    has_vec = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vector_entries'").fetchone()
    )
    vec_cols = (
        {col["name"] for col in conn.execute("PRAGMA table_info(vector_entries)").fetchall()}
        if has_vec
        else set()
    )
    return _LoreMigrationContext(
        existing_rows=existing_rows,
        valid_world_ids=valid_world_ids,
        valid_loc_ids=valid_loc_ids,
        valid_container_ids=valid_container_ids,
        valid_camp_ids=valid_camp_ids,
        has_vec=has_vec,
        vec_cols=vec_cols,
    )


def _create_lore_nodes_migrated_table(conn: sqlite3.Connection) -> None:
    conn.execute("DROP TABLE IF EXISTS lore_nodes_migrated;")
    conn.execute(
        """
        CREATE TABLE lore_nodes_migrated (
            id TEXT PRIMARY KEY,
            world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
            location_id TEXT NULL REFERENCES location_nodes(id) ON DELETE CASCADE,
            container_id TEXT NULL REFERENCES location_containers(id) ON DELETE CASCADE,
            campaign_id TEXT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
            created_at_turn_id TEXT NULL,
            origin_lore_id TEXT NULL,
            is_major_event INTEGER NOT NULL DEFAULT 0,
            event_timestamp TEXT NULL CHECK(event_timestamp IS NULL OR length(trim(event_timestamp)) <= 64),
            title TEXT NOT NULL CHECK(length(trim(title)) >= 1),
            category TEXT NOT NULL CHECK(
                category IN ('history', 'culture', 'faction', 'figure', 'rumor', 'threat', 'artifact', 'secret')
                AND ((location_id IS NOT NULL OR container_id IS NOT NULL) OR category != 'secret')
                AND (location_id IS NULL OR category NOT IN ('artifact', 'figure', 'threat'))
                AND (container_id IS NULL OR category NOT IN ('artifact', 'figure', 'threat'))
                AND (location_id IS NULL OR container_id IS NULL)
            ),
            content TEXT NOT NULL CHECK(length(trim(content)) >= 1),
            entity_tags_json TEXT NOT NULL CHECK(
                json_valid(entity_tags_json)
                AND json_type(entity_tags_json) = 'array'
                AND json_array_length(entity_tags_json) >= 1
                AND entity_tags_json NOT LIKE '%""%'
            )
        );
        """
    )


def _copy_sanitized_lore_rows(conn: sqlite3.Connection, ctx: _LoreMigrationContext) -> None:
    for r in ctx.existing_rows:
        r_keys = r.keys()
        w_id = r["world_id"]
        if w_id not in ctx.valid_world_ids:
            continue
        loc_id = r["location_id"] if "location_id" in r_keys else None
        if loc_id and loc_id not in ctx.valid_loc_ids:
            continue
        cont_id = r["container_id"] if "container_id" in r_keys else None
        if cont_id and cont_id not in ctx.valid_container_ids:
            continue
        if loc_id and cont_id:
            cont_id = None
        camp_id = r["campaign_id"] if "campaign_id" in r_keys else None
        if camp_id and camp_id not in ctx.valid_camp_ids:
            camp_id = None
        created_at_turn_id = r["created_at_turn_id"] if "created_at_turn_id" in r_keys else None
        origin_lore_id = r["origin_lore_id"] if "origin_lore_id" in r_keys else None
        is_major_event = int(bool(r["is_major_event"])) if "is_major_event" in r_keys else 0
        raw_ts = r["event_timestamp"] if "event_timestamp" in r_keys else None
        clean_ts = str(raw_ts).strip()[:64] if raw_ts and str(raw_ts).strip() else None

        clean_title = (r["title"] or "").strip()[:120] or "World Lore"
        clean_content = (r["content"] or "").strip()[:2000] or clean_title
        clean_cat = normalize_lore_category(
            r["category"], allow_secret=bool(loc_id or cont_id), strict=False
        )
        if clean_cat != "history":
            clean_ts = None
            is_major_event = 0
        if cont_id is not None:
            is_major_event = 0
        try:
            parsed_tags = json.loads(r["entity_tags_json"] or "[]")
        except Exception:
            parsed_tags = []
        clean_tags = normalize_and_validate_entity_tags(
            parsed_tags,
            strict=False,
            fallback_title=clean_title,
            fallback_content=clean_content,
        )
        clean_tags_json = json.dumps(clean_tags)
        conn.execute(
            """
            INSERT INTO lore_nodes_migrated (
                id, world_id, location_id, container_id, campaign_id,
                created_at_turn_id, origin_lore_id, is_major_event, event_timestamp,
                title, category, content, entity_tags_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                r["id"],
                w_id,
                loc_id,
                cont_id,
                camp_id,
                created_at_turn_id,
                origin_lore_id,
                is_major_event,
                clean_ts,
                clean_title,
                clean_cat,
                clean_content,
                clean_tags_json,
            ),
        )
        if ctx.has_vec:
            if "keywords_json" in ctx.vec_cols:
                conn.execute(
                    "UPDATE vector_entries SET keywords_json = ?, title = ? WHERE id = ?",
                    (clean_tags_json, clean_title, r["id"]),
                )
            elif "entity_tags_json" in ctx.vec_cols:
                conn.execute(
                    "UPDATE vector_entries SET entity_tags_json = ?, title = ? WHERE id = ?",
                    (clean_tags_json, clean_title, r["id"]),
                )


def migrate_lore_schema_and_legacy_rows(conn: sqlite3.Connection) -> None:
    """Atomically upgrade legacy lore_nodes schema & sanitize pre-existing categories/tags."""
    if not _needs_lore_migration(conn):
        return
    ctx = _load_lore_migration_context(conn)
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        conn.execute("BEGIN IMMEDIATE;")
        _create_lore_nodes_migrated_table(conn)
        _copy_sanitized_lore_rows(conn, ctx)
        conn.execute("DROP TABLE lore_nodes;")
        conn.execute("ALTER TABLE lore_nodes_migrated RENAME TO lore_nodes;")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")
