PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NULL,
    role TEXT NOT NULL DEFAULT 'user', -- 'user' | 'admin'
    active_theme_id TEXT NOT NULL DEFAULT 'builtin_scifi',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_login_at TEXT NULL,
    last_active_at TEXT NULL
);

CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);
CREATE INDEX IF NOT EXISTS idx_users_last_active ON users(role, last_active_at);

CREATE TABLE IF NOT EXISTS user_themes (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    config_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_user_themes_owner ON user_themes(owner_id);

CREATE TABLE IF NOT EXISTS user_passkeys (
    id TEXT PRIMARY KEY, -- credential_id (Base64URL)
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    friendly_name TEXT NOT NULL,
    public_key BLOB NOT NULL,
    sign_count INTEGER NOT NULL DEFAULT 0,
    transports_json TEXT NOT NULL DEFAULT '[]',
    aaguid TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    last_used_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_user_passkeys_user ON user_passkeys(user_id);

CREATE TABLE IF NOT EXISTS user_sessions (
    id TEXT PRIMARY KEY, -- SHA-256 hex digest of raw session token
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    user_agent TEXT NOT NULL DEFAULT '',
    ip_address TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    last_active_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_user_sessions_user ON user_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_user_sessions_last_active ON user_sessions(last_active_at);

CREATE TABLE IF NOT EXISTS prompt_presets (
    id TEXT PRIMARY KEY,
    owner_id TEXT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    is_builtin INTEGER NOT NULL DEFAULT 0,
    prompts_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_prompt_presets_owner ON prompt_presets(owner_id);

CREATE TABLE IF NOT EXISTS system_prompt_overrides (
    prompt_key TEXT PRIMARY KEY,
    template TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT NULL REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS user_model_settings (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    actor_profile_json TEXT NULL,
    clerk_profile_json TEXT NULL,
    working_memory_turns INTEGER NULL,
    active_prompt_preset_id TEXT NULL REFERENCES prompt_presets(id) ON DELETE SET NULL,
    max_scene_flags INTEGER NULL,
    agent_dispatch_mode TEXT NULL,
    persona_disclosure_mode TEXT NOT NULL DEFAULT 'llm_intent',
    clerk_mirrors_actor INTEGER NULL,
    min_working_memory_turns INTEGER NULL,
    lod_summary_chunks INTEGER NULL,
    lod_importance_bonus INTEGER NULL,
    zone2_budget_share_pct INTEGER NULL,
    recall_budget_prose_tokens INTEGER NULL,
    recall_budget_cognition_tokens INTEGER NULL,
    gm_model_role TEXT NULL,
    gm_temperature REAL NULL,
    gm_max_tokens INTEGER NULL,
    gm_tools_enabled INTEGER NULL,
    gm_reasoning_effort TEXT NULL,
    chapter_actor_profile_json TEXT NULL,
    chapter_max_tokens INTEGER NULL,
    chapter_context_size INTEGER NULL,
    chapter_temperature REAL NULL,
    model_routing_json TEXT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS worlds (
    id TEXT PRIMARY KEY,
    owner_id TEXT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    global_rules_json TEXT NOT NULL,
    unsupported_fields_json TEXT NOT NULL DEFAULT '{}',
    seed_key TEXT NULL,
    seed_version INTEGER NULL,
    seed_modified INTEGER NOT NULL DEFAULT 0,
    dismissed_seed_version INTEGER NULL,
    pending_deletion INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS media_assets (
    id TEXT PRIMARY KEY,
    owner_id TEXT NULL REFERENCES users(id) ON DELETE CASCADE,
    entity_scope TEXT NOT NULL CHECK (entity_scope IN ('character', 'persona', 'world', 'theme')),
    media_type TEXT NOT NULL CHECK (media_type IN ('image', 'video', 'audio')),
    role TEXT NOT NULL CHECK (role IN ('portrait', 'album', 'world_scene', 'linked_video', 'theme_bg')),
    filename TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    mime_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL DEFAULT 0,
    is_public INTEGER NOT NULL DEFAULT 0,
    seed_key TEXT NULL,
    parent_image_id TEXT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    duration_ms INTEGER NULL,
    width INTEGER NULL,
    height INTEGER NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_media_assets_owner ON media_assets(owner_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_media_assets_parent_image
    ON media_assets(parent_image_id)
    WHERE parent_image_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS world_media_links (
    world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
    media_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
    sort_order INTEGER NOT NULL DEFAULT 0,
    label_override TEXT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (world_id, media_id)
);

CREATE INDEX IF NOT EXISTS idx_world_media_links_media ON world_media_links(media_id);

CREATE TABLE IF NOT EXISTS location_containers (
    id TEXT PRIMARY KEY,
    world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
    created_at_turn_id TEXT NULL,
    parent_container_id TEXT NULL REFERENCES location_containers(id) ON DELETE CASCADE,
    depth INTEGER NOT NULL CHECK (depth BETWEEN 1 AND 4),
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    environmental_tags_json TEXT NOT NULL DEFAULT '[]',
    ui_x REAL NULL,
    ui_y REAL NULL,
    ghost_coords_json TEXT NOT NULL DEFAULT '{}',
    icon TEXT NULL,
    image_media_id TEXT NULL REFERENCES media_assets(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_location_containers_world ON location_containers(world_id);
CREATE INDEX IF NOT EXISTS idx_location_containers_parent ON location_containers(parent_container_id);

CREATE TABLE IF NOT EXISTS location_nodes (
    id TEXT PRIMARY KEY,
    world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
    created_at_turn_id TEXT NULL,
    superseded_at_turn_id TEXT NULL,
    container_id TEXT NULL REFERENCES location_containers(id) ON DELETE SET NULL,
    is_entry_exit INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL,
    summary TEXT NOT NULL,
    description TEXT NOT NULL,
    environmental_tags_json TEXT NOT NULL DEFAULT '[]',
    is_starting_location INTEGER NOT NULL DEFAULT 0,
    is_character_starting_location INTEGER NOT NULL DEFAULT 0,
    starting_message TEXT NOT NULL DEFAULT '',
    ui_x REAL NULL,
    ui_y REAL NULL,
    icon TEXT NULL,
    image_media_id TEXT NULL REFERENCES media_assets(id) ON DELETE SET NULL,
    anchor_location_id TEXT NULL
);

CREATE INDEX IF NOT EXISTS idx_location_nodes_world ON location_nodes(world_id);
CREATE INDEX IF NOT EXISTS idx_location_nodes_container ON location_nodes(world_id, container_id);

CREATE TABLE IF NOT EXISTS location_props (
    id TEXT PRIMARY KEY,
    world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
    location_id TEXT NOT NULL REFERENCES location_nodes(id) ON DELETE CASCADE,
    campaign_id TEXT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK(length(trim(name)) >= 1),
    note TEXT NOT NULL DEFAULT '',
    directives TEXT NOT NULL DEFAULT '',
    flags_json TEXT NOT NULL DEFAULT '[]',
    lore_id TEXT NULL,
    unlocks_links_json TEXT NOT NULL DEFAULT '[]',
    is_hidden INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_location_props_world_loc ON location_props(world_id, location_id);
CREATE INDEX IF NOT EXISTS idx_location_props_loc_camp ON location_props(location_id, campaign_id);

CREATE TABLE IF NOT EXISTS location_edges (
    id TEXT PRIMARY KEY,
    world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
    from_location_id TEXT NOT NULL REFERENCES location_nodes(id) ON DELETE CASCADE,
    to_location_id TEXT NOT NULL REFERENCES location_nodes(id) ON DELETE CASCADE,
    direction_label TEXT NOT NULL,
    compass_direction TEXT NULL,
    distance_meters INTEGER NOT NULL DEFAULT 50,
    speed_modifier REAL NOT NULL DEFAULT 1.0,
    travel_mode TEXT NULL,
    obstacles_json TEXT NOT NULL DEFAULT '[]',
    is_blocked INTEGER NOT NULL DEFAULT 0,
    is_secret INTEGER NOT NULL DEFAULT 0,
    distance_mode TEXT NOT NULL DEFAULT 'flexible' CHECK(distance_mode IN ('flexible', 'locked', 'non_euclidean')),
    is_vertical INTEGER NOT NULL DEFAULT 0 CHECK(is_vertical IN (0, 1)),
    created_at_turn_id TEXT NULL,
    superseded_at_turn_id TEXT NULL
);

CREATE INDEX IF NOT EXISTS idx_location_edges_from ON location_edges(from_location_id);
CREATE INDEX IF NOT EXISTS idx_location_edges_world ON location_edges(world_id);

CREATE TABLE IF NOT EXISTS characters (
    id TEXT PRIMARY KEY,
    owner_id TEXT NULL REFERENCES users(id) ON DELETE CASCADE,
    world_id TEXT NULL REFERENCES worlds(id) ON DELETE SET NULL,
    character_scope TEXT NOT NULL DEFAULT 'library' CHECK (character_scope IN ('library', 'world_bundled', 'campaign_persona')),
    origin_campaign_id TEXT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    default_starting_location_id TEXT NULL REFERENCES location_nodes(id) ON DELETE SET NULL,
    default_routine_json TEXT NULL,
    address_aliases_json TEXT NOT NULL DEFAULT '[]',
    name TEXT NOT NULL,
    tagline TEXT NOT NULL,
    species TEXT NOT NULL DEFAULT 'Human',
    sex TEXT NOT NULL DEFAULT '',
    pronouns TEXT NOT NULL DEFAULT '',
    age TEXT NOT NULL DEFAULT '',
    age_is_secret INTEGER NOT NULL DEFAULT 0,
    character_bio TEXT NOT NULL DEFAULT '',
    physical_appearance TEXT NOT NULL DEFAULT '',
    build_and_height TEXT NOT NULL DEFAULT '',
    distinctive_features_json TEXT NOT NULL DEFAULT '[]',
    posture TEXT NOT NULL DEFAULT '',
    mannerisms_json TEXT NOT NULL DEFAULT '[]',
    modifications_json TEXT NOT NULL DEFAULT '[]',
    visual_aesthetic TEXT NOT NULL DEFAULT '',
    personality_traits_json TEXT NOT NULL DEFAULT '[]',
    core_persona TEXT NOT NULL,
    moral_code_json TEXT NOT NULL DEFAULT '[]',
    quirks_flaws_json TEXT NOT NULL DEFAULT '[]',
    communication_style_json TEXT NOT NULL DEFAULT '[]',
    initial_message TEXT NOT NULL DEFAULT '',
    equipped_json TEXT NOT NULL DEFAULT '[]',
    inventory_json TEXT NOT NULL DEFAULT '[]',
    voice_anchors_json TEXT NOT NULL DEFAULT '[]',
    baseline_psyche_json TEXT NOT NULL,
    memory_shards_json TEXT NOT NULL DEFAULT '[]',
    lore_entries_json TEXT NOT NULL DEFAULT '[]',
    pending_deletion INTEGER NOT NULL DEFAULT 0,
    tags_json TEXT NOT NULL DEFAULT '[]',
    creator TEXT NOT NULL DEFAULT '',
    creator_notes TEXT NOT NULL DEFAULT '',
    portraits_json TEXT NOT NULL DEFAULT '{}',
    gallery_json TEXT NOT NULL DEFAULT '[]',
    unsupported_fields_json TEXT NOT NULL DEFAULT '{}',
    seed_key TEXT NULL,
    seed_version INTEGER NULL,
    seed_modified INTEGER NOT NULL DEFAULT 0,
    dismissed_seed_version INTEGER NULL,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    CHECK (character_scope != 'world_bundled' OR world_id IS NOT NULL),
    CHECK (character_scope != 'campaign_persona' OR (origin_campaign_id IS NOT NULL AND world_id IS NULL)),
    CHECK (origin_campaign_id IS NULL OR character_scope IN ('world_bundled', 'campaign_persona'))
);

CREATE INDEX IF NOT EXISTS idx_characters_scope_world ON characters(character_scope, world_id, pending_deletion);
CREATE INDEX IF NOT EXISTS idx_characters_origin_campaign ON characters(origin_campaign_id);

CREATE TABLE IF NOT EXISTS character_versions (
    id TEXT PRIMARY KEY,
    character_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (character_id, version)
);

CREATE INDEX IF NOT EXISTS idx_char_versions_char ON character_versions(character_id, version DESC);

CREATE TABLE IF NOT EXISTS personas (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK(length(trim(name)) >= 1),
    tagline TEXT NOT NULL DEFAULT '',
    species TEXT NOT NULL DEFAULT 'Human',
    age TEXT NULL,
    age_is_secret INTEGER NOT NULL DEFAULT 1,
    sex TEXT NOT NULL DEFAULT '',
    pronouns TEXT NOT NULL DEFAULT '',
    persona_bio TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    build_and_height TEXT NOT NULL DEFAULT '',
    distinctive_features_json TEXT NOT NULL DEFAULT '[]',
    physical_appearance TEXT NOT NULL DEFAULT '',
    equipped_json TEXT NOT NULL DEFAULT '[]',
    inventory_json TEXT NOT NULL DEFAULT '[]',
    lore_entries_json TEXT NOT NULL DEFAULT '[]',
    portrait_url TEXT NULL,
    gallery_json TEXT NOT NULL DEFAULT '[]',
    unsupported_fields_json TEXT NOT NULL DEFAULT '{}',
    autonomous_profile_json TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_personas_owner ON personas(owner_id);

CREATE TABLE IF NOT EXISTS campaigns (
    id TEXT PRIMARY KEY,
    owner_id TEXT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE RESTRICT,
    character_id TEXT NULL REFERENCES characters(id) ON DELETE RESTRICT,
    persona_id TEXT NULL REFERENCES personas(id) ON DELETE SET NULL,
    persona_character_id TEXT NULL REFERENCES characters(id) ON DELETE SET NULL,
    active_pov_actor_id TEXT NULL REFERENCES characters(id) ON DELETE SET NULL,
    persona_snapshot_json TEXT NULL,
    active_leaf_turn_id TEXT NULL,
    prompt_preset_id TEXT NULL REFERENCES prompt_presets(id) ON DELETE SET NULL,
    world_settings_json TEXT NOT NULL DEFAULT '{"describe_on_first_visit": true, "unlock_lore": false, "auto_spawn_props_on_search_crit": false, "auto_extract_party_routines": false, "auto_extract_appointments": false}',
    pov_replay_mode TEXT NOT NULL DEFAULT 'replay',
    pov_cut_anchor_turn_id TEXT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS campaign_characters (
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    character_id TEXT NOT NULL REFERENCES characters(id) ON DELETE RESTRICT,
    joined_at_turn_id TEXT NULL,
    is_retired INTEGER NOT NULL DEFAULT 0,
    retired_at_turn_id TEXT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (campaign_id, character_id)
);

CREATE INDEX IF NOT EXISTS idx_campaign_characters_char ON campaign_characters(character_id);

CREATE TABLE IF NOT EXISTS campaign_character_memories (
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    character_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    memory_shards_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (campaign_id, character_id)
);

CREATE INDEX IF NOT EXISTS idx_campaign_char_memories ON campaign_character_memories(campaign_id, character_id);

CREATE TABLE IF NOT EXISTS lore_nodes (
    id TEXT PRIMARY KEY,
    world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
    location_id TEXT NULL REFERENCES location_nodes(id) ON DELETE CASCADE,
    container_id TEXT NULL REFERENCES location_containers(id) ON DELETE CASCADE,
    campaign_id TEXT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    created_at_turn_id TEXT NULL,
    origin_lore_id TEXT NULL,
    is_major_event INTEGER NOT NULL DEFAULT 0,
    event_timestamp TEXT NULL CHECK(event_timestamp IS NULL OR length(trim(event_timestamp)) <= 64),
    title TEXT NOT NULL CHECK(length(trim(title)) >= 1),
    category TEXT NOT NULL CHECK(
        category IN ('history', 'culture', 'faction', 'figure', 'rumor', 'threat', 'artifact', 'secret')
        AND ((location_id IS NOT NULL OR container_id IS NOT NULL) OR category != 'secret')
        AND (location_id IS NULL OR category NOT IN ('artifact', 'figure', 'threat'))
        AND (container_id IS NULL OR category NOT IN ('artifact', 'figure', 'threat'))
        AND (location_id IS NULL OR container_id IS NULL)
    ),
    content TEXT NOT NULL CHECK(length(trim(content)) >= 1),
    entity_tags_json TEXT NOT NULL CHECK(
        json_valid(entity_tags_json)
        AND json_type(entity_tags_json) = 'array'
        AND json_array_length(entity_tags_json) >= 1
        AND entity_tags_json NOT LIKE '%""%'
    )
);

CREATE INDEX IF NOT EXISTS idx_lore_nodes_world ON lore_nodes(world_id);
CREATE INDEX IF NOT EXISTS idx_lore_nodes_world_scope ON lore_nodes(world_id, location_id, campaign_id);
CREATE INDEX IF NOT EXISTS idx_lore_nodes_location_campaign ON lore_nodes(location_id, campaign_id);
CREATE INDEX IF NOT EXISTS idx_lore_nodes_container ON lore_nodes(container_id, campaign_id);
CREATE INDEX IF NOT EXISTS idx_lore_nodes_campaign_turn ON lore_nodes(campaign_id, created_at_turn_id);

CREATE TABLE IF NOT EXISTS campaign_location_lore_overrides (
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    location_id TEXT NOT NULL REFERENCES location_nodes(id) ON DELETE CASCADE,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (campaign_id, location_id)
);

CREATE TABLE IF NOT EXISTS campaign_container_lore_overrides (
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    container_id TEXT NOT NULL REFERENCES location_containers(id) ON DELETE CASCADE,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (campaign_id, container_id)
);

CREATE TABLE IF NOT EXISTS turn_nodes (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    parent_turn_id TEXT NULL REFERENCES turn_nodes(id) ON DELETE CASCADE,
    depth_index INTEGER NOT NULL DEFAULT 0,
    user_message TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    pov_actor_id TEXT NULL REFERENCES characters(id) ON DELETE RESTRICT,
    raw_prose TEXT NOT NULL,
    original_raw_prose TEXT NULL,
    cognition_json TEXT NOT NULL,
    cognitions_json TEXT NULL,
    whispers_json TEXT NULL,
    pre_turn_json TEXT NOT NULL,
    post_turn_json TEXT NULL,
    recalled_items_json TEXT NOT NULL DEFAULT '[]',
    telemetry_json TEXT NULL,
    routing_json TEXT NULL,
    is_bookmarked INTEGER NOT NULL DEFAULT 0,
    user_note TEXT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_turn_nodes_campaign ON turn_nodes(campaign_id);
CREATE INDEX IF NOT EXISTS idx_turn_nodes_parent ON turn_nodes(parent_turn_id);

CREATE TABLE IF NOT EXISTS world_state_snapshots (
    turn_id TEXT PRIMARY KEY REFERENCES turn_nodes(id) ON DELETE CASCADE,
    world_timestamp TEXT NOT NULL,
    active_location_id TEXT NOT NULL REFERENCES location_nodes(id),
    scene_flags_json TEXT NOT NULL DEFAULT '[]',
    campaign_elapsed_minutes INTEGER NOT NULL DEFAULT 0,
    visited_location_ids_json TEXT NOT NULL DEFAULT '[]',
    visited_container_ids_json TEXT NOT NULL DEFAULT '[]',
    revealed_lore_ids_json TEXT NOT NULL DEFAULT '[]',
    revealed_edge_ids_json TEXT NOT NULL DEFAULT '[]',
    edge_block_overrides_json TEXT NOT NULL DEFAULT '{}',
    revealed_prop_ids_json TEXT NOT NULL DEFAULT '[]',
    claimed_prop_ids_json TEXT NOT NULL DEFAULT '[]',
    spawned_props_json TEXT NOT NULL DEFAULT '[]',
    location_search_last_turn_depth_json TEXT NOT NULL DEFAULT '{}',
    auto_spawned_prop_location_ids_json TEXT NOT NULL DEFAULT '[]',
    parties_json TEXT NOT NULL DEFAULT '[]',
    met_character_ids_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS campaign_lore_tombstones (
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    turn_id TEXT NOT NULL REFERENCES turn_nodes(id) ON DELETE CASCADE,
    lore_id TEXT NOT NULL,
    PRIMARY KEY (campaign_id, turn_id, lore_id)
);

CREATE INDEX IF NOT EXISTS idx_campaign_lore_tombstones_campaign ON campaign_lore_tombstones(campaign_id, turn_id);

CREATE TABLE IF NOT EXISTS campaign_spatial_overrides (
    turn_id TEXT NOT NULL REFERENCES turn_nodes(id) ON DELETE CASCADE,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('location', 'container')),
    entity_id TEXT NOT NULL,
    parent_id TEXT NULL,
    is_entry_exit INTEGER NULL,
    ui_x REAL NULL,
    ui_y REAL NULL,
    icon TEXT NULL,
    metadata_override_json TEXT NULL,
    PRIMARY KEY (turn_id, entity_type, entity_id)
);

CREATE INDEX IF NOT EXISTS idx_campaign_spatial_overrides_campaign ON campaign_spatial_overrides(campaign_id, turn_id);

CREATE TABLE IF NOT EXISTS character_states (
    turn_id TEXT NOT NULL REFERENCES turn_nodes(id) ON DELETE CASCADE,
    character_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    current_location_id TEXT NOT NULL REFERENCES location_nodes(id),
    mood_label TEXT NOT NULL,
    valence REAL NOT NULL DEFAULT 0.0,
    arousal REAL NOT NULL DEFAULT 0.4,
    active_want TEXT NOT NULL,
    active_plan TEXT NOT NULL,
    relationship_notes_json TEXT NOT NULL DEFAULT '{}',
    equipped_json TEXT NOT NULL DEFAULT '[]',
    inventory_json TEXT NOT NULL DEFAULT '[]',
    unlocked_persona_keys_json TEXT NOT NULL DEFAULT '[]',
    persona_knowledge_provenance_json TEXT NOT NULL DEFAULT '{}',
    affective_state_json TEXT NOT NULL DEFAULT '{}',
    physical_stance TEXT NOT NULL DEFAULT 'unspecified',
    physical_context TEXT NOT NULL DEFAULT '',
    arc_objective_json TEXT NULL,
    movement_plan_json TEXT NULL,
    join_meta_json TEXT NULL,
    bypass_blocked_links_json TEXT NOT NULL DEFAULT '[]',
    discovered_state_json TEXT NOT NULL DEFAULT '{}',
    actor_disclosures_json TEXT NOT NULL DEFAULT '{}',
    actor_disclosure_provenance_json TEXT NOT NULL DEFAULT '{}',
    autonomy_stance TEXT NOT NULL DEFAULT 'autonomous',
    handover_seeded_at_turn_id TEXT NULL,
    paused_transit_from_location_id TEXT NULL,
    PRIMARY KEY (turn_id, character_id)
);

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
);

CREATE INDEX IF NOT EXISTS idx_pov_handover_cache_turn ON pov_handover_cache(turn_id);

CREATE TABLE IF NOT EXISTS turn_pov_views (
    turn_id TEXT NOT NULL REFERENCES turn_nodes(id) ON DELETE CASCADE,
    viewer_actor_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    witness_mode TEXT NOT NULL CHECK (witness_mode IN ('native', 'witnessed', 'unwitnessed')),
    pov_prose TEXT NULL,
    pov_action_summary TEXT NULL,
    source_hash TEXT NOT NULL,
    prompt_version INTEGER NOT NULL DEFAULT 1,
    model_name TEXT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (turn_id, viewer_actor_id)
);

CREATE INDEX IF NOT EXISTS idx_turn_pov_views_viewer ON turn_pov_views(viewer_actor_id, turn_id);

CREATE TABLE IF NOT EXISTS persona_turn_states (
    turn_id TEXT PRIMARY KEY REFERENCES turn_nodes(id) ON DELETE CASCADE,
    equipped_json TEXT NOT NULL DEFAULT '[]',
    inventory_json TEXT NOT NULL DEFAULT '[]',
    physical_stance TEXT NOT NULL DEFAULT 'unspecified',
    physical_context TEXT NOT NULL DEFAULT '',
    player_bypass_blocked_links_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS episodic_chunks (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    start_turn_depth INTEGER NOT NULL,
    end_turn_depth INTEGER NOT NULL,
    leaf_turn_id TEXT NOT NULL REFERENCES turn_nodes(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    synopsis_text TEXT NOT NULL DEFAULT '',
    summary_text TEXT NOT NULL,
    keywords_json TEXT NOT NULL DEFAULT '[]',
    witness_character_ids_json TEXT NOT NULL DEFAULT '[]',
    salience_score INTEGER NOT NULL DEFAULT 5,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_episodic_chunks_campaign ON episodic_chunks(campaign_id);

CREATE TABLE IF NOT EXISTS vector_entries (
    id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL, -- 'lore' | 'location_lore' | 'container_lore' | 'character_shard' | 'episodic_chunk' | 'turn_verbatim'
    world_id TEXT NULL,
    location_id TEXT NULL,
    container_id TEXT NULL,
    character_id TEXT NULL,
    campaign_id TEXT NULL,
    anchor_turn_id TEXT NULL,  -- NULL for static lore/character shards; set for branch-bound episodic/clerk/location memories
    superseded_at_turn_id TEXT NULL, -- Legacy scalar turn ID where this entry was superseded or compacted on a branch
    superseded_at_turn_ids_json TEXT NULL, -- JSON array of turn IDs where this entry was superseded or compacted (branch-safe)
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    keywords_json TEXT NOT NULL DEFAULT '[]',
    embedding_blob BLOB NOT NULL,
    embedding_fingerprint TEXT NULL, -- NULL = legacy row, treated as current
    emotional_weight REAL NULL -- Optional normalized affect weight (0..1) for character_shard salience tie-breaking
);

CREATE INDEX IF NOT EXISTS idx_vector_entries_scope ON vector_entries(world_id, character_id, campaign_id);
CREATE INDEX IF NOT EXISTS idx_vector_entries_location ON vector_entries(world_id, location_id, campaign_id);
CREATE INDEX IF NOT EXISTS idx_vector_entries_container ON vector_entries(world_id, container_id, campaign_id);
CREATE INDEX IF NOT EXISTS idx_vector_entries_campaign_source ON vector_entries(campaign_id, source_type);
CREATE INDEX IF NOT EXISTS idx_vector_entries_source_char ON vector_entries(source_type, character_id);

CREATE TABLE IF NOT EXISTS user_notes (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    tags_json TEXT NOT NULL DEFAULT '[]',
    is_starred INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_user_notes_owner ON user_notes(owner_id);
CREATE INDEX IF NOT EXISTS idx_user_notes_starred ON user_notes(owner_id, is_starred);
CREATE INDEX IF NOT EXISTS idx_user_notes_updated ON user_notes(owner_id, updated_at);

CREATE TABLE IF NOT EXISTS staged_character_ownership (
    character_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_staged_char_user ON staged_character_ownership(user_id);

CREATE TABLE IF NOT EXISTS webauthn_challenges (
    challenge_id TEXT PRIMARY KEY,
    challenge_bytes BLOB NOT NULL,
    rp_id TEXT NOT NULL,
    origin TEXT NOT NULL,
    user_id TEXT NULL REFERENCES users(id) ON DELETE CASCADE,
    friendly_name TEXT NOT NULL DEFAULT '',
    replace_credential_id TEXT NULL,
    created_at_epoch REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_webauthn_challenges_epoch ON webauthn_challenges(created_at_epoch);



-- Key/value metadata for one-shot migrations and counters (e.g. providers_seeded_v1)
CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- LLM providers: system-scope (admin managed, shared) and user-scope (private, BYOP)
CREATE TABLE IF NOT EXISTS providers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    type TEXT NOT NULL,
    scope TEXT NOT NULL CHECK (scope IN ('system', 'user')),
    owner_id TEXT NULL REFERENCES users(id) ON DELETE CASCADE,
    color TEXT NOT NULL DEFAULT 'neutral',
    is_enabled INTEGER NOT NULL DEFAULT 1,
    settings_json TEXT NOT NULL,
    secret_enc BLOB NULL,
    credential_storage TEXT NOT NULL DEFAULT 'server' CHECK (credential_storage IN ('server', 'browser')),
    network_restricted INTEGER NOT NULL DEFAULT 0,
    cached_models_json TEXT NULL,
    models_hash TEXT NULL,
    last_probed_at TEXT NULL,
    last_error_code TEXT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK ((scope = 'system' AND owner_id IS NULL) OR (scope = 'user' AND owner_id IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_providers_system_name ON providers(name_key) WHERE scope = 'system';
CREATE UNIQUE INDEX IF NOT EXISTS ux_providers_user_name ON providers(owner_id, name_key) WHERE scope = 'user';
CREATE INDEX IF NOT EXISTS idx_providers_owner ON providers(owner_id);

-- Chloromancer background housekeeping run history
CREATE TABLE IF NOT EXISTS chloromancer_runs (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL,
    trigger TEXT NOT NULL, -- 'scheduled' | 'manual'
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    status TEXT NOT NULL, -- 'ok' | 'skipped' | 'error'
    items_affected INTEGER NOT NULL DEFAULT 0,
    details_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_chloromancer_runs_job_started
    ON chloromancer_runs(job_id, started_at DESC);

-- Admin communication messages (login, home, or both)
CREATE TABLE IF NOT EXISTS admin_messages (
    id TEXT PRIMARY KEY,
    revision INTEGER NOT NULL DEFAULT 1,
    placement TEXT NOT NULL CHECK (placement IN ('login', 'home', 'both')),
    title TEXT NOT NULL CHECK (length(trim(title)) >= 1),
    message TEXT NOT NULL CHECK (length(trim(message)) >= 1),
    urgency TEXT NOT NULL DEFAULT 'info' CHECK (urgency IN ('info', 'warning', 'critical')),
    dismissable INTEGER NOT NULL DEFAULT 1 CHECK (dismissable IN (0, 1)),
    starts_at TEXT NULL,
    expires_at TEXT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT NULL
);
CREATE INDEX IF NOT EXISTS idx_admin_messages_active
    ON admin_messages(deleted_at, urgency, sort_order, created_at);
CREATE INDEX IF NOT EXISTS idx_admin_messages_purge
    ON admin_messages(deleted_at, expires_at);

-- Out-of-character Neuromancer GM Talk messages (branch-safe via anchor_turn_id)
CREATE TABLE IF NOT EXISTS gm_chat_messages (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    anchor_turn_id TEXT NULL REFERENCES turn_nodes(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    mentions_json TEXT NOT NULL DEFAULT '[]',
    sources_json TEXT NOT NULL DEFAULT '[]',
    proposals_json TEXT NOT NULL DEFAULT '[]',
    movement_proposals_json TEXT NOT NULL DEFAULT '[]',
    chapter_proposals_json TEXT NOT NULL DEFAULT '[]',
    spatial_access_proposals_json TEXT NOT NULL DEFAULT '[]',
    character_proposals_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gm_chat_messages_campaign
    ON gm_chat_messages(campaign_id, anchor_turn_id, created_at);

-- Out-of-campaign Workspace Neuromancer assistant messages (user-scoped)
CREATE TABLE IF NOT EXISTS workspace_gm_messages (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    active_context_json TEXT NULL,
    mentions_json TEXT NOT NULL DEFAULT '[]',
    sources_json TEXT NOT NULL DEFAULT '[]',
    proposals_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workspace_gm_messages_user_created
    ON workspace_gm_messages(user_id, created_at ASC);

-- User-defined story chapters anchored to contiguous branch turn spans
CREATE TABLE IF NOT EXISTS campaign_chapters (
    id TEXT PRIMARY KEY,
    campaign_id TEXT NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    start_turn_id TEXT NOT NULL REFERENCES turn_nodes(id) ON DELETE CASCADE,
    end_turn_id TEXT NOT NULL REFERENCES turn_nodes(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    novel_prose TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'generating', 'ready', 'error')),
    error_message TEXT NULL,
    user_edited INTEGER NOT NULL DEFAULT 0,
    pov_mode TEXT NOT NULL DEFAULT 'third_person' CHECK (pov_mode IN ('third_person', 'first_person', 'second_person')),
    length_preset TEXT NOT NULL DEFAULT 'standard' CHECK (length_preset IN ('concise', 'standard', 'detailed')),
    steering_note TEXT NOT NULL DEFAULT '',
    prose_model_name TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_campaign_chapters_campaign
    ON campaign_chapters(campaign_id);
CREATE INDEX IF NOT EXISTS idx_campaign_chapters_end_turn
    ON campaign_chapters(campaign_id, end_turn_id);

-- Archived completed & missed dated appointments (branch-safe via created_at_turn_id)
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
);
CREATE INDEX IF NOT EXISTS idx_appt_history_campaign_turn
    ON campaign_appointment_history(campaign_id, created_at_turn_id);

-- Versioned SQLite migration registry (append-only numbered migrations under backend/app/db/migrations/versions/)
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
);
