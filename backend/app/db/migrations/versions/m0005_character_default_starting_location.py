"""Add default_starting_location_id column to characters."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(characters)").fetchall()}
    if "default_starting_location_id" not in cols:
        conn.execute(
            """
            ALTER TABLE characters
            ADD COLUMN default_starting_location_id TEXT NULL REFERENCES location_nodes(id) ON DELETE SET NULL
            """
        )


MIGRATION = MigrationSpec(
    version="0005_character_default_starting_location",
    name="Add default_starting_location_id to characters",
    up=_up,
    transactional=True,
)
