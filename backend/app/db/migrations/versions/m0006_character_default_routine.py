"""Add default_routine_json column to characters."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(characters)").fetchall()}
    if "default_routine_json" not in cols:
        conn.execute(
            """
            ALTER TABLE characters
            ADD COLUMN default_routine_json TEXT NULL
            """
        )


MIGRATION = MigrationSpec(
    version="0006_character_default_routine",
    name="Add default_routine_json to characters",
    up=_up,
    transactional=True,
)
