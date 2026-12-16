"""Add campaign_persona scope, actor POV columns, retirement flags, and fog-of-war state."""

from __future__ import annotations

import sqlite3

from app.db.migrations.registry import MigrationContext, MigrationSpec

_CHARACTERS_COLUMN_DEFAULTS: tuple[tuple[str, str, bool], ...] = (
    ("id", "''", True),
    ("owner_id", "NULL", False),
    ("world_id", "NULL", False),
    ("character_scope", "'library'", True),
    ("origin_campaign_id", "NULL", False),
    ("default_starting_location_id", "NULL", False),
    ("default_routine_json", "NULL", False),
    ("address_aliases_json", "'[]'", True),
    ("name", "''", True),
    ("tagline", "''", True),
    ("species", "'Human'", True),
    ("sex", "''", True),
    ("pronouns", "''", True),
    ("age", "''", True),
    ("age_is_secret", "0", True),
    ("character_bio", "''", True),
    ("physical_appearance", "''", True),
    ("build_and_height", "''", True),
    ("distinctive_features_json", "'[]'", True),
    ("posture", "''", True),
    ("mannerisms_json", "'[]'", True),
    ("modifications_json", "'[]'", True),
    ("visual_aesthetic", "''", True),
    ("personality_traits_json", "'[]'", True),
    ("core_persona", "''", True),
    ("moral_code_json", "'[]'", True),
    ("quirks_flaws_json", "'[]'", True),
    ("communication_style_json", "'[]'", True),
    ("initial_message", "''", True),
    ("equipped_json", "'[]'", True),
    ("inventory_json", "'[]'", True),
    ("voice_anchors_json", "'[]'", True),
    ("baseline_psyche_json", "'{}'", True),
    ("memory_shards_json", "'[]'", True),
    ("lore_entries_json", "'[]'", True),
    ("pending_deletion", "0", True),
    ("tags_json", "'[]'", True),
    ("creator", "''", True),
    ("creator_notes", "''", True),
    ("portraits_json", "'{}'", True),
    ("gallery_json", "'[]'", True),
    ("unsupported_fields_json", "'{}'", True),
    ("seed_key", "NULL", False),
    ("seed_version", "NULL", False),
    ("seed_modified", "0", True),
    ("dismissed_seed_version", "NULL", False),
    ("version", "1", True),
    ("created_at", "''", True),
)


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {
        str(row[1])
        for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    }


def _add_missing_columns(
    conn: sqlite3.Connection,
    table_name: str,
    columns: tuple[tuple[str, str], ...],
) -> None:
    existing = _table_columns(conn, table_name)
    for col_name, col_ddl in columns:
        if col_name not in existing:
            conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_ddl}")
            existing.add(col_name)


