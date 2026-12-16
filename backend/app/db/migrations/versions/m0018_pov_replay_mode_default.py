"""Update default pov_replay_mode from 'cut' to 'replay' for campaigns without a cut anchor."""

from __future__ import annotations

from app.db.migrations.registry import MigrationContext, MigrationSpec


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    camp_cols = {
        str(row[1]) for row in conn.execute("PRAGMA table_info(campaigns)").fetchall()
    }
    if "pov_replay_mode" not in camp_cols:
        return
    if "pov_cut_anchor_turn_id" in camp_cols:
        conn.execute(
            """
            UPDATE campaigns
            SET pov_replay_mode = 'replay'
            WHERE pov_replay_mode = 'cut'
              AND pov_cut_anchor_turn_id IS NULL
            """
        )
    else:
        conn.execute(
            """
            UPDATE campaigns
            SET pov_replay_mode = 'replay'
            WHERE pov_replay_mode = 'cut'
            """
        )


MIGRATION = MigrationSpec(
    version="0018_pov_replay_mode_default",
    name="pov_replay_mode_default",
    up=_up,
)
