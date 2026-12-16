"""Add live POV switching, autonomy stance, paused transit anchor, and handover cache."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn

    camp_cols = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(campaigns)").fetchall()
    }
    if "pov_replay_mode" not in camp_cols:
        conn.execute(
            "ALTER TABLE campaigns ADD COLUMN pov_replay_mode TEXT NOT NULL DEFAULT 'replay'"
        )
    if "pov_cut_anchor_turn_id" not in camp_cols:
        conn.execute(
            "ALTER TABLE campaigns ADD COLUMN pov_cut_anchor_turn_id TEXT NULL"
        )

    cs_cols = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(character_states)").fetchall()
    }
    if "autonomy_stance" not in cs_cols:
        conn.execute(
            "ALTER TABLE character_states ADD COLUMN autonomy_stance TEXT NOT NULL DEFAULT 'autonomous'"
        )
    if "handover_seeded_at_turn_id" not in cs_cols:
        conn.execute(
            "ALTER TABLE character_states ADD COLUMN handover_seeded_at_turn_id TEXT NULL"
        )
    if "paused_transit_from_location_id" not in cs_cols:
        conn.execute(
            "ALTER TABLE character_states ADD COLUMN paused_transit_from_location_id TEXT NULL"
        )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pov_handover_cache (
            campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
            turn_id TEXT NOT NULL REFERENCES turn_nodes(id) ON DELETE CASCADE,
            outgoing_actor_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
            mood_label TEXT NOT NULL DEFAULT 'Composed',
            valence REAL NOT NULL DEFAULT 0.0,
            arousal REAL NOT NULL DEFAULT 0.4,
            bonds_json TEXT NOT NULL DEFAULT '{}',
            relationship_notes_json TEXT NOT NULL DEFAULT '{}',
            active_want TEXT NOT NULL DEFAULT '',
            active_plan TEXT NOT NULL DEFAULT '',
            source_hash TEXT NOT NULL,
            model_name TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            PRIMARY KEY (campaign_id, turn_id, outgoing_actor_id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_pov_handover_cache_turn ON pov_handover_cache(turn_id)"
    )


MIGRATION = MigrationSpec(
    version="0016_live_viewpoint_switching",
    name="live_viewpoint_switching",
    up=_up,
)
