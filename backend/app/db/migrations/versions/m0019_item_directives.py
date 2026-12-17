"""Add directives column to location_props table."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _add_column_if_missing(
    conn,
    *,
    table: str,
    column: str,
    ddl_type_and_default: str,
) -> None:
    cols = {
        str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
    }
    if cols and column not in cols:
        conn.execute(
            f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type_and_default}"
        )


def _up(ctx: MigrationContext) -> None:
    _add_column_if_missing(
        ctx.conn,
        table="location_props",
        column="directives",
        ddl_type_and_default="TEXT NOT NULL DEFAULT ''",
    )


MIGRATION = MigrationSpec(
    version="0019_item_directives",
    name="item_directives",
    up=_up,
    transactional=True,
)
