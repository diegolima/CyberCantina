"""SQLite DDL initialization and migration orchestrator."""

from __future__ import annotations

from pathlib import Path

from app.db.migrations.legacy_backfills import run_legacy_row_backfills
from app.db.migrations.legacy_columns import reconcile_baseline_columns_and_indexes
from app.db.migrations.legacy_edges import migrate_and_backfill_edges
from app.db.migrations.legacy_media import (
    migrate_media_assets_theme_scope,
    migrate_to_unified_media_assets,
)
from app.db.migrations.legacy_pre_ddl import run_pre_ddl_legacy_upgrades
from app.db.migrations.registry import (
    MigrationContext,
    apply_pending_migrations,
    ensure_schema_migrations_table,
    stamp_baseline_if_missing,
)


class SchemaInitMixin:
    """SQLite DDL initialization, legacy schema reconciliation, and versioned migrations."""

    def init_db(self) -> None:
        """Execute schema.sql, idempotent baseline reconcilers, and pending versioned migrations."""
        schema_path = Path(__file__).resolve().parent.parent / "schema.sql"
        sql = schema_path.read_text(encoding="utf-8")
        conn = self._connect()
        try:
            ctx = MigrationContext(conn=conn, media_dir=Path(self.media_dir))
            # Phase A: pre-DDL upgrades required before schema.sql executes indexes
            run_pre_ddl_legacy_upgrades(conn)

            # Phase B: canonical DDL + idempotent baseline reconciliation
            conn.executescript(sql)
            added_columns = reconcile_baseline_columns_and_indexes(conn)
            migrate_and_backfill_edges(conn)
            run_legacy_row_backfills(
                conn,
                added_columns=added_columns,
                ensure_default_persona=self._ensure_default_persona_for_user_conn,
            )
            conn.commit()
            migrate_to_unified_media_assets(ctx)
            migrate_media_assets_theme_scope(conn)

            # Phase C: versioned migration registry
            ensure_schema_migrations_table(conn)
            stamp_baseline_if_missing(conn)
            apply_pending_migrations(ctx)
        finally:
            conn.close()
