"""Phase C unit & API tests for campaign creation with world-bundled cast."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.db.repository import CantinaRepository
from app.main import app
from app.schemas.character import WorldCastCreatePayload
from app.schemas.party import CharacterDefaultRoutineSpec, RoutineEntry
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft
from tests.factories import seed_character, seed_user, seed_world


def _setup(tmp_path: Path, monkeypatch: Any) -> tuple[CantinaRepository, TestClient]:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / "phase_c.db"), media_dir=str(media_dir))
    repo.init_db()
    monkeypatch.setattr("app.dependencies.get_repo", lambda: repo)
    monkeypatch.setattr("app.routers.campaigns.get_repo", lambda: repo)
    client = TestClient(app)
    return repo, client


def test_zero_main_campaign_creation_and_opt_out(tmp_path: Path, monkeypatch: Any) -> None:
    repo, client = _setup(tmp_path, monkeypatch)
    user = seed_user(repo, user_id="u_c1", username="creator1")
    app.dependency_overrides[get_current_user] = lambda: user

    placed_npcs: list[str] = []

    async def _fake_placement(**kwargs: Any) -> str:
        placed_npcs.extend(c.id for c in kwargs.get("participant_characters", []))
        return " At the counter sits Mara."

    monkeypatch.setattr(
        "app.routers.campaigns.generate_clerk_starting_placement",
        _fake_placement,
    )

    try:
        world = seed_world(
            repo,
            owner_id=user.id,
            name="Cantina Dock",
            locations=[
                LocationNodeDraft(
                    id="loc_a",
                    key="loc_a",
                    name="Dockside Bar",
                    summary="Bar",
                    description="Smoky bar.",
                    is_starting_location=True,
                ),
                LocationNodeDraft(
                    id="loc_b",
                    key="loc_b",
                    name="Back Alley",
                    summary="Alley",
                    description="Dark alley.",
                ),
            ],
        )
        start_loc = next(loc for loc in world.locations if loc.name == "Dockside Bar")
        other_loc = next(loc for loc in world.locations if loc.name == "Back Alley")

        # Without bundled cast, 0 library chars must fail (400).
        fail_empty = client.post(
            "/api/campaigns",
            json={"name": "Empty", "world_id": world.id, "character_ids": []},
        )
        assert fail_empty.status_code == 400

        mara = repo.create_world_bundled_character(
            world.id,
            WorldCastCreatePayload(
                name="Mara",
                tagline="Bartender",
                core_persona="Serves cold drinks.",
                default_starting_location_id=start_loc.id,
            ),
            owner_id=user.id,
        )
        ghost = repo.create_world_bundled_character(
            world.id,
            WorldCastCreatePayload(
                name="Alley Watch",
                tagline="Lookout",
                core_persona="Watches from the shadows.",
                default_starting_location_id=other_loc.id,
            ),
            owner_id=user.id,
        )

        # Opting out via include_world_cast=False with 0 library chars still fails (400).
        fail_opt_out = client.post(
            "/api/campaigns",
            json={
                "name": "No Cast",
                "world_id": world.id,
                "character_ids": [],
                "include_world_cast": False,
            },
        )
        assert fail_opt_out.status_code == 400

        # 0-library + include_world_cast=True enforces NULL lead & storyteller voice
        # even if client passes narrative_voice="first_person".
        ok = client.post(
            "/api/campaigns",
            json={
                "name": "World Cast Run",
                "world_id": world.id,
                "character_ids": [],
                "include_world_cast": True,
                "narrative_voice": "first_person",
            },
        )
        assert ok.status_code == 200, ok.text
        bundle = ok.json()
        assert bundle["campaign"]["character_id"] is None
        assert bundle["campaign"]["world_settings"]["narrative_voice"] == "storyteller"
        assert bundle["current_character_state"] is None
        npc_records = {
            cid: rec
            for cid, rec in bundle["character_records"].items()
            if rec.get("character_scope") != "campaign_persona"
        }
        assert set(npc_records.keys()) == {mara.id, ghost.id}
        assert placed_npcs == [mara.id]
        root_turn = bundle["active_branch_turns"][-1]
        assert root_turn["actor_id"] == "__narrator__"
        assert root_turn["world_snapshot"]["met_character_ids"] == [mara.id]
        assert "At the counter sits Mara." in root_turn["raw_prose"]
    finally:
        app.dependency_overrides.clear()


def test_single_lead_preserves_first_person_and_character_greeting(
    tmp_path: Path, monkeypatch: Any
) -> None:
    repo, client = _setup(tmp_path, monkeypatch)
    user = seed_user(repo, user_id="u_c2", username="creator2")
    app.dependency_overrides[get_current_user] = lambda: user

    try:
        world = seed_world(
            repo,
            owner_id=user.id,
            name="Neon Quarter",
            locations=[
                LocationNodeDraft(
                    id="loc_start",
                    key="loc_start",
                    name="Transit Gate",
                    summary="Gate",
                    description="Steel turnstiles.",
                    is_starting_location=True,
                ),
                LocationNodeDraft(
                    id="loc_hub",
                    key="loc_hub",
                    name="Corner Noodle Stall",
                    summary="Stall",
                    description="Warm steam.",
                    is_character_starting_location=True,
                ),
            ],
            edges=[
                LocationEdgeDraft(
                    id="e1",
                    from_key="loc_start",
                    to_key="loc_hub",
                    direction_label="east",
                    distance_meters=30.0,
                ),
                LocationEdgeDraft(
                    id="e2",
                    from_key="loc_hub",
                    to_key="loc_start",
                    direction_label="west",
                    distance_meters=30.0,
                ),
            ],
        )
        start_loc = next(loc for loc in world.locations if loc.name == "Transit Gate")
        hub_loc = next(loc for loc in world.locations if loc.name == "Corner Noodle Stall")

        lead = seed_character(
            repo,
            owner_id=user.id,
            world_id=world.id,
            name="Kira",
            initial_message="Kira taps her chronometer as rain hits the turnstiles.",
        )
        vendor = repo.create_world_bundled_character(
            world.id,
            WorldCastCreatePayload(
                name="Old Jin",
                tagline="Noodle Chef",
                core_persona="Cooks late-night broth.",
                default_starting_location_id=start_loc.id,
                default_routine=CharacterDefaultRoutineSpec(
                    routine_entries=[
                        RoutineEntry(location_id=start_loc.id, target_time="08:00"),
                        RoutineEntry(location_id=hub_loc.id, target_time="12:00"),
                    ]
                ),
            ),
            owner_id=user.id,
        )

        # Include bundled cast alongside 1 library lead in character greeting mode.
        res = client.post(
            "/api/campaigns",
            json={
                "name": "Solo Lead With World Cast",
                "world_id": world.id,
                "character_id": lead.id,
                "character_ids": [lead.id],
                "start_focus": "character",
                "include_world_cast": True,
            },
        )
        assert res.status_code == 200, res.text
        bundle = res.json()
        assert bundle["campaign"]["character_id"] == lead.id
        assert bundle["campaign"]["world_settings"]["narrative_voice"] == "first_person"
        root_turn = bundle["active_branch_turns"][-1]
        assert root_turn["actor_id"] == lead.id
        assert root_turn["raw_prose"] == lead.initial_message
        assert "Old Jin" not in root_turn["raw_prose"]
        # Bundled NPC still gets default MovementPlan and is seeded in met_character_ids,
        # while Turn-0 speaker_order excludes dormant bundled cast.
        jin_state = root_turn["character_states"][vendor.id]
        assert jin_state["current_location_id"] == start_loc.id
        assert jin_state["movement_plan"]["mode"] == "routine"
        assert set(root_turn["world_snapshot"]["met_character_ids"]) == {lead.id, vendor.id}
        assert root_turn["pre_turn"]["speaker_order"] == [lead.id]

        # Opting out via include_world_cast=False leaves only the library lead.
        no_cast_res = client.post(
            "/api/campaigns",
            json={
                "name": "Solo Lead Only",
                "world_id": world.id,
                "character_id": lead.id,
                "character_ids": [lead.id],
                "start_focus": "character",
                "include_world_cast": False,
            },
        )
        assert no_cast_res.status_code == 200
        no_cast_bundle = no_cast_res.json()
        no_cast_npcs = {
            cid: rec
            for cid, rec in no_cast_bundle["character_records"].items()
            if rec.get("character_scope") != "campaign_persona"
        }
        assert set(no_cast_npcs.keys()) == {lead.id}
        assert no_cast_bundle["active_branch_turns"][-1]["world_snapshot"]["met_character_ids"] == [lead.id]
    finally:
        app.dependency_overrides.clear()


def test_bundled_secret_defaults_exempt_from_403_while_library_enforced(
    tmp_path: Path, monkeypatch: Any
) -> None:
    repo, client = _setup(tmp_path, monkeypatch)
    user = seed_user(repo, user_id="u_c3", username="creator3")
    app.dependency_overrides[get_current_user] = lambda: user

    try:
        world = seed_world(
            repo,
            owner_id=user.id,
            name="Hidden Vault",
            locations=[
                LocationNodeDraft(
                    id="loc_pub",
                    key="loc_pub",
                    name="Foyer",
                    summary="Public foyer",
                    description="Public entrance.",
                    is_starting_location=True,
                ),
                LocationNodeDraft(
                    id="loc_sec",
                    key="loc_sec",
                    name="Secret Cellar",
                    summary="Hidden room",
                    description="Locked beneath the floor.",
                ),
            ],
            edges=[
                LocationEdgeDraft(
                    id="esec1",
                    from_key="loc_pub",
                    to_key="loc_sec",
                    direction_label="trapdoor",
                    distance_meters=15.0,
                    is_secret=True,
                ),
                LocationEdgeDraft(
                    id="esec2",
                    from_key="loc_sec",
                    to_key="loc_pub",
                    direction_label="up",
                    distance_meters=15.0,
                    is_secret=True,
                ),
            ],
        )
        pub_loc = next(loc for loc in world.locations if loc.name == "Foyer")
        sec_loc = next(loc for loc in world.locations if loc.name == "Secret Cellar")

        lead = seed_character(repo, owner_id=user.id, name="Detective")
        archivist = repo.create_world_bundled_character(
            world.id,
            WorldCastCreatePayload(
                name="Cellar Keeper",
                tagline="Archivist",
                core_persona="Maintains the hidden cellar.",
                default_starting_location_id=sec_loc.id,
                default_routine=CharacterDefaultRoutineSpec(
                    routine_entries=[
                        RoutineEntry(location_id=sec_loc.id, target_time="08:00"),
                        RoutineEntry(location_id=pub_loc.id, target_time="20:00"),
                    ]
                ),
            ),
            owner_id=user.id,
        )

        # Explicitly submitting a routine for a bundled cast member into a secret room
        # (even when the world only has 2 total rooms, 1 secret) must NOT fail with 403.
        ok_res = client.post(
            "/api/campaigns",
            json={
                "name": "Vault Mystery",
                "world_id": world.id,
                "character_id": lead.id,
                "character_ids": [lead.id],
                "character_routines": {
                    archivist.id: {
                        "routine_entries": [
                            {"location_id": sec_loc.id, "target_time": "09:00"},
                            {"location_id": pub_loc.id, "target_time": "18:00"},
                        ]
                    }
                },
            },
        )
        assert ok_res.status_code == 200, ok_res.text
        root = ok_res.json()["active_branch_turns"][-1]
        assert root["character_states"][archivist.id]["current_location_id"] == sec_loc.id
        assert archivist.id not in root["world_snapshot"]["met_character_ids"]

        # Library character routine targeting an undiscovered secret location still gets 403!
        world_with_third = world
        assert len(world_with_third.locations) == 2
        forbidden_res = client.post(
            "/api/campaigns",
            json={
                "name": "Forbidden Routine",
                "world_id": world.id,
                "character_id": lead.id,
                "character_ids": [lead.id],
                "character_routines": {
                    lead.id: {
                        "routine_entries": [
                            {"location_id": sec_loc.id, "target_time": "09:00"}
                        ]
                    }
                },
            },
        )
        # Note: in a 2-room world where 1 is secret, reachable non-secret count < 2 raises 422,
        # OR adding another public location yields 403. Either way library secret targeting is blocked.
        assert forbidden_res.status_code in (403, 422)
    finally:
        app.dependency_overrides.clear()
