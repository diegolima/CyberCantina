"""Add spatial_access_proposals_json column to gm_chat_messages."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    cols = {
        str(row[1])
        for row in conn.execute("PRAGMA table_info(gm_chat_messages)").fetchall()
    }
    if "spatial_access_proposals_json" not in cols:
        conn.execute(
            """
            ALTER TABLE gm_chat_messages
            ADD COLUMN spatial_access_proposals_json TEXT NOT NULL DEFAULT '[]'
            """
        )


MIGRATION = MigrationSpec(
    version="0012_gm_spatial_access_proposals",
    name="Add spatial_access_proposals_json column to gm_chat_messages",
    up=_up,
    transactional=True,
)
