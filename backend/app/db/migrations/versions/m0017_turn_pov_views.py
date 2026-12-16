"""Add turn_pov_views prefix-invariant POV projection cache table."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS turn_pov_views (
            turn_id TEXT NOT NULL REFERENCES turn_nodes(id) ON DELETE CASCADE,
            viewer_actor_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
            witness_mode TEXT NOT NULL CHECK (witness_mode IN ('native', 'witnessed', 'unwitnessed')),
            pov_prose TEXT NULL,
            pov_action_summary TEXT NULL,
            source_hash TEXT NOT NULL,
            prompt_version INTEGER NOT NULL DEFAULT 1,
            model_name TEXT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (turn_id, viewer_actor_id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_turn_pov_views_viewer ON turn_pov_views(viewer_actor_id, turn_id)"
    )


MIGRATION = MigrationSpec(
    version="0017_turn_pov_views",
    name="turn_pov_views",
    up=_up,
)
