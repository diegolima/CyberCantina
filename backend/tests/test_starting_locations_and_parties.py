"""Regression tests for Feature #1: Starting Locations & Campaign Parties."""

from __future__ import annotations

import asyncio
import io
import json
import sqlite3
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.config import ModelProfile
from app.db.repository import CantinaRepository
from app.db.seed_catalog import SHOWCASE_WORLD_SEED_VERSION
from app.engine.clerk_placement import (
    build_fallback_placement_prose,
    generate_clerk_starting_placement,
)
from app.engine.parties import render_zone4_party_and_movement_blocks
from app.main import _execute_turn_stream_events
from app.schemas.import_export import ImportCommitRequest
from app.schemas.party import PartyRecord, StartingNpcPartySpec
from app.schemas.turn import PreTurnAnalysis, TurnSubmitRequest
from app.schemas.world import (
    LocationEdgeDraft,
    LocationNode,
    LocationNodeDraft,
    WorldGlobalRules,
    WorldWizardDraft,
    WorldWizardSeed,
)
from app.services.import_export_service import (
    build_zcc_export,
    commit_staged_import,
    inspect_uploaded_file,
)
from app.wizards.world_wizard import _fallback_world_expansion, _normalize_topology
from tests.factories import seed_character, seed_linear_world, seed_user, seed_world


def _world_update_payload(world_dict: dict) -> dict:
    return {
        "name": world_dict["name"],
        "global_rules": world_dict["global_rules"],
        "containers": world_dict.get("containers", []),
        "locations": world_dict.get("locations", []),
        "edges": world_dict.get("edges", []),
        "lore_nodes": world_dict.get("lore_nodes", []),
        "unsupported_fields": world_dict.get("unsupported_fields", {}),
    }