def _rebuild_characters_if_needed(conn: sqlite3.Connection) -> None:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'characters'"
    ).fetchone()
    table_sql = str(row[0] or "") if row is not None else ""
    existing_cols = _table_columns(conn, "characters")
    needs_rebuild = (
        "'campaign_persona'" not in table_sql
        or "age_is_secret" not in existing_cols
        or "lore_entries_json" not in existing_cols
    )
    if not needs_rebuild:
        return

    fk_prev = conn.execute("PRAGMA foreign_keys").fetchone()
    fk_was_on = bool(fk_prev and int(fk_prev[0] or 0) == 1)
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE;")
        conn.execute(
            """
            CREATE TABLE characters_new (
                id TEXT PRIMARY KEY,
                owner_id TEXT NULL REFERENCES users(id) ON DELETE CASCADE,
                world_id TEXT NULL REFERENCES worlds(id) ON DELETE SET NULL,
                character_scope TEXT NOT NULL DEFAULT 'library' CHECK (character_scope IN ('library', 'world_bundled', 'campaign_persona')),
                origin_campaign_id TEXT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
                default_starting_location_id TEXT NULL REFERENCES location_nodes(id) ON DELETE SET NULL,
                default_routine_json TEXT NULL,
                address_aliases_json TEXT NOT NULL DEFAULT '[]',
                name TEXT NOT NULL,
                tagline TEXT NOT NULL,
                species TEXT NOT NULL DEFAULT 'Human',
                sex TEXT NOT NULL DEFAULT '',
                pronouns TEXT NOT NULL DEFAULT '',
                age TEXT NOT NULL DEFAULT '',
                age_is_secret INTEGER NOT NULL DEFAULT 0,
                character_bio TEXT NOT NULL DEFAULT '',
                physical_appearance TEXT NOT NULL DEFAULT '',
                build_and_height TEXT NOT NULL DEFAULT '',
                distinctive_features_json TEXT NOT NULL DEFAULT '[]',
                posture TEXT NOT NULL DEFAULT '',
                mannerisms_json TEXT NOT NULL DEFAULT '[]',
                modifications_json TEXT NOT NULL DEFAULT '[]',
                visual_aesthetic TEXT NOT NULL DEFAULT '',
                personality_traits_json TEXT NOT NULL DEFAULT '[]',
                core_persona TEXT NOT NULL,
                moral_code_json TEXT NOT NULL DEFAULT '[]',
                quirks_flaws_json TEXT NOT NULL DEFAULT '[]',
                communication_style_json TEXT NOT NULL DEFAULT '[]',
                initial_message TEXT NOT NULL DEFAULT '',
                equipped_json TEXT NOT NULL DEFAULT '[]',
                inventory_json TEXT NOT NULL DEFAULT '[]',
                voice_anchors_json TEXT NOT NULL DEFAULT '[]',
                baseline_psyche_json TEXT NOT NULL,
                memory_shards_json TEXT NOT NULL DEFAULT '[]',
                lore_entries_json TEXT NOT NULL DEFAULT '[]',
                pending_deletion INTEGER NOT NULL DEFAULT 0,
                tags_json TEXT NOT NULL DEFAULT '[]',
                creator TEXT NOT NULL DEFAULT '',
                creator_notes TEXT NOT NULL DEFAULT '',
                portraits_json TEXT NOT NULL DEFAULT '{}',
                gallery_json TEXT NOT NULL DEFAULT '[]',
                unsupported_fields_json TEXT NOT NULL DEFAULT '{}',
                seed_key TEXT NULL,
                seed_version INTEGER NULL,
                seed_modified INTEGER NOT NULL DEFAULT 0,
                dismissed_seed_version INTEGER NULL,
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                CHECK (character_scope != 'world_bundled' OR world_id IS NOT NULL),
                CHECK (character_scope != 'campaign_persona' OR (origin_campaign_id IS NOT NULL AND world_id IS NULL)),
                CHECK (origin_campaign_id IS NULL OR character_scope IN ('world_bundled', 'campaign_persona'))
            )
            """
        )
        target_cols = ", ".join(col for col, _, _ in _CHARACTERS_COLUMN_DEFAULTS)
        select_parts: list[str] = []
        for col, default_expr, is_not_null in _CHARACTERS_COLUMN_DEFAULTS:
            if col not in existing_cols:
                select_parts.append(f"{default_expr} AS {col}")
            elif col == "age":
                select_parts.append("COALESCE(CAST(age AS TEXT), '') AS age")
            elif is_not_null:
                select_parts.append(f"COALESCE({col}, {default_expr}) AS {col}")
            else:
                select_parts.append(col)
        select_exprs = ", ".join(select_parts)
        conn.execute(
            f"INSERT INTO characters_new ({target_cols}) SELECT {select_exprs} FROM characters"
        )
        conn.execute("DROP TABLE characters")
        conn.execute("ALTER TABLE characters_new RENAME TO characters")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_characters_scope_world ON characters(character_scope, world_id, pending_deletion)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_characters_origin_campaign ON characters(origin_campaign_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_characters_owner ON characters(owner_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_characters_owner_seed ON characters(owner_id, seed_key, pending_deletion)"
        )
        conn.commit()
        fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
        if fk_errors:
            raise RuntimeError(
                "Foreign key integrity check failed after characters rebuild: "
                f"{[tuple(r) for r in fk_errors]}"
            )
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        if fk_was_on:
            conn.execute("PRAGMA foreign_keys = ON")


def _recreate_character_triggers(conn: sqlite3.Connection) -> None:
    for trg in (
        "trg_characters_world_bundled_insert",
        "trg_characters_world_bundled_update",
        "trg_characters_origin_campaign_insert",
        "trg_characters_origin_campaign_update",
        "trg_characters_campaign_persona_insert",
        "trg_characters_campaign_persona_update",
    ):
        conn.execute(f"DROP TRIGGER IF EXISTS {trg}")

    conn.execute(
        """
        CREATE TRIGGER trg_characters_world_bundled_insert
        BEFORE INSERT ON characters
        FOR EACH ROW
        WHEN NEW.character_scope = 'world_bundled' AND NEW.world_id IS NULL
        BEGIN
            SELECT RAISE(ABORT, 'world_bundled characters require a non-null world_id');
        END;
        """
    )
    conn.execute(
        """
        CREATE TRIGGER trg_characters_world_bundled_update
        BEFORE UPDATE ON characters
        FOR EACH ROW
        WHEN NEW.character_scope = 'world_bundled' AND NEW.world_id IS NULL
        BEGIN
            SELECT RAISE(ABORT, 'world_bundled characters require a non-null world_id');
        END;
        """
    )
    conn.execute(
        """
        CREATE TRIGGER trg_characters_origin_campaign_insert
        BEFORE INSERT ON characters
        FOR EACH ROW
        WHEN NEW.origin_campaign_id IS NOT NULL AND NEW.character_scope NOT IN ('world_bundled', 'campaign_persona')
        BEGIN
            SELECT RAISE(ABORT, 'origin_campaign_id requires character_scope in (world_bundled, campaign_persona)');
        END;
        """
    )
    conn.execute(
        """
        CREATE TRIGGER trg_characters_origin_campaign_update
        BEFORE UPDATE ON characters
        FOR EACH ROW
        WHEN NEW.origin_campaign_id IS NOT NULL AND NEW.character_scope NOT IN ('world_bundled', 'campaign_persona')
        BEGIN
            SELECT RAISE(ABORT, 'origin_campaign_id requires character_scope in (world_bundled, campaign_persona)');
        END;
        """
    )
    conn.execute(
        """
        CREATE TRIGGER trg_characters_campaign_persona_insert
        BEFORE INSERT ON characters
        FOR EACH ROW
        WHEN NEW.character_scope = 'campaign_persona' AND (NEW.origin_campaign_id IS NULL OR NEW.world_id IS NOT NULL)
        BEGIN
            SELECT RAISE(ABORT, 'campaign_persona characters require origin_campaign_id and null world_id');
        END;
        """
    )
    conn.execute(
        """
        CREATE TRIGGER trg_characters_campaign_persona_update
        BEFORE UPDATE ON characters
        FOR EACH ROW
        WHEN NEW.character_scope = 'campaign_persona' AND (NEW.origin_campaign_id IS NULL OR NEW.world_id IS NOT NULL)
        BEGIN
            SELECT RAISE(ABORT, 'campaign_persona characters require origin_campaign_id and null world_id');
        END;
        """
    )
    conn.commit()


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    _rebuild_characters_if_needed(conn)
    _recreate_character_triggers(conn)

    _add_missing_columns(
        conn,
        "campaigns",
        (
            ("persona_character_id", "TEXT NULL REFERENCES characters(id) ON DELETE SET NULL"),
            ("active_pov_actor_id", "TEXT NULL REFERENCES characters(id) ON DELETE SET NULL"),
        ),
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_campaigns_persona_character ON campaigns(persona_character_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_campaigns_active_pov ON campaigns(active_pov_actor_id)"
    )

    _add_missing_columns(
        conn,
        "campaign_characters",
        (
            ("is_retired", "INTEGER NOT NULL DEFAULT 0"),
            ("retired_at_turn_id", "TEXT NULL"),
        ),
    )

    _add_missing_columns(
        conn,
        "turn_nodes",
        (
            ("pov_actor_id", "TEXT NULL REFERENCES characters(id) ON DELETE RESTRICT"),
        ),
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_turn_nodes_pov_actor ON turn_nodes(pov_actor_id)"
    )

    _add_missing_columns(
        conn,
        "character_states",
        (
            ("bypass_blocked_links_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("discovered_state_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("actor_disclosures_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("actor_disclosure_provenance_json", "TEXT NOT NULL DEFAULT '{}'"),
        ),
    )
    conn.commit()


MIGRATION = MigrationSpec(
    version="0014_unified_actors_and_fog_of_war",
    name="Add campaign_persona scope, actor POV columns, retirement flags, and fog-of-war state",
    up=_up,
    transactional=False,
)
