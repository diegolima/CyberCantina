"""Append-only numbered SQLite migration registry and execution engine."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import importlib
from pathlib import Path
import re
import sqlite3

from app.db.repos.base import utc_now_iso

BASELINE_VERSION = "0000_legacy_baseline"
BASELINE_NAME = "legacy_baseline"
_MIGRATION_FILE_RE = re.compile(r"^m(\d{4})_([a-z0-9_]+)\.py$")


@dataclass(frozen=True)
class MigrationContext:
    """Execution context passed to versioned and legacy SQLite migrations."""

    conn: sqlite3.Connection
    media_dir: Path


@dataclass(frozen=True)
class MigrationSpec:
    """Declarative specification for a numbered append-only SQLite migration."""

    version: str
    name: str
    up: Callable[[MigrationContext], None]
    transactional: bool = True


def ensure_schema_migrations_table(conn: sqlite3.Connection) -> None:
    """Ensure the `schema_migrations` tracking table exists."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )


def stamp_baseline_if_missing(conn: sqlite3.Connection) -> bool:
    """Record the `0000_legacy_baseline` marker once without duplicating rows."""
    ensure_schema_migrations_table(conn)
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO schema_migrations (version, name, applied_at)
        VALUES (?, ?, ?)
        """,
        (BASELINE_VERSION, BASELINE_NAME, utc_now_iso()),
    )
    conn.commit()
    return cur.rowcount > 0


def discover_migrations(
    versions_package: str = "app.db.migrations.versions",
) -> list[MigrationSpec]:
    """Discover and validate `mNNNN_<slug>.py` migration modules sorted by version."""
    pkg = importlib.import_module(versions_package)
    pkg_paths = getattr(pkg, "__path__", None)
    if not pkg_paths:
        return []

    specs: list[MigrationSpec] = []
    seen_versions: set[str] = set()
    candidate_files = sorted(
        path
        for root_dir in pkg_paths
        for path in Path(root_dir).iterdir()
        if path.is_file() and _MIGRATION_FILE_RE.match(path.name)
    )
    for mod_path in candidate_files:
        mod = importlib.import_module(f"{versions_package}.{mod_path.stem}")
        spec = getattr(mod, "MIGRATION", None)
        if not isinstance(spec, MigrationSpec):
            raise ValueError(
                f"Migration module '{mod_path.name}' must define MIGRATION: MigrationSpec."
            )
        if not spec.version or not spec.version.strip():
            raise ValueError(f"Migration module '{mod_path.name}' has blank version.")
        if spec.version == BASELINE_VERSION:
            raise ValueError(f"Reserved migration version '{BASELINE_VERSION}' cannot be reused.")
        if spec.version in seen_versions:
            raise ValueError(f"Duplicate migration version detected: '{spec.version}'.")
        seen_versions.add(spec.version)
        specs.append(spec)

    specs.sort(key=lambda item: item.version)
    return specs


def _validate_unique_versions(migrations: Sequence[MigrationSpec]) -> list[MigrationSpec]:
    seen: set[str] = set()
    ordered = sorted(migrations, key=lambda item: item.version)
    for spec in ordered:
        if not spec.version or not spec.version.strip():
            raise ValueError("Migration version must be non-empty.")
        if spec.version == BASELINE_VERSION:
            raise ValueError(f"Reserved migration version '{BASELINE_VERSION}' cannot be reused.")
        if spec.version in seen:
            raise ValueError(f"Duplicate migration version detected: '{spec.version}'.")
        seen.add(spec.version)
    return ordered


def apply_pending_migrations(
    ctx: MigrationContext,
    migrations: Sequence[MigrationSpec] | None = None,
) -> list[str]:
    """Apply pending versioned migrations in lexicographical order and stamp each on success."""
    ensure_schema_migrations_table(ctx.conn)
    loaded = (
        discover_migrations()
        if migrations is None
        else _validate_unique_versions(migrations)
    )
    if not loaded:
        return []

    applied_rows = ctx.conn.execute("SELECT version FROM schema_migrations").fetchall()
    applied_versions = {str(row[0]) for row in applied_rows}
    newly_applied: list[str] = []

    for spec in loaded:
        if spec.version in applied_versions:
            continue
        if spec.transactional:
            ctx.conn.commit()
            ctx.conn.execute("BEGIN IMMEDIATE;")
            try:
                spec.up(ctx)
                ctx.conn.execute(
                    """
                    INSERT INTO schema_migrations (version, name, applied_at)
                    VALUES (?, ?, ?)
                    """,
                    (spec.version, spec.name, utc_now_iso()),
                )
                ctx.conn.commit()
            except Exception:
                ctx.conn.rollback()
                raise
        else:
            ctx.conn.commit()
            spec.up(ctx)
            ctx.conn.execute(
                """
                INSERT INTO schema_migrations (version, name, applied_at)
                VALUES (?, ?, ?)
                """,
                (spec.version, spec.name, utc_now_iso()),
            )
            ctx.conn.commit()

        applied_versions.add(spec.version)
        newly_applied.append(spec.version)

    return newly_applied