@pytest.mark.parametrize("with_existing_spawn_col", [False, True])
def test_legacy_world_media_fk_rebuild_preserves_is_character_starting_location(
    tmp_path: Path,
    with_existing_spawn_col: bool,
) -> None:
    """Rebuilding legacy location_nodes alongside world_media FK swaps preserves is_character_starting_location and defaults 0."""
    db_path = tmp_path / f"legacy_rebuild_{int(with_existing_spawn_col)}.db"
    media_dir = tmp_path / f"media_{int(with_existing_spawn_col)}"
    media_dir.mkdir(parents=True, exist_ok=True)

    # Bootstrap current schema first, then rewind location_nodes + world_media to trigger rebuild migration.
    repo = CantinaRepository(str(db_path), media_dir=str(media_dir))
    repo.init_db()

    uid = "user_mig"
    wid = "world_mig"
    now = "2026-01-01T00:00:00Z"

    extra_col_ddl = (
        "is_character_starting_location INTEGER NOT NULL DEFAULT 0,"
        if with_existing_spawn_col
        else ""
    )

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.executescript(
            f"""
            DROP TABLE IF EXISTS world_media_links;
            DROP TABLE IF EXISTS location_nodes;
            DROP TABLE IF EXISTS location_containers;
            DROP TABLE IF EXISTS media_assets;
            CREATE TABLE world_media (
                id TEXT PRIMARY KEY,
                owner_id TEXT NULL,
                media_type TEXT NOT NULL,
                filename TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                mime_type TEXT NOT NULL DEFAULT 'image/webp',
                byte_size INTEGER NOT NULL DEFAULT 0,
                is_public INTEGER NOT NULL DEFAULT 0,
                seed_key TEXT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE world_media_links (
                world_id TEXT NOT NULL,
                media_id TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0,
                label_override TEXT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (world_id, media_id)
            );
            CREATE TABLE location_containers (
                id TEXT PRIMARY KEY,
                world_id TEXT NOT NULL,
                created_at_turn_id TEXT NULL,
                parent_container_id TEXT NULL,
                depth INTEGER NOT NULL DEFAULT 1,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                environmental_tags_json TEXT NOT NULL DEFAULT '[]',
                ui_x REAL NULL,
                ui_y REAL NULL,
                icon TEXT NULL,
                image_media_id TEXT NULL REFERENCES world_media(id) ON DELETE SET NULL,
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
                summary TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                environmental_tags_json TEXT NOT NULL DEFAULT '[]',
                is_starting_location INTEGER NOT NULL DEFAULT 0,
                {extra_col_ddl}
                is_hub INTEGER NOT NULL DEFAULT 0,
                starting_message TEXT NOT NULL DEFAULT '',
                ui_x REAL NULL,
                ui_y REAL NULL,
                icon TEXT NULL,
                image_media_id TEXT NULL REFERENCES world_media(id) ON DELETE SET NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO users (id, username, display_name, password_hash, role, created_at, updated_at) VALUES (?, 'mig', 'Mig', 'h', 'user', ?, ?)",
            (uid, now, now),
        )
        conn.execute(
            "INSERT INTO worlds (id, owner_id, name, global_rules_json, created_at) VALUES (?, ?, 'Legacy Realm', ?, ?)",
            (
                wid,
                uid,
                WorldGlobalRules(
                    genre="Noir",
                    tone="Rainy",
                    setting_overview="Legacy town.",
                    tech_or_magic_rules="Steam.",
                ).model_dump_json(),
                now,
            ),
        )
        if with_existing_spawn_col:
            conn.execute(
                "INSERT INTO location_nodes (id, world_id, name, is_starting_location, is_character_starting_location) VALUES (?, ?, 'Start Hub', 1, 0)",
                ("loc_start", wid),
            )
            conn.execute(
                "INSERT INTO location_nodes (id, world_id, name, is_starting_location, is_character_starting_location) VALUES (?, ?, 'Dock Gate', 0, 1)",
                ("loc_spawn", wid),
            )
            conn.execute(
                "INSERT INTO location_nodes (id, world_id, name, is_starting_location, is_character_starting_location) VALUES (?, ?, 'Cellar', 0, 0)",
                ("loc_cellar", wid),
            )
        else:
            conn.execute(
                "INSERT INTO location_nodes (id, world_id, name, is_starting_location) VALUES (?, ?, 'Start Hub', 1)",
                ("loc_start", wid),
            )
            conn.execute(
                "INSERT INTO location_nodes (id, world_id, name, is_starting_location) VALUES (?, ?, 'Dock Gate', 0)",
                ("loc_spawn", wid),
            )
        conn.commit()
    finally:
        conn.close()

    migrated_repo = CantinaRepository(str(db_path), media_dir=str(media_dir))
    migrated_repo.init_db()

    check_conn = sqlite3.connect(str(db_path))
    try:
        ddl_row = check_conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='location_nodes'"
        ).fetchone()
        final_ddl = ddl_row[0] if ddl_row else ""
        assert "media_assets" in final_ddl
        assert "world_media" not in final_ddl
    finally:
        check_conn.close()

    migrated_world = migrated_repo.get_world(wid)
    assert migrated_world is not None
    by_id = {loc.id: loc for loc in migrated_world.locations}
    assert by_id["loc_start"].is_starting_location is True
    assert by_id["loc_start"].is_character_starting_location is False
    assert by_id["loc_spawn"].is_character_starting_location is with_existing_spawn_col
    if with_existing_spawn_col:
        assert by_id["loc_cellar"].is_character_starting_location is False


def test_zcc_roundtrip_preserves_is_character_starting_location_without_unsupported_fields(
    empty_repo: CantinaRepository,
) -> None:
    """Exporting and re-importing a world .zcc preserves is_character_starting_location and yields empty unsupported_fields."""
    user = seed_user(empty_repo, username="zcc_tester")
    world = seed_world(
        empty_repo,
        owner_id=user.id,
        name="Spawn Roundtrip World",
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Station Plaza",
                summary="Main hub.",
                description="Neon canopy overhead.",
                environmental_tags=["plaza"],
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="dock",
                name="Freight Dock",
                summary="Secondary dock.",
                description="Crates and mag-lifts.",
                environmental_tags=["dock"],
                is_character_starting_location=True,
            ),
            LocationNodeDraft(
                key="vault",
                name="Sub Vault",
                summary="Locked room.",
                description="Reinforced steel.",
                environmental_tags=["vault"],
                is_character_starting_location=False,
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hub",
                to_key="dock",
                direction_label="To Freight Dock",
                reverse_direction_label="To Station Plaza",
                compass_direction="E",
                distance_meters=90,
            ),
            LocationEdgeDraft(
                from_key="dock",
                to_key="vault",
                direction_label="To Sub Vault",
                reverse_direction_label="To Freight Dock",
                compass_direction="S",
                distance_meters=50,
            ),
        ],
    )

    zcc_bytes = build_zcc_export(
        empty_repo,
        character_ids=[],
        world_ids=[world.id],
        persona_ids=[],
        owner_id=user.id,
    )
    with zipfile.ZipFile(io.BytesIO(zcc_bytes), "r") as zf:
        worlds_payload = json.loads(zf.read("worlds.json"))
        exported_locs = {loc["name"]: loc for loc in worlds_payload[0]["locations"]}
        assert exported_locs["Freight Dock"]["is_character_starting_location"] is True
        assert exported_locs["Station Plaza"]["is_character_starting_location"] is False

    staged = inspect_uploaded_file(empty_repo, zcc_bytes, "spawn_roundtrip.zcc", user_id=user.id)
    committed = asyncio.run(
        commit_staged_import(
            empty_repo,
            ImportCommitRequest(staged_token=staged.staged_token),
            user_id=user.id,
        )
    )
    assert committed.success is True
    imported = next(
        w for w in empty_repo.list_worlds(owner_id=user.id)
        if w.id != world.id and w.name == committed.imported_worlds[0]
    )
    assert imported.unsupported_fields == {}
    imported_locs = {loc.name: loc for loc in imported.locations}
    assert imported_locs["Station Plaza"].is_starting_location is True
    assert imported_locs["Station Plaza"].is_character_starting_location is False
    assert imported_locs["Freight Dock"].is_character_starting_location is True
    assert imported_locs["Sub Vault"].is_character_starting_location is False


def test_green_lie_v4_flags_and_seed_copy_and_update_preserves_custom_spawns(
    showcase_api_env: tuple[TestClient, CantinaRepository, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Green Lie v4 seeds 7 public spawns, toggling sets seed_modified=1, and copy_and_update preserves custom spawns."""
    from app.config import settings

    monkeypatch.setattr(settings, "allow_self_registration", True)
    client, repo, _ = showcase_api_env
    res = client.post(
        "/api/auth/setup",
        json={"username": "seed_spawn_owner", "password": "StrongPassword123!"},
    )
    assert res.status_code == 200
    headers = {"Authorization": f"Bearer {res.json()['token']}"}

    w = client.get("/api/worlds", headers=headers).json()[0]
    assert w["seed_update"]["current_version"] == SHOWCASE_WORLD_SEED_VERSION == 4
    spawn_locs = [loc for loc in w["locations"] if loc["is_character_starting_location"]]
    assert len(spawn_locs) == 7
    player_start = next(loc for loc in w["locations"] if loc["is_starting_location"])
    assert player_start["is_character_starting_location"] is False

    # Toggling is_character_starting_location sets seed_modified = 1
    payload = _world_update_payload(w)
    toggled_target_id: str | None = None
    for loc in payload["locations"]:
        if not loc["is_starting_location"] and not loc["is_character_starting_location"]:
            loc["is_character_starting_location"] = True
            toggled_target_id = loc["id"]
            break
    assert toggled_target_id is not None

    edit_res = client.put(f"/api/worlds/{w['id']}", headers=headers, json=payload)
    assert edit_res.status_code == 200
    edited_w = edit_res.json()
    assert edited_w["seed_update"]["seed_modified"] is True

    # Rewind seed_version so update_available triggers, then run copy_and_update
    conn = repo._connect()
    try:
        conn.execute("UPDATE worlds SET seed_version = 3 WHERE id = ?", (edited_w["id"],))
        conn.commit()
    finally:
        conn.close()

    cu_res = client.post(
        f"/api/worlds/{edited_w['id']}/seed-update",
        headers=headers,
        json={"mode": "copy_and_update", "copy_name": "Green Lie Custom Spawns"},
    )
    assert cu_res.status_code == 200
    cu_body = cu_res.json()
    preserved = cu_body["preserved_copy"]
    updated = cu_body["updated_world"]
    assert preserved is not None
    assert preserved["name"] == "Green Lie Custom Spawns"
    preserved_by_id = {loc["id"]: loc for loc in preserved["locations"]}
    # Cloned world creates fresh location IDs, so match by room name.
    preserved_by_name = {loc["name"]: loc for loc in preserved["locations"]}
    toggled_name = next(
        loc["name"] for loc in edited_w["locations"] if loc["id"] == toggled_target_id
    )
    assert preserved_by_name[toggled_name]["is_character_starting_location"] is True
    assert len(preserved_by_id) == len(edited_w["locations"])
    assert len([loc for loc in updated["locations"] if loc["is_character_starting_location"]]) == 7


def test_create_campaign_validation_boundaries_return_422(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    """POST /api/campaigns enforces 422 validation on locations, starting_npc_parties, and start_focus='character'."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("camp_validator", role="admin")
    world = seed_world(
        repo,
        owner_id=user_id,
        name="Validation World",
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Dockside Cantina",
                summary="Main bar.",
                description="Warm light over steel booths.",
                environmental_tags=["bar"],
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="yard",
                name="Scrapyard Gate",
                summary="Spawn yard.",
                description="Gantry cranes loom above rusted shipping containers.",
                environmental_tags=["gate"],
                is_character_starting_location=True,
            ),
            LocationNodeDraft(
                key="alley",
                name="Back Alley",
                summary="Side alley.",
                description="Narrow service passage.",
                environmental_tags=["alley"],
                is_character_starting_location=False,
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hub",
                to_key="yard",
                direction_label="East to Scrapyard Gate",
                reverse_direction_label="West to Dockside Cantina",
                compass_direction="E",
                distance_meters=120,
            ),
            LocationEdgeDraft(
                from_key="hub",
                to_key="alley",
                direction_label="North to Back Alley",
                reverse_direction_label="South to Dockside Cantina",
                compass_direction="N",
                distance_meters=40,
            ),
        ],
    )
    hub_id = next(loc.id for loc in world.locations if loc.is_starting_location)
    yard_id = next(loc.id for loc in world.locations if loc.name == "Scrapyard Gate")
    alley_id = next(loc.id for loc in world.locations if loc.name == "Back Alley")

    c1 = seed_character(repo, owner_id=user_id, world_id=world.id, name="Kira")
    c2 = seed_character(repo, owner_id=user_id, world_id=world.id, name="Nyx")
    c3 = seed_character(repo, owner_id=user_id, world_id=world.id, name="Viktor")

    # 1. Unknown character_locations location ID -> 422
    r_bad_loc = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Bad Loc",
            "world_id": world.id,
            "character_id": c1.id,
            "character_ids": [c1.id],
            "character_locations": {c1.id: "loc_does_not_exist"},
        },
    )
    assert r_bad_loc.status_code == 422

    # 2. Overlap between start_in_party_character_ids and starting_npc_parties -> 422
    r_overlap_player = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Overlap Player",
            "world_id": world.id,
            "character_id": c1.id,
            "character_ids": [c1.id, c2.id],
            "character_locations": {c1.id: hub_id, c2.id: hub_id},
            "start_in_party_character_ids": [c1.id],
            "starting_npc_parties": [
                {
                    "leader_id": c1.id,
                    "member_ids": [c1.id, c2.id],
                    "location_id": hub_id,
                }
            ],
        },
    )
    assert r_overlap_player.status_code == 422

    # 3. Overlap between two starting_npc_parties -> 422
    r_overlap_npc = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Overlap NPC",
            "world_id": world.id,
            "character_id": c1.id,
            "character_ids": [c1.id, c2.id, c3.id],
            "character_locations": {c1.id: yard_id, c2.id: yard_id, c3.id: yard_id},
            "starting_npc_parties": [
                {"leader_id": c1.id, "member_ids": [c1.id, c2.id], "location_id": yard_id},
                {"leader_id": c2.id, "member_ids": [c2.id, c3.id], "location_id": yard_id},
            ],
        },
    )
    assert r_overlap_npc.status_code == 422

    # 4. < 2 members in starting_npc_parties -> 422
    r_singleton = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Too Small",
            "world_id": world.id,
            "character_id": c1.id,
            "character_ids": [c1.id, c2.id],
            "character_locations": {c1.id: yard_id, c2.id: hub_id},
            "starting_npc_parties": [
                {"leader_id": c1.id, "member_ids": [c1.id], "location_id": yard_id},
            ],
        },
    )
    assert r_singleton.status_code == 422

    # 5. Invalid leader_id not in member_ids -> 422
    r_bad_leader = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Bad Leader",
            "world_id": world.id,
            "character_id": c1.id,
            "character_ids": [c1.id, c2.id, c3.id],
            "character_locations": {c1.id: yard_id, c2.id: yard_id, c3.id: yard_id},
            "starting_npc_parties": [
                {"leader_id": c3.id, "member_ids": [c1.id, c2.id], "location_id": yard_id},
            ],
        },
    )
    assert r_bad_leader.status_code == 422

    # 6. Unknown party location_id -> 422
    r_bad_party_loc = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Bad Party Loc",
            "world_id": world.id,
            "character_id": c1.id,
            "character_ids": [c1.id, c2.id],
            "character_locations": {c1.id: yard_id, c2.id: yard_id},
            "starting_npc_parties": [
                {"leader_id": c1.id, "member_ids": [c1.id, c2.id], "location_id": "loc_missing"},
            ],
        },
    )
    assert r_bad_party_loc.status_code == 422

    # 7. Non-participant character in starting_npc_parties -> 422
    r_non_participant = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Non Participant Party",
            "world_id": world.id,
            "character_id": c1.id,
            "character_ids": [c1.id, c2.id],
            "character_locations": {c1.id: yard_id, c2.id: yard_id},
            "starting_npc_parties": [
                {"leader_id": c1.id, "member_ids": [c1.id, c3.id], "location_id": yard_id},
            ],
        },
    )
    assert r_non_participant.status_code == 422

    # 8. start_focus="character" targeting off-screen character -> 422
    r_offscreen_greeting = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Offscreen Greeting",
            "world_id": world.id,
            "character_id": c1.id,
            "character_ids": [c1.id, c2.id],
            "character_locations": {c1.id: yard_id, c2.id: yard_id},
            "start_focus": "character",
        },
    )
    assert r_offscreen_greeting.status_code == 422

    # 9. Valid API backward-compat: arbitrary world room for solo char + party location sync for NPC party members -> 200
    r_valid_sync = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "API Compat And Party Sync",
            "world_id": world.id,
            "character_id": c1.id,
            "character_ids": [c1.id, c2.id, c3.id],
            "character_locations": {c1.id: yard_id, c2.id: hub_id, c3.id: alley_id},
            "starting_npc_parties": [
                {
                    "leader_id": c1.id,
                    "member_ids": [c1.id, c2.id],
                    "location_id": yard_id,
                }
            ],
            "start_focus": "world",
        },
    )
    assert r_valid_sync.status_code == 200
    sync_bundle = r_valid_sync.json()
    assert sync_bundle["character_states"][c1.id]["current_location_id"] == yard_id
    assert sync_bundle["character_states"][c2.id]["current_location_id"] == yard_id
    assert sync_bundle["character_states"][c3.id]["current_location_id"] == alley_id


@pytest.mark.asyncio
async def test_zero_colocated_turn0_decoupling_and_turn1_solo_execution(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    """When all NPCs spawn off-screen, Turn 0 stays anchored at player start, emits no off-screen cognitions, and Turn 1 runs cleanly as '__solo__'."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("solo_spawn_tester", role="admin")
    world = seed_world(
        repo,
        owner_id=user_id,
        name="Distant Spawn World",
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Atrium Hub",
                summary="Quiet arrival hall.",
                description="Sunlight spills across tiled stone.",
                environmental_tags=["atrium"],
                is_starting_location=True,
                starting_message="*Morning quiet settles over the empty Atrium Hub.*",
            ),
            LocationNodeDraft(
                key="outpost",
                name="North Outpost",
                summary="Distant watchpost.",
                description="Wind rattles the steel shutters.",
                environmental_tags=["outpost"],
                is_character_starting_location=True,
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hub",
                to_key="outpost",
                direction_label="Road to North Outpost",
                reverse_direction_label="Road to Atrium Hub",
                compass_direction="N",
                distance_meters=300,
            )
        ],
    )
    hub = next(loc for loc in world.locations if loc.is_starting_location)
    outpost = next(loc for loc in world.locations if loc.is_character_starting_location)

    c1 = seed_character(repo, owner_id=user_id, world_id=world.id, name="Kira Vance")
    c2 = seed_character(repo, owner_id=user_id, world_id=world.id, name="Nyx")

    res = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Empty Room Opening",
            "world_id": world.id,
            "character_id": c1.id,
            "character_ids": [c1.id, c2.id],
            "character_locations": {c1.id: outpost.id, c2.id: outpost.id},
            "starting_npc_parties": [
                {
                    "name": "Outpost Watch",
                    "leader_id": c1.id,
                    "member_ids": [c1.id, c2.id],
                    "location_id": outpost.id,
                    "shared_goal": "Hold the perimeter.",
                }
            ],
            "start_focus": "world",
        },
    )
    assert res.status_code == 200
    bundle0 = res.json()
    camp_id = bundle0["campaign"]["id"]

    # Turn 0 state checks: player stays at hub; outpost is NOT visited; zero cognitions/speakers for player room
    assert bundle0["active_location"]["id"] == hub.id
    assert bundle0["current_world_snapshot"]["active_location_id"] == hub.id
    assert bundle0["current_world_snapshot"]["visited_location_ids"] == [hub.id]
    assert bundle0["present_character_ids"] == []
    assert bundle0["character_states"][c1.id]["current_location_id"] == outpost.id
    assert bundle0["character_states"][c2.id]["current_location_id"] == outpost.id

    # Materialized off-screen NPC party preserved accurately
    parties = bundle0["current_world_snapshot"]["parties"]
    assert len(parties) == 1
    assert parties[0]["name"] == "Outpost Watch"
    assert parties[0]["leader_id"] == c1.id
    assert set(parties[0]["member_ids"]) == {c1.id, c2.id}
    assert parties[0]["location_id"] == outpost.id
    assert parties[0]["shared_goal"] == "Hold the perimeter."

    root_turn = bundle0["active_branch_turns"][0]
    assert root_turn["actor_id"] == "__narrator__"
    assert root_turn["cognitions"] == {}
    assert root_turn["pre_turn"]["speaker_order"] == []
    assert root_turn["pre_turn"]["active_speaker_id"] is None

    # Subsequent Turn 1 solo action executes cleanly in offline fallback mode
    t1_events = []
    async for packet in _execute_turn_stream_events(
        campaign_id=camp_id,
        req=TurnSubmitRequest(
            user_message="I listen to the quiet hall and check the notice board.",
            narrative_mode="standard",
        ),
    ):
        t1_events.append(packet)

    event_names = [e["event"] for e in t1_events]
    assert "turn_saved" in event_names
    assert "phase5_complete" in event_names
    saved_turn = next(e["data"] for e in t1_events if e["event"] == "turn_saved")
    assert saved_turn["actor_id"] == "__solo__"
    assert saved_turn["cognitions"] == {}


