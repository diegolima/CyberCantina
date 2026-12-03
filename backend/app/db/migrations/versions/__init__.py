"""Append-only numbered SQLite migrations.

Adding a new schema change:
1. Update the canonical DDL in `backend/app/db/schema.sql`.
2. Create `m0001_<slug>.py` (incrementing `0001`, `0002`, ...) in this package:

    from app.db.migrations.registry import MigrationContext, MigrationSpec

    def _up(ctx: MigrationContext) -> None:
        # Use ctx.conn.execute(...) for transactional=True migrations;
        # avoid executescript(), which auto-commits pending transactions in sqlite3.
        ...

    MIGRATION = MigrationSpec(
        version="0001_<slug>",
        name="<short_description>",
        up=_up,
        # Set transactional=False only when rebuilding tables with PRAGMA foreign_keys = OFF.
        transactional=True,
    )
"""

from __future__ import annotations
