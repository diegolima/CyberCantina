"""SQLite migration registry and legacy schema upgrade helpers."""

from __future__ import annotations

from app.db.migrations.registry import (
    BASELINE_NAME,
    BASELINE_VERSION,
    MigrationContext,
    MigrationSpec,
    apply_pending_migrations,
    discover_migrations,
    ensure_schema_migrations_table,
    stamp_baseline_if_missing,
)

__all__ = [
    "BASELINE_NAME",
    "BASELINE_VERSION",
    "MigrationContext",
    "MigrationSpec",
    "apply_pending_migrations",
    "discover_migrations",
    "ensure_schema_migrations_table",
    "stamp_baseline_if_missing",
]
