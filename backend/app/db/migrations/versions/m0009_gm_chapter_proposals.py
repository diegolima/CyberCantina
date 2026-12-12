"""Add chapter_proposals_json column to gm_chat_messages."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    cols = {
        str(row[1])
        for row in conn.execute("PRAGMA table_info(gm_chat_messages)").fetchall()
    }
    if "chapter_proposals_json" not in cols:
        conn.execute(
            """
            ALTER TABLE gm_chat_messages
            ADD COLUMN chapter_proposals_json TEXT NOT NULL DEFAULT '[]'
            """
        )


MIGRATION = MigrationSpec(
    version="0009_gm_chapter_proposals",
    name="Add chapter_proposals_json column to gm_chat_messages",
    up=_up,
    transactional=True,
)