def test_mid_campaign_map_update_keeps_character_starting_location_immutable(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    """PUT /api/campaigns/{id}/map rejects setting is_character_starting_location=True mid-campaign and preserves base values."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("map_immut_tester", role="admin")
    world = seed_world(
        repo,
        owner_id=user_id,
        name="Immutable Spawn Map",
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Hub Lounge",
                summary="Main hub.",
                description="Quiet tables.",
                environmental_tags=["lounge"],
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="bay",
                name="Cargo Bay",
                summary="Spawn bay.",
                description="Crates stacked high.",
                environmental_tags=["cargo"],
                is_character_starting_location=True,
            ),
            LocationNodeDraft(
                key="loft",
                name="Upper Loft",
                summary="Regular room.",
                description="Dusty beams.",
                environmental_tags=["loft"],
                is_character_starting_location=False,
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hub",
                to_key="bay",
                direction_label="To Cargo Bay",
                reverse_direction_label="To Hub Lounge",
                compass_direction="E",
                distance_meters=70,
            ),
            LocationEdgeDraft(
                from_key="hub",
                to_key="loft",
                direction_label="Up to Loft",
                reverse_direction_label="Down to Hub",
                compass_direction="N",
                distance_meters=25,
            ),
        ],
    )
    char = seed_character(repo, owner_id=user_id, world_id=world.id, name="Kira")
    camp_res = client.post(
        "/api/campaigns",
        headers=headers,
        json={"name": "Map Freeze Run", "world_id": world.id, "character_id": char.id},
    )
    assert camp_res.status_code == 200
    bundle0 = camp_res.json()
    camp_id = bundle0["campaign"]["id"]
    camp_world = bundle0["visible_locations"]
    loft = next(loc for loc in camp_world if loc["name"] == "Upper Loft")
    bay = next(loc for loc in camp_world if loc["name"] == "Cargo Bay")

    # 1. Reject enabling is_character_starting_location on an existing room mid-campaign
    bad_existing = client.put(
        f"/api/campaigns/{camp_id}/map",
        headers=headers,
        json={
            "containers": bundle0.get("visible_containers", []),
            "locations": [
                {**loc, "is_character_starting_location": True} if loc["id"] == loft["id"] else loc
                for loc in camp_world
            ],
            "edges": bundle0["visible_edges"],
        },
    )
    assert bad_existing.status_code == 400

    # 2. Reject disabling is_character_starting_location on an existing spawn mid-campaign
    bad_disable = client.put(
        f"/api/campaigns/{camp_id}/map",
        headers=headers,
        json={
            "containers": bundle0.get("visible_containers", []),
            "locations": [
                {**loc, "is_character_starting_location": False} if loc["id"] == bay["id"] else loc
                for loc in camp_world
            ],
            "edges": bundle0["visible_edges"],
        },
    )
    assert bad_disable.status_code == 400

    # 3. Reject creating a brand-new mid-campaign room with is_character_starting_location=True
    new_room = LocationNode(
        id="new_mid_spawn",
        world_id=world.id,
        name="Side Annex",
        summary="New annex.",
        description="Unpainted walls.",
        is_character_starting_location=True,
    ).model_dump()
    bad_new = client.put(
        f"/api/campaigns/{camp_id}/map",
        headers=headers,
        json={
            "containers": bundle0.get("visible_containers", []),
            "locations": [*camp_world, new_room],
            "edges": bundle0["visible_edges"],
        },
    )
    assert bad_new.status_code == 400

    # 4. Valid unrelated mid-campaign map edit preserves Cargo Bay's base spawn flag and omits it on new rooms
    ok_new = LocationNode(
        id="new_mid_room",
        world_id=world.id,
        name="Side Annex",
        summary="New annex.",
        description="Unpainted walls.",
        is_character_starting_location=False,
    ).model_dump()
    ok_res = client.put(
        f"/api/campaigns/{camp_id}/map",
        headers=headers,
        json={
            "containers": bundle0.get("visible_containers", []),
            "locations": [*camp_world, ok_new],
            "edges": [
                *bundle0["visible_edges"],
                {
                    "id": "e_annex_1",
                    "world_id": world.id,
                    "from_location_id": loft["id"],
                    "to_location_id": "new_mid_room",
                    "direction_label": "Door to Side Annex",
                    "compass_direction": "N",
                    "distance_meters": 20,
                },
                {
                    "id": "e_annex_2",
                    "world_id": world.id,
                    "from_location_id": "new_mid_room",
                    "to_location_id": loft["id"],
                    "direction_label": "Door to Upper Loft",
                    "compass_direction": "S",
                    "distance_meters": 20,
                },
            ],
        },
    )
    assert ok_res.status_code == 200
    reloaded = client.get(f"/api/campaigns/{camp_id}/state", headers=headers).json()
    reloaded_by_name = {loc["name"]: loc for loc in reloaded["visible_locations"]}
    assert reloaded_by_name["Cargo Bay"]["is_character_starting_location"] is True
    assert reloaded_by_name["Side Annex"]["is_character_starting_location"] is False


@pytest.mark.asyncio
async def test_clerk_placement_and_world_wizard_spawn_normalization(
    empty_repo: CantinaRepository,
) -> None:
    """Clerk starting placement groups co-located NPC parties in prompts/fallbacks, and World Wizard normalizes/seeds spawns."""
    user = seed_user(empty_repo, username="clerk_wiz_tester")
    world, locs = seed_linear_world(empty_repo, owner_id=user.id, names=("Plaza", "Alley"))
    hub = locs[0]
    kira = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Kira Vance")
    nyx = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Nyx")
    solo_vik = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Viktor")

    npc_party = StartingNpcPartySpec(
        name="Midnight Crew",
        leader_id=kira.id,
        member_ids=[kira.id, nyx.id],
        location_id=hub.id,
        shared_goal="Meet the informant",
    )

    fallback = build_fallback_placement_prose(
        [kira, nyx, solo_vik],
        starting_npc_parties=[npc_party],
    )
    assert "leading Midnight Crew" in fallback
    assert "with Midnight Crew" in fallback
    assert "Meet the informant" in fallback
    assert "You see Viktor nearby." in fallback

    mock_llm = AsyncMock()
    mock_llm.complete_text.return_value = "Kira Vance confers quietly with Nyx near the neon awning while Viktor checks his chronometer."
    profile = ModelProfile(provider="ollama", model="qwen2.5:7b", temperature=0.5, max_tokens=200)
    prose = await generate_clerk_starting_placement(
        world=world,
        location=hub,
        participant_characters=[kira, nyx, solo_vik],
        starting_npc_parties=[npc_party],
        profile=profile,
        llm_client=mock_llm,
        timeout_seconds=5.0,
    )
    assert "Kira Vance" in prose
    call_args, call_kwargs = mock_llm.complete_text.call_args
    sent_messages = call_args[0] if call_args else call_kwargs["messages"]
    assert "Midnight Crew" in sent_messages[1]["content"]
    assert "Meet the informant" in sent_messages[1]["content"]

    # World Wizard: fallback seeds outer_courtyard as Character Starting Location,
    # and _normalize_topology enforces player/character start mutual exclusivity.
    req = WorldWizardSeed(
        name="Observatory Coast",
        genre_and_tone="Atmospheric mystery",
        core_premise="A foggy coastal observatory and village",
    )
    fallback_draft = _fallback_world_expansion(req)
    start_node = next(loc for loc in fallback_draft.locations if loc.is_starting_location)
    assert start_node.is_character_starting_location is False
    by_key = {loc.key: loc for loc in fallback_draft.locations}
    assert by_key["outer_courtyard"].is_character_starting_location is True

    # Verify LocationNodeDraft model validator enforces mutual exclusivity directly
    validated_overlap = LocationNodeDraft(
        key="start",
        name="Main Hall",
        summary="Hall.",
        description="Stone hall.",
        environmental_tags=["hall"],
        is_starting_location=True,
        is_character_starting_location=True,
    )
    assert validated_overlap.is_starting_location is True
    assert validated_overlap.is_character_starting_location is False

    # Also test _normalize_topology when given an unvalidated draft node
    conflicting_draft = WorldWizardDraft.model_construct(
        name="Overlap Test",
        global_rules=fallback_draft.global_rules,
        containers=[],
        locations=[
            LocationNodeDraft.model_construct(
                key="start",
                name="Main Hall",
                summary="Hall.",
                description="Stone hall.",
                environmental_tags=["hall"],
                is_starting_location=True,
                is_character_starting_location=True,
                starting_message="",
                lore_nodes=[],
            ),
            LocationNodeDraft(
                key="gate",
                name="North Gate",
                summary="Gate.",
                description="Iron gate.",
                environmental_tags=["gate"],
                is_starting_location=False,
                is_character_starting_location=True,
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="start",
                to_key="gate",
                direction_label="North to Gate",
                reverse_direction_label="South to Hall",
                compass_direction="N",
                distance_meters=50,
            )
        ],
        lore_nodes=[],
    )
    normalized = _normalize_topology(conflicting_draft)
    norm_by_key = {loc.key: loc for loc in normalized.locations}
    assert norm_by_key["start"].is_starting_location is True
    assert norm_by_key["start"].is_character_starting_location is False
    assert norm_by_key["gate"].is_character_starting_location is True


@pytest.mark.asyncio
async def test_audit_hardening_dedup_prompt_sanitization_and_repo_guards(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Audit hardening: duplicate character_ids deduped, oversized/injected party metadata sanitized, and direct repo guards enforced."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("audit_hardening_user", role="admin")
    world = seed_world(
        repo,
        owner_id=user_id,
        name="Hardening Citadel",
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Arrival Hall",
                summary="Main hall.",
                description="High vaulted hall.",
                environmental_tags=["hall"],
                is_starting_location=True,
                starting_message="*Lanterns flicker across Arrival Hall.*",
            ),
            LocationNodeDraft(
                key="pier",
                name="Lower Pier",
                summary="Cold dock.",
                description="Wet wooden planks.",
                environmental_tags=["pier"],
                is_character_starting_location=True,
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hub",
                to_key="pier",
                direction_label="Down to Pier",
                reverse_direction_label="Up to Hall",
                compass_direction="S",
                distance_meters=60,
            )
        ],
    )
    hub_id = next(loc.id for loc in world.locations if loc.is_starting_location)
    pier_id = next(loc.id for loc in world.locations if loc.is_character_starting_location)
    c1 = seed_character(repo, owner_id=user_id, world_id=world.id, name="Kira")
    c2 = seed_character(repo, owner_id=user_id, world_id=world.id, name="Nyx")

    # 1. Duplicate character_ids on POST /api/campaigns deduplicated before Clerk staging & DB insert
    captured_participants: list[str] = []

    async def fake_clerk_placement(**kwargs):
        captured_participants.extend(c.id for c in kwargs["participant_characters"])
        return ""

    monkeypatch.setattr(
        "app.routers.campaigns.generate_clerk_starting_placement",
        fake_clerk_placement,
    )
    dup_res = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Dedup Check",
            "world_id": world.id,
            "character_id": c1.id,
            "character_ids": [c1.id, c2.id, c1.id, c2.id],
            "start_focus": "world",
        },
    )
    assert dup_res.status_code == 200
    assert captured_participants == [c1.id, c2.id]
    dup_npcs = {
        cid: rec
        for cid, rec in dup_res.json()["character_records"].items()
        if rec.get("character_scope") != "campaign_persona"
    }
    assert sorted(dup_npcs.keys()) == sorted([c1.id, c2.id])

    # 2. Schema bounds reject >120 char party name and >300 char shared_goal with 422
    too_long_name = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Too Long Party Name",
            "world_id": world.id,
            "character_id": c1.id,
            "character_ids": [c1.id, c2.id],
            "starting_npc_parties": [
                {
                    "member_ids": [c1.id, c2.id],
                    "location_id": hub_id,
                    "name": "X" * 121,
                }
            ],
        },
    )
    assert too_long_name.status_code == 422

    too_long_goal = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Too Long Goal",
            "world_id": world.id,
            "character_id": c1.id,
            "character_ids": [c1.id, c2.id],
            "starting_npc_parties": [
                {
                    "member_ids": [c1.id, c2.id],
                    "location_id": hub_id,
                    "shared_goal": "G" * 301,
                }
            ],
        },
    )
    assert too_long_goal.status_code == 422

    # 3. StartingNpcPartySpec collapses newlines; clerk_placement & XML renderer escape quotes/angle brackets
    collapsed = StartingNpcPartySpec(
        member_ids=[c1.id, c2.id],
        name='Watch\n"Squad"\t<Beta>',
        shared_goal="Hold\r\nthe\ngate",
    )
    assert collapsed.name == 'Watch "Squad" <Beta>'
    assert collapsed.shared_goal == "Hold the gate"

    fb_prose = build_fallback_placement_prose(
        [c1, c2],
        starting_npc_parties=[collapsed],
    )
    assert "<Beta>" not in fb_prose
    assert "\nWatch" not in fb_prose

    party_rec = PartyRecord(
        id="party_xml",
        name='Watch "Squad" <script>\ninject',
        member_ids=[c1.id, c2.id],
        leader_id=c1.id,
        location_id=hub_id,
        shared_goal='Hold "North"\n<tag>',
    )
    zone4_block = render_zone4_party_and_movement_blocks(
        active_parties=[party_rec],
        active_location_id=hub_id,
        active_location_name="Arrival Hall",
        present_characters=[c1, c2],
        pre_turn=PreTurnAnalysis(),
    )
    assert "&quot;" in zone4_block
    assert "&lt;script&gt;" in zone4_block
    assert "&lt;tag&gt;" in zone4_block
    assert "\ninject" not in zone4_block

    # 4. Direct repo.create_campaign guards + world-focus fallback prose never leaks off-screen greeting
    with pytest.raises(ValueError, match="Unknown starting location"):
        repo.create_campaign(
            name="Direct Bad Loc",
            world_id=world.id,
            character_id=c1.id,
            character_ids=[c1.id],
            character_locations={c1.id: "loc_nonexistent"},
            owner_id=user_id,
            start_focus="world",
        )

    with pytest.raises(ValueError, match="same location"):
        repo.create_campaign(
            name="Direct Bad Greeting",
            world_id=world.id,
            character_id=c1.id,
            character_ids=[c1.id],
            character_locations={c1.id: pier_id},
            owner_id=user_id,
            start_focus="character",
        )

    direct_world_camp = repo.create_campaign(
        name="Direct World Fallback",
        world_id=world.id,
        character_id=c1.id,
        character_ids=[c1.id],
        character_locations={c1.id: pier_id},
        owner_id=user_id,
        actor_id="__narrator__",
        start_focus="world",
        opening_prose=None,
    )
    direct_bundle = repo.get_campaign_state_bundle(direct_world_camp.id, owner_id=user_id)
    assert "Arrival Hall" in direct_bundle.active_branch_turns[0].raw_prose
    assert direct_bundle.present_character_ids == []
    assert direct_bundle.character_states[c1.id].current_location_id == pier_id

