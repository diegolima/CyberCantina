"""Add world-bundled character scope, address aliases, met tracking, and nullable campaign character_id."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn

    # 1. characters: character_scope, address_aliases_json, scope index & triggers
    char_cols = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(characters)").fetchall()
    }
    if "character_scope" not in char_cols:
        conn.execute(
            """
            ALTER TABLE characters
            ADD COLUMN character_scope TEXT NOT NULL DEFAULT 'library'
            CHECK (character_scope IN ('library', 'world_bundled'))
            """
        )
    if "address_aliases_json" not in char_cols:
        conn.execute(
            """
            ALTER TABLE characters
            ADD COLUMN address_aliases_json TEXT NOT NULL DEFAULT '[]'
            """
        )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_characters_scope_world ON characters(character_scope, world_id, pending_deletion)"
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_characters_world_bundled_insert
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
        CREATE TRIGGER IF NOT EXISTS trg_characters_world_bundled_update
        BEFORE UPDATE ON characters
        FOR EACH ROW
        WHEN NEW.character_scope = 'world_bundled' AND NEW.world_id IS NULL
        BEGIN
            SELECT RAISE(ABORT, 'world_bundled characters require a non-null world_id');
        END;
        """
    )
    conn.commit()

    # 2. world_state_snapshots: met_character_ids_json
    ws_cols = {
        str(row[1])
        for row in conn.execute("PRAGMA table_info(world_state_snapshots)").fetchall()
    }
    if "met_character_ids_json" not in ws_cols:
        conn.execute(
            """
            ALTER TABLE world_state_snapshots
            ADD COLUMN met_character_ids_json TEXT NOT NULL DEFAULT '[]'
            """
        )
        conn.commit()

    # 3. campaigns: relax character_id NOT NULL -> NULL safely via table rebuild
    camp_info = conn.execute("PRAGMA table_info(campaigns)").fetchall()
    char_col = next((row for row in camp_info if str(row[1]) == "character_id"), None)
    needs_rebuild = bool(char_col is not None and int(char_col[3] or 0) == 1)
    if needs_rebuild:
        fk_prev = conn.execute("PRAGMA foreign_keys").fetchone()
        fk_was_on = bool(fk_prev and int(fk_prev[0] or 0) == 1)
        conn.execute("PRAGMA foreign_keys = OFF")
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                CREATE TABLE campaigns_new (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE RESTRICT,
                    character_id TEXT NULL REFERENCES characters(id) ON DELETE RESTRICT,
                    persona_id TEXT NULL REFERENCES personas(id) ON DELETE SET NULL,
                    persona_snapshot_json TEXT NULL,
                    active_leaf_turn_id TEXT NULL,
                    prompt_preset_id TEXT NULL REFERENCES prompt_presets(id) ON DELETE SET NULL,
                    world_settings_json TEXT NOT NULL DEFAULT '{"describe_on_first_visit": true, "unlock_lore": false, "auto_spawn_props_on_search_crit": false, "auto_extract_party_routines": false, "auto_extract_appointments": false}',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                INSERT INTO campaigns_new (
                    id, owner_id, name, world_id, character_id, persona_id,
                    persona_snapshot_json, active_leaf_turn_id, prompt_preset_id,
                    world_settings_json, created_at
                )
                SELECT
                    id, owner_id, name, world_id, character_id, persona_id,
                    persona_snapshot_json, active_leaf_turn_id, prompt_preset_id,
                    world_settings_json, created_at
                FROM campaigns
                """
            )
            conn.execute("DROP TABLE campaigns")
            conn.execute("ALTER TABLE campaigns_new RENAME TO campaigns")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_campaigns_owner ON campaigns(owner_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_campaigns_persona ON campaigns(persona_id)")
            conn.commit()
            fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
            if fk_errors:
                raise RuntimeError(
                    "Foreign key integrity check failed after campaigns rebuild: "
                    f"{[tuple(r) for r in fk_errors]}"
                )
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            if fk_was_on:
                conn.execute("PRAGMA foreign_keys = ON")


MIGRATION = MigrationSpec(
    version="0010_world_bundled_characters",
    name="Add character_scope, address_aliases_json, met_character_ids_json, and nullable campaigns.character_id",
    up=_up,
    transactional=False,
)
