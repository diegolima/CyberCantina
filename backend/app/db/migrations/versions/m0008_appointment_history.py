"""Add campaign_appointment_history table for archived terminal appointments."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS campaign_appointment_history (
            id TEXT PRIMARY KEY,
            campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
            created_at_turn_id TEXT NOT NULL,
            unit_kind TEXT NOT NULL CHECK (unit_kind IN ('solo', 'party')),
            unit_id TEXT NOT NULL,
            appointment_id TEXT NOT NULL,
            group_id TEXT NULL,
            outcome TEXT NOT NULL CHECK (outcome IN ('completed', 'missed')),
            outcome_subtype TEXT NOT NULL,
            location_id TEXT NOT NULL,
            scheduled_arrival_at TEXT NOT NULL,
            terminal_at TEXT NOT NULL,
            started_at TEXT NULL,
            appointment_json TEXT NOT NULL CHECK (json_valid(appointment_json)),
            attended_keys_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(attended_keys_json)),
            no_show_keys_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(no_show_keys_json)),
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_appt_history_campaign_turn
            ON campaign_appointment_history(campaign_id, created_at_turn_id)
        """
    )


MIGRATION = MigrationSpec(
    version="0008_appointment_history",
    name="Add campaign_appointment_history table",
    up=_up,
    transactional=True,
)
