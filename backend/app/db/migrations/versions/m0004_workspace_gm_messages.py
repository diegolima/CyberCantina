"""Create workspace_gm_messages table for out-of-campaign Workspace Neuromancer."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS workspace_gm_messages (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
            content TEXT NOT NULL,
            active_context_json TEXT NULL,
            mentions_json TEXT NOT NULL DEFAULT '[]',
            sources_json TEXT NOT NULL DEFAULT '[]',
            proposals_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_workspace_gm_messages_user_created
            ON workspace_gm_messages(user_id, created_at ASC)
        """
    )


MIGRATION = MigrationSpec(
    version="0004_workspace_gm_messages",
    name="Create workspace_gm_messages table",
    up=_up,
    transactional=True,
)
