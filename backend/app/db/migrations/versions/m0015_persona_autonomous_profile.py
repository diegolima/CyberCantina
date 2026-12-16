"""Add personas.autonomous_profile_json column for autonomous Persona handover profiles."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    persona_cols = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(personas)").fetchall()
    }
    if "autonomous_profile_json" not in persona_cols:
        conn.execute(
            "ALTER TABLE personas ADD COLUMN autonomous_profile_json TEXT NULL"
        )


MIGRATION = MigrationSpec(
    version="0015_persona_autonomous_profile",
    name="persona_autonomous_profile",
    up=_up,
)
