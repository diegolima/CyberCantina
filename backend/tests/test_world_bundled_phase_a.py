"""Phase A unit tests for world-bundled character schema, migration m0010, and null-lead turns."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3

import pytest

from app.db.migrations import BASELINE_VERSION, discover_migrations
from app.db.repository import CantinaRepository
from app.schemas.character import (
    BaselinePsyche,
    CharacterWizardDraft,
    CognitionBlock,
    ItemInstance,
    WorldCastCreatePayload,
    normalize_address_aliases,
)
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn import PreTurnAnalysis, WorldStateSnapshot
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft, WorldLoreNodeDraft
from tests.factories import seed_character, seed_linear_world, seed_user, seed_world


def _make_repo(tmp_path: Path, name: str = "phase_a.db") -> CantinaRepository:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / name), media_dir=str(media_dir))
    repo.init_db()
    return repo


def _sample_psyche() -> BaselinePsyche:
    return BaselinePsyche(
        mood_label="Steady",
        core_drive="Keep the threshold clear",
        core_fear="Failing a charge",
        default_want="Observe visitors",
        default_plan="Stay alert",
    )


def test_fresh_schema_has_m0010_columns_constraints_and_triggers(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo, user_id="u_schema", username="schema_user")
    world, _locs = seed_linear_world(repo, owner_id=user.id)

    with sqlite3.connect(repo.db_path) as conn:
        char_cols = {r[1] for r in conn.execute("PRAGMA table_info(characters)").fetchall()}
        assert {"character_scope", "address_aliases_json"} <= char_cols

        ws_cols = {r[1] for r in conn.execute("PRAGMA table_info(world_state_snapshots)").fetchall()}
        assert "met_character_ids_json" in ws_cols

        camp_cols = {r[1]: r for r in conn.execute("PRAGMA table_info(campaigns)").fetchall()}
        assert "character_id" in camp_cols
        assert camp_cols["character_id"][3] == 0

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO characters (id, owner_id, character_scope, world_id, name, tagline, core_persona, baseline_psyche_json, created_at)
                VALUES ('c_bad_scope', ?, 'bogus', NULL, 'Bad', 'Tag', 'Persona', '{}', '2026-01-01T00:00:00Z')
                """,
                (user.id,),
            )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO characters (id, owner_id, character_scope, world_id, name, tagline, core_persona, baseline_psyche_json, created_at)
                VALUES ('c_bad_world', ?, 'world_bundled', NULL, 'Bad', 'Tag', 'Persona', '{}', '2026-01-01T00:00:00Z')
                """,
                (user.id,),
            )

        conn.execute(
            """
            INSERT INTO characters (id, owner_id, character_scope, world_id, name, tagline, core_persona, baseline_psyche_json, created_at)
            VALUES ('c_ok_wb', ?, 'world_bundled', ?, 'Bartender', 'Tag', 'Persona', '{}', '2026-01-01T00:00:00Z')
            """,
            (user.id, world.id),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE characters SET world_id = NULL WHERE id = 'c_ok_wb'")


def test_m0010_migrates_pre_m0010_database_preserving_data(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy_pre_0010.db"
    schema_sql = (Path(__file__).resolve().parents[1] / "app" / "db" / "schema.sql").read_text(encoding="utf-8")
    with sqlite3.connect(db_file) as conn:
        conn.executescript(schema_sql)
        conn.executescript(
            """
            PRAGMA foreign_keys = OFF;
            DROP TRIGGER IF EXISTS trg_characters_world_bundled_scope_insert;
            DROP TRIGGER IF EXISTS trg_characters_world_bundled_scope_update;
            DROP INDEX IF EXISTS idx_characters_scope_world;
            ALTER TABLE world_state_snapshots DROP COLUMN met_character_ids_json;
            CREATE TABLE characters_old AS SELECT
                id, owner_id, world_id, default_starting_location_id, default_routine_json,
                name, tagline, species, sex, pronouns, age, character_bio, physical_appearance,
                build_and_height, distinctive_features_json, posture, mannerisms_json, modifications_json,
                visual_aesthetic, personality_traits_json, core_persona, moral_code_json, quirks_flaws_json,
                communication_style_json, initial_message, equipped_json, inventory_json, voice_anchors_json,
                baseline_psyche_json, memory_shards_json, tags_json, creator, creator_notes, portraits_json,
                gallery_json, unsupported_fields_json, seed_key, seed_version, seed_modified,
                dismissed_seed_version, version, pending_deletion, created_at
            FROM characters;
            DROP TABLE characters;
            CREATE TABLE characters (
                id TEXT PRIMARY KEY,
                owner_id TEXT REFERENCES users(id) ON DELETE CASCADE,
                world_id TEXT REFERENCES worlds(id) ON DELETE SET NULL,
                default_starting_location_id TEXT,
                default_routine_json TEXT,
                name TEXT NOT NULL,
                tagline TEXT NOT NULL,
                species TEXT NOT NULL DEFAULT 'Human',
                sex TEXT NOT NULL DEFAULT '',
                pronouns TEXT NOT NULL DEFAULT '',
                age TEXT NOT NULL DEFAULT '',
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
                tags_json TEXT NOT NULL DEFAULT '[]',
                creator TEXT NOT NULL DEFAULT '',
                creator_notes TEXT NOT NULL DEFAULT '',
                portraits_json TEXT NOT NULL DEFAULT '{}',
                gallery_json TEXT NOT NULL DEFAULT '[]',
                unsupported_fields_json TEXT NOT NULL DEFAULT '{}',
                seed_key TEXT,
                seed_version INTEGER,
                seed_modified INTEGER NOT NULL DEFAULT 0,
                dismissed_seed_version INTEGER,
                version INTEGER NOT NULL DEFAULT 1,
                pending_deletion INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            DROP TABLE characters_old;
            CREATE TABLE campaigns_old (
                id TEXT PRIMARY KEY,
                owner_id TEXT REFERENCES users(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                world_id TEXT NOT NULL REFERENCES worlds(id),
                character_id TEXT NOT NULL REFERENCES characters(id),
                persona_id TEXT REFERENCES personas(id) ON DELETE SET NULL,
                persona_snapshot_json TEXT,
                world_settings_json TEXT NOT NULL DEFAULT '{}',
                active_leaf_turn_id TEXT,
                created_at TEXT NOT NULL
            );
            DROP TABLE campaigns;
            ALTER TABLE campaigns_old RENAME TO campaigns;
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            DELETE FROM schema_migrations;
            """
        )
        all_migs = discover_migrations()
        pre_migs = [(BASELINE_VERSION, "legacy_baseline")] + [
            (m.version, m.name) for m in all_migs if m.version != "0010_world_bundled_characters"
        ]
        conn.executemany(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, '2026-01-01T00:00:00Z')",
            pre_migs,
        )
        conn.execute(
            "INSERT INTO users (id, username, display_name, password_hash, created_at, updated_at) VALUES ('u1', 'tester', 'Tester', 'h', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO worlds (id, owner_id, name, global_rules_json, created_at) VALUES ('w1', 'u1', 'Cantina', '{}', '2026-01-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO location_nodes (id, world_id, name, summary, description, is_starting_location) VALUES ('loc_1', 'w1', 'Main', 'Room', 'Desc', 1)"
        )
        conn.execute(
            """
            INSERT INTO characters (id, owner_id, world_id, name, tagline, core_persona, baseline_psyche_json, created_at)
            VALUES ('c1', 'u1', 'w1', 'Hero', 'Tag', 'Persona', ?, '2026-01-01T00:00:00Z')
            """,
            (_sample_psyche().model_dump_json(),),
        )
        conn.execute(
            """
            INSERT INTO campaigns (id, owner_id, name, world_id, character_id, created_at)
            VALUES ('camp1', 'u1', 'Run 1', 'w1', 'c1', '2026-01-01T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO turn_nodes (id, campaign_id, depth_index, user_message, actor_id, raw_prose, cognition_json, pre_turn_json, recalled_items_json, created_at)
            VALUES ('t0', 'camp1', 0, '', 'c1', 'Intro', ?, ?, '[]', '2026-01-01T00:00:00Z')
            """,
            (CognitionBlock(skipped=True).model_dump_json(), PreTurnAnalysis(active_speaker_id="c1").model_dump_json()),
        )
        conn.execute(
            """
            INSERT INTO world_state_snapshots (turn_id, world_timestamp, active_location_id, scene_flags_json)
            VALUES ('t0', '2026-01-01T12:00', 'loc_1', '[]')
            """
        )

    repo = CantinaRepository(str(db_file), media_dir=str(tmp_path / "media"))
    repo.init_db()

    with sqlite3.connect(db_file) as conn:
        migs = [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()]
        assert "0010_world_bundled_characters" in migs
        camp_cols = {r[1]: r for r in conn.execute("PRAGMA table_info(campaigns)").fetchall()}
        assert camp_cols["character_id"][3] == 0
        c_row = conn.execute("SELECT character_scope, address_aliases_json FROM characters WHERE id = 'c1'").fetchone()
        assert c_row == ("library", "[]")
        ws_row = conn.execute("SELECT met_character_ids_json FROM world_state_snapshots WHERE turn_id = 't0'").fetchone()
        assert ws_row == ("[]",)
        camp_row = conn.execute("SELECT character_id FROM campaigns WHERE id = 'camp1'").fetchone()
        assert camp_row == ("c1",)
        camp_indexes = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'campaigns'"
            ).fetchall()
        }
        assert {"idx_campaigns_owner", "idx_campaigns_persona"} <= camp_indexes
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_scope_isolation_locations_and_copy_cloning(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo, user_id="u_scope", username="scope_user")
    world = seed_world(
        repo,
        owner_id=user.id,
        name="Cantina",
        locations=[
            LocationNodeDraft(id="loc_start", key="loc_start", name="Dock", summary="Arrival", description="Arrival pier.", is_starting_location=True),
            LocationNodeDraft(id="loc_char", key="loc_char", name="Alcove", summary="Quarters", description="Side room.", is_character_starting_location=True),
            LocationNodeDraft(id="loc_secret", key="loc_secret", name="Vault", summary="Hidden", description="Secret room."),
        ],
        edges=[
            LocationEdgeDraft(from_key="loc_start", to_key="loc_char", direction_label="N", distance_meters=15),
            LocationEdgeDraft(from_key="loc_char", to_key="loc_secret", direction_label="E", distance_meters=15, is_secret=True),
        ],
        lore_nodes=[
            WorldLoreNodeDraft(id="lore_art", title="Signet Key", content="Old key.", category="artifact", entity_tags=["key"], keywords=["key"]),
        ],
    )
    start_loc = next(loc for loc in world.locations if loc.name == "Dock")
    secret_loc = next(loc for loc in world.locations if loc.name == "Vault")
    char_start_loc = next(loc for loc in world.locations if loc.name == "Alcove")

    # Library character is rejected for world-start or secret non-char-start location
    with pytest.raises(ValueError):
        repo.create_character_from_draft(
            CharacterWizardDraft(
                name="Bad Lib",
                tagline="Tag",
                core_persona="Persona",
                baseline_psyche=_sample_psyche(),
                default_starting_location_id=secret_loc.id,
            ),
            world_id=world.id,
            owner_id=user.id,
        )

    # World-bundled cast allows world_start and secret locations
    cast_a = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Daro the Barkeep",
            tagline="Gruff Pourer",
            address_aliases=["barkeep", "bartender", "the"],
            core_persona="Polishes cracked glasses while keeping an ear on every deal.",
            default_starting_location_id=secret_loc.id,
            temperament_archetype="steady_anchor",
        ),
        owner_id=user.id,
    )
    cast_b = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Aria Gatekeeper",
            tagline="Dock Warden",
            core_persona="Checks manifests at the threshold.",
            default_starting_location_id=start_loc.id,
        ),
        owner_id=user.id,
    )
    assert normalize_address_aliases(["barkeep", "Barkeep", " ", "the", "x"]) == ["barkeep", "the", "x"]
    assert cast_a.character_scope == "world_bundled"
    assert cast_a.address_aliases == ["barkeep", "bartender", "the"]

    # Main library hides world_bundled characters
    lib_char = seed_character(repo, world_id=world.id, owner_id=user.id, name="Hero Lead")
    library_chars = repo.list_characters(owner_id=user.id)
    assert [c.id for c in library_chars] == [lib_char.id]

    world_cast = repo.list_world_cast(world.id, owner_id=user.id)
    assert [c.id for c in world_cast] == [cast_b.id, cast_a.id]
    assert repo.get_world(world.id, owner_id=user.id).bundled_cast_count == 2

    # copy_character_to_library sanitizes invalid secret loc to None for library scope
    copied_lib = repo.copy_character_to_library(cast_a.id, owner_id=user.id, name="Daro Independent")
    assert copied_lib.character_scope == "library"
    assert copied_lib.name == "Daro Independent"
    assert copied_lib.world_id == world.id
    assert copied_lib.default_starting_location_id is None
    assert copied_lib.address_aliases == ["barkeep", "bartender", "the"]

    # copy_library_character_to_world_cast strips foreign artifact lore_id
    hero_with_loc = repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Scout",
            tagline="Explorer",
            core_persona="Watches rooftops.",
            baseline_psyche=_sample_psyche(),
            default_starting_location_id=char_start_loc.id,
            equipped=[ItemInstance(id="it1", name="Badge", flags=["artifact"], lore_id=world.lore_nodes[0].id)],
        ),
        world_id=world.id,
        owner_id=user.id,
    )
    other_world, _other_locs = seed_linear_world(repo, owner_id=user.id, world_name="Station")
    imported_cast = repo.copy_library_character_to_world_cast(other_world.id, hero_with_loc.id, owner_id=user.id)
    assert imported_cast.character_scope == "world_bundled"
    assert imported_cast.world_id == other_world.id
    assert imported_cast.default_starting_location_id is None
    assert imported_cast.equipped[0].lore_id is None
    assert repo.get_world(other_world.id, owner_id=user.id).bundled_cast_count == 1


def test_null_lead_turn_hydration_monotonic_met_ids_and_rollback(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo, user_id="u_null", username="null_lead_user")
    world, _locs = seed_linear_world(repo, owner_id=user.id)
    start_loc = next(loc for loc in world.locations if loc.is_starting_location)
    persona = repo.create_persona(PersonaCreatePayload(name="Wanderer"), owner_id=user.id)

    with repo._connect() as conn:
        conn.execute(
            """
            INSERT INTO campaigns (id, owner_id, name, world_id, character_id, persona_id, persona_snapshot_json, world_settings_json, active_leaf_turn_id, created_at)
            VALUES ('camp_null', ?, 'Empty World', ?, NULL, ?, ?, '{}', NULL, '2026-01-01T00:00:00Z')
            """,
            (user.id, world.id, persona.id, persona.model_dump_json()),
        )
        conn.commit()

    t0 = repo.save_turn_node(
        turn_id="t0_null",
        campaign_id="camp_null",
        parent_turn_id=None,
        depth_index=0,
        user_message="",
        actor_id="__solo__",
        raw_prose="You stand alone in the quiet plaza.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(active_speaker_id="__solo__"),
        world_snapshot=WorldStateSnapshot(
            turn_id="t0_null",
            world_timestamp="2026-01-01T12:00",
            active_location_id=start_loc.id,
            scene_flags=["At Start"],
            met_character_ids=[],
        ),
        character_state=None,
        recalled_items=[],
    )
    assert t0.character_state is None
    assert t0.character_states == {}

    repo.save_turn_node(
        turn_id="t1_null",
        campaign_id="camp_null",
        parent_turn_id="t0_null",
        depth_index=1,
        user_message="Look around.",
        actor_id="__solo__",
        raw_prose="Nothing stirs.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(active_speaker_id="__solo__"),
        world_snapshot=WorldStateSnapshot(
            turn_id="t1_null",
            world_timestamp="2026-01-01T12:05",
            active_location_id=start_loc.id,
            scene_flags=["At Start"],
            met_character_ids=["char_a"],
        ),
        character_state=None,
        recalled_items=[],
    )
    t2 = repo.save_turn_node(
        turn_id="t2_null",
        campaign_id="camp_null",
        parent_turn_id="t1_null",
        depth_index=2,
        user_message="Call out.",
        actor_id="__solo__",
        raw_prose="Echoes answer.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(active_speaker_id="__solo__"),
        world_snapshot=WorldStateSnapshot(
            turn_id="t2_null",
            world_timestamp="2026-01-01T12:10",
            active_location_id=start_loc.id,
            scene_flags=["At Start"],
            met_character_ids=["char_b"],
        ),
        character_state=None,
        recalled_items=[],
    )
    assert t2.world_snapshot.met_character_ids == ["char_a", "char_b"]

    bundle = repo.get_campaign_state_bundle("camp_null", owner_id=user.id)
    assert bundle.campaign.character_id is None
    assert bundle.current_character_state is None
    assert bundle.current_world_snapshot.met_character_ids == ["char_a", "char_b"]

    slim = repo.get_slim_campaign_state_bundle("camp_null", owner_id=user.id)
    assert slim.campaign.character_id is None
    assert slim.current_character_state is None

    chain = repo.get_branch_turn_chain("t2_null", campaign_id="camp_null")
    assert [t.id for t in chain] == ["t0_null", "t1_null", "t2_null"]
    assert all(t.character_state is None for t in chain)

    after_undo = repo.delete_last_turn("camp_null", owner_id=user.id)
    assert after_undo.campaign.active_leaf_turn_id == "t1_null"
    assert after_undo.current_world_snapshot.met_character_ids == ["char_a"]

    after_subtree = repo.delete_turn_subtree("camp_null", "t1_null", owner_id=user.id)
    assert after_subtree.campaign.active_leaf_turn_id == "t0_null"
    assert json.loads(
        sqlite3.connect(repo.db_path)
        .execute("SELECT met_character_ids_json FROM world_state_snapshots WHERE turn_id = 't0_null'")
        .fetchone()[0]
    ) == []
