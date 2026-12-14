"""Add unlocks_links_json, edge_block_overrides_json, and player_bypass_blocked_links_json columns."""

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
    conn = ctx.conn
    _add_column_if_missing(
        conn,
        table="location_props",
        column="unlocks_links_json",
        ddl_type_and_default="TEXT NOT NULL DEFAULT '[]'",
    )
    _add_column_if_missing(
        conn,
        table="world_state_snapshots",
        column="edge_block_overrides_json",
        ddl_type_and_default="TEXT NOT NULL DEFAULT '{}'",
    )
    _add_column_if_missing(
        conn,
        table="persona_turn_states",
        column="player_bypass_blocked_links_json",
        ddl_type_and_default="TEXT NOT NULL DEFAULT '[]'",
    )


MIGRATION = MigrationSpec(
    version="0011_spatial_access_core",
    name="spatial_access_core",
    up=_up,
    transactional=True,
)
