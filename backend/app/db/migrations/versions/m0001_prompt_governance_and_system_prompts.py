"""Add server-global system_prompt_overrides table and compact custom presets to sparse diffs."""

from __future__ import annotations

import json

from app.db.migrations.registry import MigrationContext, MigrationSpec
from app.db.repos.base import utc_now_iso
from app.prompts import FACTORY_DEFAULT_PROMPTS, PRESET_PROMPT_KEYS


def _up(ctx: MigrationContext) -> None:
    conn = ctx.conn
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS system_prompt_overrides (
            prompt_key TEXT PRIMARY KEY,
            template TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            updated_by TEXT NULL REFERENCES users(id) ON DELETE SET NULL
        )
        """
    )

    preset_key_set = set(PRESET_PROMPT_KEYS)
    rows = conn.execute(
        "SELECT id, prompts_json FROM prompt_presets WHERE is_builtin = 0"
    ).fetchall()
    now = utc_now_iso()
    for row in rows:
        raw_json = row["prompts_json"] or "{}"
        try:
            parsed = json.loads(raw_json)
        except Exception:
            continue
        if not isinstance(parsed, dict):
            continue

        compacted: dict[str, str] = {}
        for key, val in parsed.items():
            if key not in preset_key_set or not isinstance(val, str):
                continue
            if val != FACTORY_DEFAULT_PROMPTS.get(key):
                compacted[key] = val

        if compacted != parsed:
            conn.execute(
                "UPDATE prompt_presets SET prompts_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(compacted), now, row["id"]),
            )


MIGRATION = MigrationSpec(
    version="0001_prompt_governance_and_system_prompts",
    name="Add system_prompt_overrides and compact prompt_presets to sparse overrides",
    up=_up,
    transactional=True,
)
