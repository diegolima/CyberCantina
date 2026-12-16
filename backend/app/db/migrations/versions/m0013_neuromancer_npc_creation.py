"""Add characters.origin_campaign_id and gm_chat_messages.character_proposals_json."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn

    char_cols = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(characters)").fetchall()
    }
    if "origin_campaign_id" not in char_cols:
        conn.execute(
            """
            ALTER TABLE characters
            ADD COLUMN origin_campaign_id TEXT NULL REFERENCES campaigns(id) ON DELETE CASCADE
            """
        )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_characters_origin_campaign ON characters(origin_campaign_id)"
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_characters_origin_campaign_insert
        BEFORE INSERT ON characters
        FOR EACH ROW
        WHEN NEW.origin_campaign_id IS NOT NULL AND NEW.character_scope != 'world_bundled'
        BEGIN
            SELECT RAISE(ABORT, 'origin_campaign_id requires character_scope = world_bundled');
        END;
        """
    )
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_characters_origin_campaign_update
        BEFORE UPDATE ON characters
        FOR EACH ROW
        WHEN NEW.origin_campaign_id IS NOT NULL AND NEW.character_scope != 'world_bundled'
        BEGIN
            SELECT RAISE(ABORT, 'origin_campaign_id requires character_scope = world_bundled');
        END;
        """
    )

    gm_cols = {
        str(row[1])
        for row in conn.execute("PRAGMA table_info(gm_chat_messages)").fetchall()
    }
    if "character_proposals_json" not in gm_cols:
        conn.execute(
            """
            ALTER TABLE gm_chat_messages
            ADD COLUMN character_proposals_json TEXT NOT NULL DEFAULT '[]'
            """
        )


MIGRATION = MigrationSpec(
    version="0013_neuromancer_npc_creation",
    name="Add characters.origin_campaign_id and gm_chat_messages.character_proposals_json",
    up=_up,
    transactional=True,
)
