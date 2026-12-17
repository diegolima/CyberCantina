"""Declarative idempotent baseline column and index reconciler."""

from __future__ import annotations

import sqlite3

LEGACY_COLUMN_PATCHES: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "worlds",
        (
            ("pending_deletion", "INTEGER NOT NULL DEFAULT 0"),
            ("owner_id", "TEXT NULL REFERENCES users(id) ON DELETE CASCADE"),
            ("unsupported_fields_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("seed_key", "TEXT NULL"),
            ("seed_version", "INTEGER NULL"),
            ("seed_modified", "INTEGER NOT NULL DEFAULT 0"),
            ("dismissed_seed_version", "INTEGER NULL"),
        ),
    ),
    (
        "world_media_links",
        (
            ("label_override", "TEXT NULL"),
        ),
    ),
    (
        "characters",
        (
            ("pending_deletion", "INTEGER NOT NULL DEFAULT 0"),
            ("owner_id", "TEXT NULL REFERENCES users(id) ON DELETE CASCADE"),
            ("tags_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("creator", "TEXT NOT NULL DEFAULT ''"),
            ("creator_notes", "TEXT NOT NULL DEFAULT ''"),
            ("portraits_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("gallery_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("seed_key", "TEXT NULL"),
            ("seed_version", "INTEGER NULL"),
            ("seed_modified", "INTEGER NOT NULL DEFAULT 0"),
            ("dismissed_seed_version", "INTEGER NULL"),
            ("version", "INTEGER NOT NULL DEFAULT 1"),
            ("physical_appearance", "TEXT NOT NULL DEFAULT ''"),
            ("initial_message", "TEXT NOT NULL DEFAULT ''"),
            ("equipped_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("inventory_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("species", "TEXT NOT NULL DEFAULT 'Human'"),
            ("sex", "TEXT NOT NULL DEFAULT ''"),
            ("pronouns", "TEXT NOT NULL DEFAULT ''"),
            ("age", "TEXT NOT NULL DEFAULT ''"),
            ("character_bio", "TEXT NOT NULL DEFAULT ''"),
            ("build_and_height", "TEXT NOT NULL DEFAULT ''"),
            ("distinctive_features_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("posture", "TEXT NOT NULL DEFAULT ''"),
            ("mannerisms_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("modifications_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("visual_aesthetic", "TEXT NOT NULL DEFAULT ''"),
            ("personality_traits_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("moral_code_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("quirks_flaws_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("communication_style_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("unsupported_fields_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("character_scope", "TEXT NOT NULL DEFAULT 'library'"),
            ("origin_campaign_id", "TEXT NULL"),
            ("address_aliases_json", "TEXT NOT NULL DEFAULT '[]'"),
        ),
    ),
    (
        "campaigns",
        (
            ("owner_id", "TEXT NULL REFERENCES users(id) ON DELETE CASCADE"),
            ("prompt_preset_id", "TEXT NULL REFERENCES prompt_presets(id) ON DELETE SET NULL"),
            ("persona_id", "TEXT NULL REFERENCES personas(id) ON DELETE SET NULL"),
            ("persona_snapshot_json", "TEXT NULL"),
            ("world_settings_json", "TEXT NOT NULL DEFAULT '{\"describe_on_first_visit\": true}'"),
        ),
    ),
    (
        "personas",
        (
            ("tagline", "TEXT NOT NULL DEFAULT ''"),
            ("species", "TEXT NOT NULL DEFAULT 'Human'"),
            ("sex", "TEXT NOT NULL DEFAULT ''"),
            ("pronouns", "TEXT NOT NULL DEFAULT ''"),
            ("persona_bio", "TEXT NOT NULL DEFAULT ''"),
            ("tags_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("build_and_height", "TEXT NOT NULL DEFAULT ''"),
            ("distinctive_features_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("portrait_url", "TEXT NULL"),
            ("gallery_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("unsupported_fields_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("autonomous_profile_json", "TEXT NULL"),
        ),
    ),
    (
        "user_model_settings",
        (
            ("active_prompt_preset_id", "TEXT NULL REFERENCES prompt_presets(id) ON DELETE SET NULL"),
            ("max_scene_flags", "INTEGER NULL"),
            ("agent_dispatch_mode", "TEXT NULL"),
            ("clerk_mirrors_actor", "INTEGER NULL"),
            ("persona_disclosure_mode", "TEXT NOT NULL DEFAULT 'llm_intent'"),
            ("min_working_memory_turns", "INTEGER NULL"),
            ("lod_summary_chunks", "INTEGER NULL"),
            ("lod_importance_bonus", "INTEGER NULL"),
            ("zone2_budget_share_pct", "INTEGER NULL"),
            ("recall_budget_prose_tokens", "INTEGER NULL"),
            ("recall_budget_cognition_tokens", "INTEGER NULL"),
            ("gm_model_role", "TEXT NULL"),
            ("gm_temperature", "REAL NULL"),
            ("gm_max_tokens", "INTEGER NULL"),
            ("gm_tools_enabled", "INTEGER NULL"),
            ("gm_reasoning_effort", "TEXT NULL"),
            ("chapter_max_tokens", "INTEGER NULL"),
            ("chapter_context_size", "INTEGER NULL"),
            ("chapter_temperature", "REAL NULL"),
            ("model_routing_json", "TEXT NULL"),
        ),
    ),
    (
        "gm_chat_messages",
        (
            ("proposals_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("movement_proposals_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("chapter_proposals_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("spatial_access_proposals_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("character_proposals_json", "TEXT NOT NULL DEFAULT '[]'"),
        ),
    ),
    (
        "turn_nodes",
        (
            ("cognitions_json", "TEXT NULL"),
            ("whispers_json", "TEXT NULL"),
            ("telemetry_json", "TEXT NULL"),
            ("routing_json", "TEXT NULL"),
            ("is_bookmarked", "INTEGER NOT NULL DEFAULT 0"),
            ("user_note", "TEXT NULL"),
        ),
    ),
    (
        "world_state_snapshots",
        (
            ("campaign_elapsed_minutes", "INTEGER NOT NULL DEFAULT 0"),
            ("visited_location_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("visited_container_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("parties_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("revealed_lore_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("revealed_edge_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("edge_block_overrides_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("revealed_prop_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("claimed_prop_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("spawned_props_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("location_search_last_turn_depth_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("auto_spawned_prop_location_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("met_character_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
        ),
    ),
    (
        "location_containers",
        (
            ("created_at_turn_id", "TEXT NULL"),
            ("ui_x", "REAL NULL"),
            ("ui_y", "REAL NULL"),
            ("icon", "TEXT NULL"),
            ("image_media_id", "TEXT NULL REFERENCES media_assets(id) ON DELETE SET NULL"),
            ("ghost_coords_json", "TEXT NOT NULL DEFAULT '{}'"),
        ),
    ),
    (
        "character_states",
        (
            ("equipped_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("inventory_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("unlocked_persona_keys_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("persona_knowledge_provenance_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("affective_state_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("physical_stance", "TEXT NOT NULL DEFAULT 'unspecified'"),
            ("physical_context", "TEXT NOT NULL DEFAULT ''"),
            ("arc_objective_json", "TEXT NULL"),
            ("movement_plan_json", "TEXT NULL"),
            ("join_meta_json", "TEXT NULL"),
        ),
    ),
    (
        "persona_turn_states",
        (
            ("physical_stance", "TEXT NOT NULL DEFAULT 'unspecified'"),
            ("physical_context", "TEXT NOT NULL DEFAULT ''"),
            ("player_bypass_blocked_links_json", "TEXT NOT NULL DEFAULT '[]'"),
        ),
    ),
    (
        "location_props",
        (
            ("unlocks_links_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("directives", "TEXT NOT NULL DEFAULT ''"),
        ),
    ),
    (
        "location_nodes",
        (
            ("starting_message", "TEXT NOT NULL DEFAULT ''"),
            ("superseded_at_turn_id", "TEXT NULL"),
            ("ui_x", "REAL NULL"),
            ("ui_y", "REAL NULL"),
            ("icon", "TEXT NULL"),
            ("image_media_id", "TEXT NULL REFERENCES media_assets(id) ON DELETE SET NULL"),
            ("anchor_location_id", "TEXT NULL"),
            ("is_character_starting_location", "INTEGER NOT NULL DEFAULT 0"),
        ),
    ),
    (
        "location_edges",
        (
            ("compass_direction", "TEXT NULL"),
            ("superseded_at_turn_id", "TEXT NULL"),
        ),
    ),
    (
        "vector_entries",
        (
            ("superseded_at_turn_id", "TEXT NULL"),
            ("superseded_at_turn_ids_json", "TEXT NULL"),
        ),
    ),
    (
        "episodic_chunks",
        (
            ("title", "TEXT NOT NULL DEFAULT ''"),
            ("synopsis_text", "TEXT NOT NULL DEFAULT ''"),
            ("keywords_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("witness_character_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("salience_score", "INTEGER NOT NULL DEFAULT 5"),
        ),
    ),
    (
        "providers",
        (
            (
                "credential_storage",
                "TEXT NOT NULL DEFAULT 'server' CHECK (credential_storage IN ('server', 'browser'))",
            ),
        ),
    ),
)

# Indexes historically created by schema_init.py that are not yet declared in schema.sql
LEGACY_INDEX_SQL: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_worlds_owner ON worlds(owner_id)",
    "CREATE INDEX IF NOT EXISTS idx_worlds_owner_seed ON worlds(owner_id, seed_key, pending_deletion)",
    "CREATE INDEX IF NOT EXISTS idx_characters_owner ON characters(owner_id)",
    "CREATE INDEX IF NOT EXISTS idx_characters_owner_seed ON characters(owner_id, seed_key, pending_deletion)",
    "CREATE INDEX IF NOT EXISTS idx_campaigns_owner ON campaigns(owner_id)",
    "CREATE INDEX IF NOT EXISTS idx_campaigns_persona ON campaigns(persona_id)",
)


def reconcile_baseline_columns_and_indexes(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """Idempotently add missing columns & legacy indexes, returning newly added columns per table."""
    added_columns: dict[str, set[str]] = {}
    for table_name, columns in LEGACY_COLUMN_PATCHES:
        existing = {
            r["name"] for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
        }
        if not existing:
            continue
        newly_added: set[str] = set()
        for col_name, col_ddl in columns:
            if col_name not in existing:
                conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_ddl}")
                existing.add(col_name)
                newly_added.add(col_name)
        if newly_added:
            added_columns[table_name] = newly_added

    for index_sql in LEGACY_INDEX_SQL:
        conn.execute(index_sql)
    return added_columns
