"""Add optional chapter_actor_profile_json column to user_model_settings."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    cols = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(user_model_settings)").fetchall()
    }
    if "chapter_actor_profile_json" not in cols:
        conn.execute(
            "ALTER TABLE user_model_settings ADD COLUMN chapter_actor_profile_json TEXT NULL"
        )


MIGRATION = MigrationSpec(
    version="0002_chapter_actor_profile",
    name="Add chapter_actor_profile_json to user_model_settings",
    up=_up,
    transactional=True,
)
