"""Tests for Increment #1: unified actors, m0014 migration, fog-of-war seeding, and ZCC round-trips."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sqlite3
import zipfile

import pytest

from app.db.repository import (
    ActivePovRemovalForbiddenError,
    CantinaRepository,
    PersonaRemovalForbiddenError,
)
from app.db.repos.fog_of_war import seed_character_discovered_state
from app.db.repos.spatial_access_helpers import write_player_bypass_links_conn
from app.schemas.actor_identity import (
    merge_actor_disclosure_maps,
    resolve_legacy_actor_id,
    resolve_legacy_actor_id_list,
    resolve_legacy_actor_key_map,
    resolve_legacy_party_record,
    resolve_turn_pov_actor_id,
)
from app.schemas.character import (
    BaselinePsyche,
    CharacterDiscoveredState,
    CharacterRecord,
    CharacterWizardDraft,
    CognitionBlock,
    ItemInstance,
    PersonaLoreEntry,
)
from app.schemas.import_export import ImportCommitRequest
from app.schemas.party import (
    AppointmentAttendee,
    AppointmentEntry,
    CharacterDefaultRoutineSpec,
    MovementPlan,
    PartyRecord,
    RoutineEntry,
)
from app.schemas.persona import PersonaCreatePayload, PersonaItemInstance
from app.schemas.spatial_links import MovementLinkOverride
from app.schemas.turn import (
    CampaignWorldSettings,
    PostTurnStateDelta,
    PreTurnAnalysis,
    WorldStateSnapshot,
)
from app.schemas.world import (
    LocationContainer,
    LocationEdgeDraft,
    LocationNodeDraft,
    WorldGlobalRules,
    WorldUpdatePayload,
    WorldWizardDraft,
)
from app.services.import_export_service import (
    _inspect_zcc_archive,
    build_campaign_zcc_export_to_file,
    commit_staged_import,
)
from tests.factories import (
    seed_campaign,
    seed_character,
    seed_user,
    seed_world,
)


def make_baseline_psyche() -> BaselinePsyche:
    return BaselinePsyche(
        mood_label="Calm",
        core_drive="Survive",
        core_fear="Betrayal",
        default_want="Observe",
        default_plan="Stay alert.",
    )


def test_m0014_upgrade_on_legacy_pre_m0014_db_and_trigger_guards(tmp_path: Path) -> None:
    """Upgrading a pre-m0014 database adds columns/triggers cleanly and preserves rows."""
    db_file = tmp_path / "legacy_pre_m0014.db"
    conn = sqlite3.connect(db_file)
    conn.executescript(
        """
        PRAGMA foreign_keys = OFF;
        CREATE TABLE users (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            display_name TEXT NOT NULL,
            password_hash TEXT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE worlds (
            id TEXT PRIMARY KEY,
            owner_id TEXT NULL,
            name TEXT NOT NULL,
            global_rules_json TEXT NOT NULL,
            pending_deletion INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE location_nodes (
            id TEXT PRIMARY KEY,
            world_id TEXT NOT NULL,
            created_at_turn_id TEXT NULL,
            superseded_at_turn_id TEXT NULL,
            container_id TEXT NULL,
            is_entry_exit INTEGER NOT NULL DEFAULT 0,
            name TEXT NOT NULL,
            summary TEXT NOT NULL,
            description TEXT NOT NULL,
            environmental_tags_json TEXT NOT NULL DEFAULT '[]',
            is_starting_location INTEGER NOT NULL DEFAULT 0,
            is_character_starting_location INTEGER NOT NULL DEFAULT 0,
            starting_message TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE characters (
            id TEXT PRIMARY KEY,
            owner_id TEXT NULL,
            world_id TEXT NULL,
            character_scope TEXT NOT NULL DEFAULT 'library' CHECK (character_scope IN ('library', 'world_bundled')),
            origin_campaign_id TEXT NULL,
            name TEXT NOT NULL,
            tagline TEXT NOT NULL,
            age TEXT NOT NULL DEFAULT '',
            core_persona TEXT NOT NULL,
            baseline_psyche_json TEXT NOT NULL,
            pending_deletion INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE personas (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL,
            name TEXT NOT NULL,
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
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE campaigns (
            id TEXT PRIMARY KEY,
            owner_id TEXT NULL,
            name TEXT NOT NULL,
            world_id TEXT NOT NULL,
            character_id TEXT NULL,
            persona_id TEXT NULL,
            persona_snapshot_json TEXT NULL,
            active_leaf_turn_id TEXT NULL,
            world_settings_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );
        CREATE TABLE campaign_characters (
            campaign_id TEXT NOT NULL,
            character_id TEXT NOT NULL,
            joined_at_turn_id TEXT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (campaign_id, character_id)
        );
        CREATE TABLE turn_nodes (
            id TEXT PRIMARY KEY,
            campaign_id TEXT NOT NULL,
            parent_turn_id TEXT NULL,
            depth_index INTEGER NOT NULL DEFAULT 0,
            user_message TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            raw_prose TEXT NOT NULL,
            cognition_json TEXT NOT NULL,
            pre_turn_json TEXT NOT NULL,
            post_turn_json TEXT NULL,
            recalled_items_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        );
        CREATE TABLE world_state_snapshots (
            turn_id TEXT PRIMARY KEY,
            world_timestamp TEXT NOT NULL,
            active_location_id TEXT NOT NULL,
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
        CREATE TABLE persona_turn_states (
            turn_id TEXT PRIMARY KEY,
            equipped_json TEXT NOT NULL DEFAULT '[]',
            inventory_json TEXT NOT NULL DEFAULT '[]',
            physical_stance TEXT NOT NULL DEFAULT 'unspecified',
            physical_context TEXT NOT NULL DEFAULT '',
            player_bypass_blocked_links_json TEXT NOT NULL DEFAULT '[]'
        );
        CREATE TABLE character_states (
            turn_id TEXT NOT NULL,
            character_id TEXT NOT NULL,
            current_location_id TEXT NOT NULL,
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
            movement_plan_json TEXT NULL,
            PRIMARY KEY (turn_id, character_id)
        );
        CREATE TABLE campaign_appointment_history (
            id TEXT PRIMARY KEY,
            campaign_id TEXT NOT NULL,
            created_at_turn_id TEXT NOT NULL,
            unit_kind TEXT NOT NULL,
            unit_id TEXT NOT NULL,
            appointment_id TEXT NOT NULL,
            group_id TEXT NULL,
            outcome TEXT NOT NULL,
            outcome_subtype TEXT NOT NULL,
            location_id TEXT NOT NULL,
            scheduled_arrival_at TEXT NOT NULL,
            terminal_at TEXT NOT NULL,
            started_at TEXT NULL,
            appointment_json TEXT NOT NULL,
            attended_keys_json TEXT NOT NULL DEFAULT '[]',
            no_show_keys_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        );
        INSERT INTO users VALUES ('u1', 'u1', 'User 1', NULL, 'admin', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
        INSERT INTO worlds VALUES ('w1', 'u1', 'W1', '{"genre_and_tone":"noir","setting_overview":"city","tech_or_magic_rules":"none"}', 0, '2026-01-01T00:00:00Z');
        INSERT INTO location_nodes VALUES ('l1', 'w1', NULL, NULL, NULL, 0, 'Hub', 'S', 'D', '[]', 1, 0, '');
        INSERT INTO personas (id, owner_id, name, tagline, persona_bio, created_at, updated_at)
        VALUES ('pers_legacy', 'u1', 'Legacy Sam', 'Courier', 'Works the docks.', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
        INSERT INTO characters VALUES ('c1', 'u1', 'w1', 'library', NULL, 'Kira', 'Fixer', '29', 'Sharp', '{"mood_label":"Calm","valence":0.0,"arousal":0.4,"core_drive":"survive","core_fear":"loss","default_want":"w","default_plan":"p"}', 0, '2026-01-01T00:00:00Z');
        INSERT INTO campaigns VALUES ('camp1', 'u1', 'Camp 1', 'w1', 'c1', 'pers_legacy', '{"id":"pers_legacy","owner_id":"u1","name":"Legacy Sam","tagline":"Courier","persona_bio":"Works the docks.","created_at":"2026-01-01T00:00:00Z","updated_at":"2026-01-01T00:00:00Z"}', 't0', '{}', '2026-01-01T00:00:00Z');
        INSERT INTO campaign_characters VALUES ('camp1', 'c1', NULL, '2026-01-01T00:00:00Z');
        INSERT INTO turn_nodes VALUES ('t0', 'camp1', NULL, 0, '[Start]', 'c1', 'Intro', '{"recall":"","feeling":"Calm","valence":0.0,"arousal":0.4,"want":"w","plan":"p","skipped":false}', '{}', NULL, '[]', '2026-01-01T00:00:00Z');
        INSERT INTO world_state_snapshots (turn_id, world_timestamp, active_location_id, visited_location_ids_json, parties_json, met_character_ids_json)
        VALUES ('t0', '2026-01-01 10:00', 'l1', '["l1"]', '[{"id":"party_leg","name":"Legacy Party","member_ids":["player","c1"],"leader_id":"player","location_id":"l1"}]', '["c1"]');
        INSERT INTO persona_turn_states VALUES ('t0', '[]', '[]', 'standing', 'at desk', '[]');
        INSERT INTO character_states VALUES (
            't0', 'c1', 'l1', 'Calm', 0.0, 0.4, 'w', 'p',
            '{"user":"Reliable"}', '[]', '[]', '["secret_age"]',
            '{"secret_age":{"unlocked_at_turn_id":"t0","learned_from":"player"}}',
            '{"mode":"manual","appointments":[{"id":"appt_1","location_id":"l1","scheduled_arrival_at":"2026-01-01 12:00","attendees":[{"kind":"player"},{"kind":"character","character_id":"c1"}],"status":"scheduled"}]}'
        );
        INSERT INTO campaign_appointment_history VALUES (
            'apph_1', 'camp1', 't0', 'solo', 'c1', 'appt_1', NULL, 'completed', 'attended', 'l1',
            '2026-01-01 12:00', '2026-01-01 12:05', '2026-01-01 12:00',
            '{"id":"appt_1","location_id":"l1","scheduled_arrival_at":"2026-01-01 12:00","attendees":[{"kind":"player"},{"kind":"character","character_id":"c1"}],"status":"completed"}',
            '["player","char:c1"]', '[]', '2026-01-01T00:00:00Z'
        );
        """
    )
    conn.commit()
    conn.close()

    repo = CantinaRepository(str(db_file), media_dir=str(tmp_path / "media"))
    repo.init_db()
    repo.init_db()  # idempotent second call

    conn_check = repo._connect()
    try:
        assert conn_check.execute("PRAGMA foreign_key_check").fetchall() == []
        versions = {
            r[0]
            for r in conn_check.execute("SELECT version FROM schema_migrations").fetchall()
        }
        assert {
            "0014_unified_actors_and_fog_of_war",
            "0015_persona_autonomous_profile",
            "0016_live_viewpoint_switching",
            "0017_turn_pov_views",
            "0018_pov_replay_mode_default",
        }.issubset(versions)

        # Invalid campaign_persona invariants blocked by CHECK/trigger
        with pytest.raises(sqlite3.IntegrityError):
            conn_check.execute(
                """
                INSERT INTO characters (
                    id, owner_id, world_id, character_scope, origin_campaign_id,
                    name, tagline, core_persona, baseline_psyche_json, created_at
                )
                VALUES ('bad1', 'u1', 'w1', 'campaign_persona', 'camp1', 'Bad', 'T', 'C', '{}', '2026-01-01T00:00:00Z')
                """
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn_check.execute(
                """
                INSERT INTO characters (
                    id, owner_id, world_id, character_scope, origin_campaign_id,
                    name, tagline, core_persona, baseline_psyche_json, created_at
                )
                VALUES ('bad2', 'u1', NULL, 'campaign_persona', NULL, 'Bad2', 'T', 'C', '{}', '2026-01-01T00:00:00Z')
                """
            )

        # Valid campaign_persona inserts cleanly
        conn_check.execute(
            """
            INSERT INTO characters (
                id, owner_id, world_id, character_scope, origin_campaign_id,
                name, tagline, core_persona, baseline_psyche_json, created_at
            )
            VALUES ('cp1', 'u1', NULL, 'campaign_persona', 'camp1', 'P', 'T', 'C', '{}', '2026-01-01T00:00:00Z')
            """
        )
        conn_check.commit()
    finally:
        conn_check.close()

    # Post-upgrade campaign hydrates with pov_replay_mode=='replay' and lazy materialization cleans up sentinels
    upgraded_camp = repo.get_campaign("camp1", owner_id="u1")
    assert upgraded_camp.pov_replay_mode == "replay"
    mat_char_id = repo.ensure_campaign_persona_materialized("camp1", owner_id="u1")
    assert mat_char_id is not None and mat_char_id.startswith("char_")
    upgraded_bundle = repo.get_campaign_state_bundle("camp1", owner_id="u1")
    assert upgraded_bundle.current_world_snapshot.parties[0].member_ids == [mat_char_id, "c1"]
    assert upgraded_bundle.character_states["c1"].relationship_notes == {mat_char_id: "Reliable"}


def test_item_secret_defaults_character_lore_and_actor_identity_resolvers() -> None:
    """Verify ItemInstance bucket defaults, CharacterRecord lore_entries, and legacy ID resolvers."""
    char = CharacterWizardDraft(
        name="Vex",
        tagline="Smuggler",
        core_persona="Quick-witted courier.",
        equipped=[
            ItemInstance(name="Leather Coat"),
            ItemInstance(name="Concealed Holster", is_secret=True, trigger_keywords=["holster"]),
        ],
        inventory=[
            ItemInstance(name="Encrypted Datashard", trigger_keywords=["shard"]),
            ItemInstance(name="Toolkit", is_secret=False),
        ],
        age="31",
        age_is_secret=True,
        lore_entries=[
            PersonaLoreEntry(
                id="lore_debt",
                title="Syndicate Debt",
                content="Owes 50k credits to Black Glass.",
                trigger_keywords=["debt", "black glass"],
            )
        ],
        baseline_psyche=make_baseline_psyche(),
    )
    assert char.equipped[0].is_secret is False
    assert char.equipped[1].is_secret is True
    assert char.inventory[0].is_secret is True
    assert char.inventory[1].is_secret is False
    assert char.age_is_secret is True
    assert len(char.lore_entries) == 1
    assert char.lore_entries[0].is_secret is True

    # Default character age_is_secret is False (opt-in)
    default_draft = CharacterWizardDraft(
        name="Plain",
        tagline="Clerk",
        core_persona="Quiet.",
        baseline_psyche=make_baseline_psyche(),
    )
    assert default_draft.age_is_secret is False

    # CharacterRecord scope invariant check
    with pytest.raises(ValueError, match="null world_id"):
        CharacterRecord(
            id="bad_cp",
            world_id="w1",
            character_scope="campaign_persona",
            origin_campaign_id="camp1",
            name="Bad",
            tagline="T",
            core_persona="C",
            baseline_psyche=make_baseline_psyche(),
            created_at="2026-01-01T00:00:00Z",
        )

    # Actor identity legacy resolvers
    assert resolve_legacy_actor_id("player", "char_p1") == "char_p1"
    assert resolve_legacy_actor_id("user", "char_p1") == "char_p1"
    assert resolve_legacy_actor_id("char_npc", "char_p1") == "char_npc"
    assert resolve_legacy_actor_id("__narrator__", "char_p1") == "__narrator__"
    assert resolve_turn_pov_actor_id(None, persona_character_id="char_p1") == "char_p1"
    assert resolve_turn_pov_actor_id(
        None, persona_character_id="char_p1", fallback_active_pov_actor_id="char_npc"
    ) == "char_npc"
    assert resolve_legacy_actor_id_list(["user", "char_npc", "player"], "char_p1") == [
        "char_p1",
        "char_npc",
    ]
    merged = merge_actor_disclosure_maps(
        {"player": ["secret_age"], "char_a": ["vault"]},
        {"char_p1": ["item:1", "secret_age"]},
        persona_character_id="char_p1",
    )
    assert merged == {"char_p1": ["secret_age", "item:1"], "char_a": ["vault"]}
    key_map = resolve_legacy_actor_key_map(
        {"user": "Trusts player", "char_a": "Rival"}, "char_p1"
    )
    assert key_map == {"char_p1": "Trusts player", "char_a": "Rival"}
    party = PartyRecord(
        id="p1",
        member_ids=["user", "char_a"],
        leader_id="user",
        location_id="l1",
    )
    resolved_party = resolve_legacy_party_record(party, "char_p1")
    assert resolved_party.member_ids == ["char_p1", "char_a"]
    assert resolved_party.leader_id == "char_p1"


def test_campaign_persona_materialization_exclusion_and_discovery_seeding(
    empty_repo: CantinaRepository,
) -> None:
    """Create campaign materializes campaign_persona, excludes from libraries, and seeds NPC fog-of-war."""
    user = seed_user(empty_repo)
    persona = empty_repo.create_persona(
        PersonaCreatePayload(
            name="Dante",
            tagline="Ghost Runner",
            age="34",
            age_is_secret=True,
            persona_bio="Former corporate extraction specialist.",
            equipped=[PersonaItemInstance(name="Trenchcoat", is_secret=False)],
            inventory=[
                PersonaItemInstance(
                    name="Black Keycard",
                    is_secret=True,
                    trigger_keywords=["keycard"],
                )
            ],
            lore_entries=[
                PersonaLoreEntry(
                    id="lore_exo",
                    title="Ex-Zero",
                    content="Survived the orbital purge.",
                    is_secret=True,
                    trigger_keywords=["purge"],
                )
            ],
        ),
        owner_id=user.id,
    )

    world = empty_repo.create_world_from_draft(
        WorldWizardDraft(
            name="Sector 9",
            global_rules=WorldGlobalRules(
                genre_and_tone="cyberpunk",
                setting_overview="Neon megastructure.",
                tech_or_magic_rules="Implants.",
            ),
            locations=[
                LocationNodeDraft(
                    key="lobby",
                    name="Bar Lobby",
                    summary="Front lounge",
                    description="Crowded.",
                    is_starting_location=True,
                ),
                LocationNodeDraft(
                    key="vip",
                    name="VIP Booth",
                    summary="Same L1 building",
                    description="Velvet seats.",
                    is_character_starting_location=True,
                ),
                LocationNodeDraft(
                    key="alley",
                    name="Back Alley",
                    summary="Direct non-secret neighbor from lobby",
                    description="Rain.",
                ),
                LocationNodeDraft(
                    key="tunnel",
                    name="Smuggler Tunnel",
                    summary="Secret passage unlocked by NPC passkey",
                    description="Hidden hatch.",
                ),
                LocationNodeDraft(
                    key="vault",
                    name="Hidden Vault",
                    summary="Unvisited secret room in separate L1 building",
                    description="Locked.",
                ),
                LocationNodeDraft(
                    key="patrol_stop",
                    name="Patrol Deck",
                    summary="Routine stop",
                    description="Catwalk.",
                ),
            ],
            edges=[
                LocationEdgeDraft(
                    from_key="lobby",
                    to_key="alley",
                    direction_label="Side door",
                    reverse_direction_label="In",
                    compass_direction="E",
                ),
                LocationEdgeDraft(
                    from_key="lobby",
                    to_key="tunnel",
                    direction_label="Floor grate",
                    reverse_direction_label="Up",
                    compass_direction="S",
                    is_secret=True,
                ),
                LocationEdgeDraft(
                    from_key="alley",
                    to_key="vault",
                    direction_label="Hidden seam",
                    reverse_direction_label="Out",
                    compass_direction="N",
                    is_secret=True,
                ),
                LocationEdgeDraft(
                    from_key="lobby",
                    to_key="vip",
                    direction_label="Keycard curtain",
                    reverse_direction_label="Out",
                    compass_direction="W",
                    is_secret=True,
                ),
                LocationEdgeDraft(
                    from_key="vault",
                    to_key="patrol_stop",
                    direction_label="Service hatch",
                    reverse_direction_label="Down",
                    compass_direction="N",
                    is_secret=True,
                ),
            ],
            lore_nodes=[],
        ),
        owner_id=user.id,
    )
    loc_container_by_name = {
        "Bar Lobby": "new_bldg_bar",
        "VIP Booth": "new_bldg_bar",
        "Hidden Vault": "new_bldg_tower",
        "Patrol Deck": "new_bldg_tower",
    }
    world = empty_repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=world.name,
            global_rules=world.global_rules,
            containers=[
                LocationContainer(
                    id="new_dist",
                    world_id=world.id,
                    depth=2,
                    name="Lower District",
                    description="Sprawling sector.",
                ),
                LocationContainer(
                    id="new_bldg_bar",
                    world_id=world.id,
                    parent_container_id="new_dist",
                    depth=1,
                    name="Neon Bar Complex",
                    description="Multi-room bar.",
                ),
                LocationContainer(
                    id="new_bldg_tower",
                    world_id=world.id,
                    parent_container_id="new_dist",
                    depth=1,
                    name="Corp Annex",
                    description="Separate building.",
                ),
            ],
            locations=[
                loc.model_copy(
                    update={"container_id": loc_container_by_name[loc.name]}
                )
                if loc.name in loc_container_by_name
                else loc
                for loc in world.locations
            ],
            edges=world.edges,
            lore_nodes=world.lore_nodes,
        ),
        owner_id=user.id,
    )
    locs = {loc.name: loc for loc in world.locations}
    conts = {c.name: c for c in world.containers}
    tunnel_edge = next(e for e in world.edges if e.to_location_id == locs["Smuggler Tunnel"].id)

    npc = seed_character(
        empty_repo,
        owner_id=user.id,
        world_id=world.id,
        name="Kira",
        inventory=[
            ItemInstance(
                name="Grate Passkey",
                is_secret=True,
                unlocks_links=[
                    MovementLinkOverride(
                        from_location_id=locs["Bar Lobby"].id,
                        to_location_id=locs["Smuggler Tunnel"].id,
                        bidirectional=False,
                    )
                ],
            )
        ],
    )
    npc_offscreen = seed_character(
        empty_repo,
        owner_id=user.id,
        world_id=world.id,
        name="Rook",
    )

    camp = empty_repo.create_campaign(
        name="Neon Run",
        world_id=world.id,
        character_id=npc.id,
        character_ids=[npc.id, npc_offscreen.id],
        character_locations={
            npc.id: locs["Bar Lobby"].id,
            npc_offscreen.id: locs["VIP Booth"].id,
        },
        persona_id=persona.id,
        owner_id=user.id,
    )
    assert camp.persona_character_id is not None
    assert camp.active_pov_actor_id == camp.persona_character_id
    assert set(camp.participant_character_ids) == {npc.id, npc_offscreen.id}
    assert len(camp.participant_character_ids) == 2

    # Excluded from Library and World Cast
    lib_ids = {c.id for c in empty_repo.list_characters(owner_id=user.id, character_scope=None)}
    assert camp.persona_character_id not in lib_ids
    assert empty_repo.list_world_cast(world.id, owner_id=user.id) == []
    assert empty_repo.user_can_access_character(user.id, camp.persona_character_id) is True

    # Inspect materialized persona CharacterRecord
    persona_char = empty_repo.get_character(camp.persona_character_id, owner_id=user.id)
    assert persona_char.character_scope == "campaign_persona"
    assert persona_char.origin_campaign_id == camp.id
    assert persona_char.world_id is None
    assert persona_char.age == "34"
    assert persona_char.age_is_secret is True
    assert [le.id for le in persona_char.lore_entries] == ["lore_exo"]
    assert persona_char.equipped[0].is_secret is False
    assert persona_char.inventory[0].is_secret is True

    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    assert bundle.active_branch_turns[0].pov_actor_id == camp.persona_character_id
    assert camp.persona_character_id in bundle.character_states
    assert camp.persona_character_id in bundle.character_records
    assert set(bundle.present_character_ids) == {npc.id}

    # NPC baseline fog-of-war discovery seeding check (Kira at Bar Lobby with secret tunnel item)
    kira_disc = bundle.character_states[npc.id].discovered_state
    assert locs["Bar Lobby"].id in kira_disc.visited_location_ids
    assert locs["Back Alley"].id in kira_disc.visited_location_ids  # immediate non-secret neighbor
    assert locs["VIP Booth"].id in kira_disc.visited_location_ids  # same L1 container
    assert locs["Smuggler Tunnel"].id in kira_disc.visited_location_ids  # unlocked secret item
    assert tunnel_edge.id in kira_disc.revealed_edge_ids
    assert locs["Hidden Vault"].id not in kira_disc.visited_location_ids  # un-unlocked secret edge
    assert conts["Neon Bar Complex"].id in kira_disc.visited_container_ids
    assert conts["Lower District"].id in kira_disc.visited_container_ids
    assert camp.persona_character_id in kira_disc.met_character_ids
    assert npc_offscreen.id not in kira_disc.met_character_ids

    # Offscreen NPC routine stops + appointment contact seeding check
    rook_seeded = seed_character_discovered_state(
        character_id=npc_offscreen.id,
        start_location_id=locs["VIP Booth"].id,
        world=world,
        default_routine=CharacterDefaultRoutineSpec(
            routine_entries=[RoutineEntry(target_time="14:00", location_id=locs["Patrol Deck"].id)]
        ),
        movement_plan=MovementPlan(
            mode="routine",
            routine_entries=[RoutineEntry(target_time="14:00", location_id=locs["Patrol Deck"].id)],
            appointments=[
                AppointmentEntry(
                    id="appt_1",
                    title="Meet Dante",
                    location_id=locs["Bar Lobby"].id,
                    scheduled_arrival_at="2026-01-01 16:00",
                    meeting_with=[AppointmentAttendee(kind="player")],
                )
            ],
        ),
        persona_character_id=camp.persona_character_id,
    )
    assert locs["Patrol Deck"].id in rook_seeded.visited_location_ids
    assert locs["Bar Lobby"].id in rook_seeded.visited_location_ids
    assert camp.persona_character_id in rook_seeded.met_character_ids


def test_state_sync_disclosures_checkout_soft_retire_and_zcc_round_trip(
    empty_repo: CantinaRepository,
    tmp_path: Path,
) -> None:
    """Verify active POV sync, disclosures, checkout restore, soft-retire, and ZCC round-trip."""
    user = seed_user(empty_repo)
    u2 = seed_user(empty_repo, username="importer_user")
    world = seed_world(
        empty_repo,
        owner_id=user.id,
        locations=[
            LocationNodeDraft(
                key="hub", name="Hub", summary="S", description="D", is_starting_location=True
            ),
            LocationNodeDraft(
                key="docks", name="Docks", summary="S", description="D"
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hub",
                to_key="docks",
                direction_label="Walk to Docks",
                reverse_direction_label="Back to Hub",
                is_blocked=True,
            )
        ],
    )
    hub, docks = world.locations[0], world.locations[1]
    npc1 = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Mira")
    npc2 = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Solis")

    camp = seed_campaign(
        empty_repo,
        owner_id=user.id,
        world_id=world.id,
        character_id=npc1.id,
        character_ids=[npc1.id, npc2.id],
    )
    persona_char_id = camp.persona_character_id
    assert persona_char_id is not None

    # Active POV / persona removal guards
    with pytest.raises(ActivePovRemovalForbiddenError):
        empty_repo.remove_leaf_added_character(camp.id, persona_char_id, owner_id=user.id)
    with pytest.raises(ActivePovRemovalForbiddenError):
        empty_repo.retire_campaign_character(camp.id, persona_char_id, owner_id=user.id)

    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    t0 = b0.active_branch_turns[0]
    pov_state_t1 = b0.character_states[persona_char_id].model_copy(
        update={
            "turn_id": "turn_1",
            "current_location_id": docks.id,
            "discovered_state": CharacterDiscoveredState(
                visited_location_ids=[hub.id, docks.id],
                met_character_ids=[npc1.id],
            ),
            "bypass_blocked_links": [
                MovementLinkOverride(
                    from_location_id=hub.id,
                    to_location_id=docks.id,
                    bidirectional=False,
                )
            ],
        }
    )
    npc1_state_t1 = b0.character_states[npc1.id].model_copy(
        update={
            "turn_id": "turn_1",
            "actor_disclosures": {persona_char_id: ["secret_age"]},
            "actor_disclosure_provenance": {
                f"{persona_char_id}:secret_age": {
                    "unlocked_at_turn_id": "turn_1",
                    "learned_from": persona_char_id,
                }
            },
        }
    )
    npc2_state_t1 = b0.character_states[npc2.id].model_copy(
        update={
            "turn_id": "turn_1",
            "current_location_id": docks.id,
        }
    )
    saved_t1 = empty_repo.save_turn_node(
        turn_id="turn_1",
        campaign_id=camp.id,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message="Let's head to the docks.",
        actor_id=npc1.id,
        pov_actor_id=persona_char_id,
        raw_prose="We walk to the docks.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=WorldStateSnapshot(
            turn_id="turn_1",
            world_timestamp=t0.world_snapshot.world_timestamp,
            active_location_id=hub.id,  # intentionally stale; synced from active POV state!
            visited_location_ids=[hub.id, docks.id],
        ),
        character_state=npc1_state_t1,
        extra_character_states=[pov_state_t1, npc2_state_t1],
        recalled_items=[],
    )
    assert saved_t1.world_snapshot.active_location_id == docks.id
    assert saved_t1.pov_actor_id == persona_char_id
    assert saved_t1.character_states[npc1.id].actor_disclosures == {
        persona_char_id: ["secret_age"]
    }

    # Save Turn 2 authored by npc2 as POV so we can verify checkout & soft-retire
    conn = empty_repo._connect()
    try:
        conn.execute(
            "UPDATE campaigns SET active_pov_actor_id = ? WHERE id = ?",
            (npc2.id, camp.id),
        )
        conn.commit()
    finally:
        conn.close()

    t2 = empty_repo.save_turn_node(
        turn_id="turn_2",
        campaign_id=camp.id,
        parent_turn_id="turn_1",
        depth_index=2,
        user_message="Solis checks the perimeter.",
        actor_id=npc1.id,
        pov_actor_id=npc2.id,
        raw_prose="Solis scans the pier.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=WorldStateSnapshot(
            turn_id="turn_2",
            world_timestamp=t0.world_snapshot.world_timestamp,
            active_location_id=hub.id,
            visited_location_ids=[hub.id, docks.id],
        ),
        character_state=npc1_state_t1.model_copy(update={"turn_id": "turn_2"}),
        recalled_items=[],
    )
    assert t2.pov_actor_id == npc2.id

    # Guard on persona_character_id even when active POV is temporarily npc2
    with pytest.raises(PersonaRemovalForbiddenError):
        empty_repo.retire_campaign_character(camp.id, persona_char_id, owner_id=user.id)

    # Checkout back to turn_1 restores active_pov_actor_id = persona_char_id
    checked_out = empty_repo.checkout_turn_branch(camp.id, "turn_1", owner_id=user.id)
    assert checked_out.campaign.active_pov_actor_id == persona_char_id

    # Now advance back to turn_2 leaf (checkout turn_2), switch POV back to persona_char_id,
    # then retire npc2 (who authored turn_2) -> soft-retired without corrupting turn_2.pov_actor_id!
    empty_repo.checkout_turn_branch(camp.id, "turn_2", owner_id=user.id)
    conn = empty_repo._connect()
    try:
        conn.execute(
            "UPDATE campaigns SET active_pov_actor_id = ? WHERE id = ?",
            (persona_char_id, camp.id),
        )
        conn.commit()
    finally:
        conn.close()

    retired_bundle = empty_repo.retire_campaign_character(camp.id, npc2.id, owner_id=user.id)
    assert npc2.id not in retired_bundle.campaign.participant_character_ids
    assert npc2.id not in retired_bundle.present_character_ids
    assert retired_bundle.active_branch_turns[-1].pov_actor_id == npc2.id

    # Checking out turn_1 (before retirement turn_2) still sees npc2 unretired on that earlier branch
    pre_retire_bundle = empty_repo.checkout_turn_branch(camp.id, "turn_1", owner_id=user.id)
    assert npc2.id in pre_retire_bundle.present_character_ids

    # Move back to turn_2 and test ZCC round-trip
    empty_repo.checkout_turn_branch(camp.id, "turn_2", owner_id=user.id)
    conn = empty_repo._connect()
    try:
        write_player_bypass_links_conn(
            conn,
            leaf_turn_id="turn_2",
            persona_snapshot=retired_bundle.campaign.persona_snapshot,
            bypass_blocked_links=[
                MovementLinkOverride(
                    from_location_id=hub.id,
                    to_location_id=docks.id,
                    bidirectional=True,
                )
            ],
        )
        conn.execute(
            "UPDATE campaigns SET active_pov_actor_id = ? WHERE id = ?",
            (persona_char_id, camp.id),
        )
        conn.commit()
    finally:
        conn.close()

    zcc_path, _ = build_campaign_zcc_export_to_file(empty_repo, camp.id, owner_id=user.id)
    with zipfile.ZipFile(zcc_path, "r") as zf:
        chars_raw = json.loads(zf.read("characters.json"))
        assert all(c.get("character_scope") != "campaign_persona" for c in chars_raw)
        camps_raw = json.loads(zf.read("campaigns.json"))
        assert camps_raw[0]["persona_character_id"] == persona_char_id

    inspect_resp = _inspect_zcc_archive(
        empty_repo,
        source=zcc_path,
        user_id=u2.id,
        staged_token="tok_roundtrip_test",
    )
    commit_resp = asyncio.run(
        commit_staged_import(
            empty_repo,
            ImportCommitRequest(staged_token=inspect_resp.staged_token),
            u2.id,
        )
    )
    assert not commit_resp.errors
    imp_camp = next(c for c in empty_repo.list_campaigns(owner_id=u2.id))
    assert imp_camp.persona_character_id is not None
    assert imp_camp.persona_character_id != persona_char_id
    assert imp_camp.active_pov_actor_id == imp_camp.persona_character_id
    assert len(imp_camp.participant_character_ids) == 1  # npc2 remains retired!

    imp_bundle = empty_repo.get_campaign_state_bundle(imp_camp.id, owner_id=u2.id)
    assert imp_bundle.active_branch_turns[0].pov_actor_id == imp_camp.persona_character_id
    assert imp_bundle.active_branch_turns[-1].pov_actor_id is not None
    imp_npc1_id = imp_camp.participant_character_ids[0]
    imp_t1 = next(t for t in imp_bundle.active_branch_turns if t.depth_index == 1)
    assert imp_t1.character_states[imp_npc1_id].actor_disclosures == {
        imp_camp.persona_character_id: ["secret_age"]
    }
    assert len(imp_bundle.character_states[imp_camp.persona_character_id].bypass_blocked_links) == 1


def test_legacy_campaign_read_fallbacks(tmp_path: Path) -> None:
    """Legacy rows with NULL pov/persona_character_id and '{}' discovered_state hydrate via fallbacks."""
    db_file = tmp_path / "legacy_read_fallback.db"
    repo = CantinaRepository(str(db_file), media_dir=str(tmp_path / "media"))
    repo.init_db()
    user = seed_user(repo)
    world = seed_world(
        repo,
        owner_id=user.id,
        locations=[
            LocationNodeDraft(
                key="hub", name="Hub", summary="S", description="D", is_starting_location=True
            ),
            LocationNodeDraft(key="dock", name="Dock", summary="S", description="D"),
        ],
    )
    npc = seed_character(repo, owner_id=user.id, world_id=world.id, name="Kai")
    hub, dock = world.locations[0], world.locations[1]

    conn = repo._connect()
    try:
        conn.execute(
            """
            INSERT INTO characters (
                id, owner_id, world_id, character_scope, origin_campaign_id,
                name, tagline, core_persona, baseline_psyche_json, created_at
            )
            VALUES (?, ?, NULL, 'library', NULL, 'LegacyP', 'P', 'C', ?, '2026-01-01T00:00:00Z')
            """,
            ("char_leg_p", user.id, make_baseline_psyche().model_dump_json()),
        )
        conn.execute(
            """
            INSERT INTO campaigns (
                id, owner_id, name, world_id, character_id, persona_id,
                persona_character_id, active_pov_actor_id, active_leaf_turn_id, created_at
            )
            VALUES ('camp_leg', ?, 'Legacy', ?, ?, NULL, NULL, NULL, 'turn_leg0', '2026-01-01T00:00:00Z')
            """,
            (user.id, world.id, npc.id),
        )
        conn.execute(
            "INSERT INTO campaign_characters (campaign_id, character_id, joined_at_turn_id, created_at) VALUES ('camp_leg', ?, NULL, '2026-01-01T00:00:00Z')",
            (npc.id,),
        )
        conn.execute(
            """
            INSERT INTO turn_nodes (
                id, campaign_id, parent_turn_id, depth_index, user_message,
                actor_id, pov_actor_id, raw_prose, cognition_json, pre_turn_json, recalled_items_json, created_at
            )
            VALUES ('turn_leg0', 'camp_leg', NULL, 0, '[Start]', ?, NULL, 'Hi', ?, ?, '[]', '2026-01-01T00:00:00Z')
            """,
            (
                npc.id,
                CognitionBlock(skipped=True).model_dump_json(),
                PreTurnAnalysis().model_dump_json(),
            ),
        )
        conn.execute(
            """
            INSERT INTO world_state_snapshots (
                turn_id, world_timestamp, active_location_id, scene_flags_json,
                visited_location_ids_json, met_character_ids_json
            )
            VALUES ('turn_leg0', '2026-01-01 10:00', ?, '[]', ?, ?)
            """,
            (dock.id, json.dumps([hub.id, dock.id]), json.dumps([npc.id])),
        )
        conn.execute(
            """
            INSERT INTO character_states (
                turn_id, character_id, current_location_id, mood_label,
                valence, arousal, active_want, active_plan,
                unlocked_persona_keys_json, persona_knowledge_provenance_json
            )
            VALUES ('turn_leg0', ?, ?, 'Calm', 0.0, 0.4, 'w', 'p', '["secret_age"]', ?)
            """,
            (
                npc.id,
                dock.id,
                json.dumps(
                    {"secret_age": {"unlocked_at_turn_id": "turn_leg0", "learned_from": "player"}}
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO persona_turn_states (
                turn_id, equipped_json, inventory_json, physical_stance, physical_context,
                player_bypass_blocked_links_json
            )
            VALUES ('turn_leg0', '[]', '[]', 'unspecified', '', ?)
            """,
            (
                json.dumps(
                    [{"from_location_id": hub.id, "to_location_id": dock.id, "bidirectional": False}]
                ),
            ),
        )
        # Upgrade legacy campaign to attach persona_character_id while leaving character_states legacy columns unbackfilled
        conn.execute(
            "UPDATE characters SET character_scope = 'campaign_persona', origin_campaign_id = 'camp_leg' WHERE id = 'char_leg_p'"
        )
        conn.execute(
            "UPDATE campaigns SET persona_character_id = 'char_leg_p' WHERE id = 'camp_leg'"
        )
        conn.execute(
            """
            INSERT INTO character_states (
                turn_id, character_id, current_location_id, mood_label,
                valence, arousal, active_want, active_plan
            )
            VALUES ('turn_leg0', 'char_leg_p', ?, 'Calm', 0.0, 0.4, 'w', 'p')
            """,
            (dock.id,),
        )
        conn.commit()
    finally:
        conn.close()

    bundle = repo.get_campaign_state_bundle("camp_leg", owner_id=user.id)
    assert resolve_turn_pov_actor_id(
        bundle.active_branch_turns[0].pov_actor_id,
        persona_character_id=bundle.campaign.persona_character_id,
    ) == "char_leg_p"
    # Active POV discovered_state fell back to world_state_snapshots
    assert set(bundle.character_states["char_leg_p"].discovered_state.visited_location_ids) == {
        hub.id,
        dock.id,
    }
    # Bypass links fell back to persona_turn_states.player_bypass_blocked_links_json
    assert len(bundle.character_states["char_leg_p"].bypass_blocked_links) == 1
    # Pairwise actor_disclosures & provenance fell back from unlocked_persona_keys
    assert bundle.character_states[npc.id].actor_disclosures == {"char_leg_p": ["secret_age"]}
    assert (
        bundle.character_states[npc.id].actor_disclosure_provenance["char_leg_p:secret_age"][
            "learned_from"
        ]
        == "char_leg_p"
    )
    assert PostTurnStateDelta(elapsed_minutes=0).elapsed_minutes == 0


def test_sentinel_retirement_and_per_pov_fog_of_war_bundle_hydration(
    empty_repo: CantinaRepository,
) -> None:
    """Verify Turn-0 sentinel retirement, legacy read remapping, and POV-authoritative bundle FoW."""
    user = seed_user(empty_repo)
    persona = empty_repo.create_persona(
        PersonaCreatePayload(name="Vex", persona_bio="Scout"),
        owner_id=user.id,
    )
    world = empty_repo.create_world_from_draft(
        WorldWizardDraft(
            name="Ashgate",
            global_rules=WorldGlobalRules(
                genre_and_tone="noir",
                setting_overview="Rainy port.",
                tech_or_magic_rules="Low tech.",
            ),
            locations=[
                LocationNodeDraft(
                    key="pier",
                    name="Pier One",
                    summary="Dock",
                    description="Foggy pier.",
                    is_starting_location=True,
                ),
                LocationNodeDraft(
                    key="bunker",
                    name="Secret Bunker",
                    summary="Locked hatch",
                    description="Hidden concrete.",
                ),
            ],
            edges=[
                LocationEdgeDraft(
                    from_key="pier",
                    to_key="bunker",
                    direction_label="Hatch",
                    reverse_direction_label="Ladder",
                    compass_direction="N",
                    is_secret=True,
                )
            ],
            lore_nodes=[],
        ),
        owner_id=user.id,
    )
    locs = {loc.name: loc for loc in world.locations}
    secret_edge = next(e for e in world.edges if e.to_location_id == locs["Secret Bunker"].id)
    npc = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Mira")

    camp = empty_repo.create_campaign(
        name="Harbor Watch",
        world_id=world.id,
        character_id=npc.id,
        start_in_party_character_ids=[npc.id],
        persona_id=persona.id,
        owner_id=user.id,
    )
    p_id = camp.persona_character_id
    assert p_id is not None

    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    # 1. Turn-0 root party, relationship_notes, and CARE relations retire "user" sentinel
    assert len(bundle.current_world_snapshot.parties) == 1
    root_party = bundle.current_world_snapshot.parties[0]
    assert root_party.member_ids == [p_id, npc.id]
    assert root_party.leader_id == p_id
    npc_st = bundle.character_states[npc.id]
    assert p_id in npc_st.relationship_notes and "user" not in npc_st.relationship_notes
    assert npc_st.care_state is not None
    assert p_id in npc_st.care_state.relations and "user" not in npc_st.care_state.relations
    assert npc_st.care_state.relations[p_id].target_id == p_id

    # AppointmentAttendee backward compatibility + resolved_actor_id helper
    leg_att = AppointmentAttendee(kind="player")
    assert leg_att.resolved_actor_id(p_id) == p_id
    assert leg_att.matches_actor(p_id, persona_character_id=p_id) is True

    # 2. Bundle FoW reads active POV discovered_state strictly (ignoring world_snapshot pollution in Player Mode)
    turn0 = bundle.active_branch_turns[0]
    conn = empty_repo._connect()
    try:
        conn.execute(
            """
            UPDATE world_state_snapshots
            SET visited_location_ids_json = ?, revealed_edge_ids_json = ?
            WHERE turn_id = ?
            """,
            (
                json.dumps([locs["Pier One"].id, locs["Secret Bunker"].id]),
                json.dumps([secret_edge.id]),
                turn0.id,
            ),
        )
        # Also test legacy "user" party + relationship_notes remapping on read
        conn.execute(
            "UPDATE world_state_snapshots SET parties_json = ? WHERE turn_id = ?",
            (
                json.dumps(
                    [
                        {
                            "id": root_party.id,
                            "name": "Your Party",
                            "member_ids": ["user", npc.id],
                            "leader_id": "user",
                            "location_id": locs["Pier One"].id,
                        }
                    ]
                ),
                turn0.id,
            ),
        )
        conn.execute(
            "UPDATE character_states SET relationship_notes_json = ? WHERE turn_id = ? AND character_id = ?",
            (json.dumps({"user": "Trusted ally"}), turn0.id, npc.id),
        )
        conn.commit()
    finally:
        conn.close()

    player_bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    assert player_bundle.current_world_snapshot.parties[0].member_ids == [p_id, npc.id]
    assert player_bundle.character_states[npc.id].relationship_notes == {p_id: "Trusted ally"}
    # Secret Bunker edge was polluted onto world_state_snapshots, NOT POV discovered_state -> hidden in Player Mode!
    assert all(e.id != secret_edge.id for e in player_bundle.visible_edges)
    bunker_loc = next(l for l in player_bundle.visible_locations if l.id == locs["Secret Bunker"].id)
    assert bunker_loc.is_visited is False
    assert locs["Secret Bunker"].id not in player_bundle.current_world_snapshot.visited_location_ids

    # GM Mode unlocks omniscient edges while keeping per-POV is_visited state intact
    empty_repo.update_campaign_world_settings(
        camp.id, CampaignWorldSettings(unlock_lore=True), owner_id=user.id
    )
    gm_bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    assert any(e.id == secret_edge.id for e in gm_bundle.visible_edges)
