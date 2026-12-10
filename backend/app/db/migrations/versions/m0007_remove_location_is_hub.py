"""Drop legacy is_hub column from location_nodes and scrub override metadata."""

from __future__ import annotations

import json

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(location_nodes)").fetchall()}
    if "is_hub" in cols:
        conn.execute("ALTER TABLE location_nodes DROP COLUMN is_hub")

    has_overrides = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='campaign_spatial_overrides'"
    ).fetchone()
    if not has_overrides:
        return

    ov_rows = conn.execute(
        """
        SELECT turn_id, campaign_id, entity_type, entity_id, metadata_override_json
        FROM campaign_spatial_overrides
        WHERE metadata_override_json LIKE '%"is_hub"%'
        """
    ).fetchall()
    for r in ov_rows:
        raw_meta = r["metadata_override_json"]
        if not raw_meta:
            continue
        try:
            parsed = json.loads(raw_meta)
        except Exception:
            continue
        if not isinstance(parsed, dict) or "is_hub" not in parsed:
            continue
        parsed.pop("is_hub", None)
        next_meta = json.dumps(parsed) if parsed else None
        conn.execute(
            """
            UPDATE campaign_spatial_overrides
            SET metadata_override_json = ?
            WHERE turn_id = ? AND campaign_id = ? AND entity_type = ? AND entity_id = ?
            """,
            (
                next_meta,
                r["turn_id"],
                r["campaign_id"],
                r["entity_type"],
                r["entity_id"],
            ),
        )


MIGRATION = MigrationSpec(
    version="0007_remove_location_is_hub",
    name="Drop legacy is_hub column and override keys",
    up=_up,
    transactional=True,
)
