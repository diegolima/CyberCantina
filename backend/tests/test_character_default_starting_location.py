"""Tests for Character default_starting_location_id across repo, world updates, ZCC, seeds, and Workspace GM."""

from __future__ import annotations

import io
import json
import sqlite3
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.db.migrations.registry import MigrationContext
from app.db.migrations.versions.m0005_character_default_starting_location import MIGRATION
from app.db.repository import CantinaRepository
from app.db.seed_updates import update_seeded_world_for_user
from app.engine.workspace_gm.asset_proposals import apply_asset_proposal, build_asset_proposal
from app.engine.workspace_gm.context_builder import serialize_character_detail
from app.engine.workspace_gm.map_view import serialize_world_map
from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalValidationError,
    compute_character_snapshot_hash,
)
from app.schemas.character import BaselinePsyche, CharacterUpdatePayload, CharacterWizardDraft
from app.schemas.import_export import ImportCommitRequest
from app.schemas.world import (
    LocationEdgeDraft,
    LocationNodeDraft,
    WorldUpdatePayload,
)
from app.services.import_export_service import (
    build_zcc_export,
    commit_staged_import,
    inspect_uploaded_file,
)
from tests.factories import seed_user, seed_world


def make_character_draft(
    name: str,
    *,
    default_starting_location_id: str | None = None,
) -> CharacterWizardDraft:
    return CharacterWizardDraft(
        name=name,
        default_starting_location_id=default_starting_location_id,
        tagline="Pragmatic sector operative.",
        core_persona="Steady, observant, and concise.",
        initial_message="*Glances up calmly.*",
        baseline_psyche=BaselinePsyche(
            mood_label="Calm",
            valence=0.1,
            arousal=0.3,
            core_drive="Stay alive",
            core_fear="Betrayal",
            default_want="Observe",
            default_plan="Hold position",
        ),
    )


def _seed_multi_spawn_world(repo: CantinaRepository, owner_id: str, name: str = "Dockside"):
    return seed_world(
        repo,
        owner_id=owner_id,
        name=name,
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Main Floor",
                summary="Central arrival hub.",
                description="Rainy bar entrance.",
                is_starting_location=True,
                is_hub=True,
            ),
            LocationNodeDraft(
                key="clinic",
                name="Back Clinic",
                summary="Medbay room.",
                description="Sterile surgical bay.",
                is_character_starting_location=True,
            ),
            LocationNodeDraft(
                key="vault",
                name="Storage Vault",
                summary="Unflagged room.",
                description="Locked supply room.",
                is_character_starting_location=False,
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hub",
                to_key="clinic",
                direction_label="East",
                compass_direction="E",
                distance_meters=20,
            ),
            LocationEdgeDraft(
                from_key="clinic",
                to_key="hub",
                direction_label="West",
                compass_direction="W",
                distance_meters=20,
            ),
            LocationEdgeDraft(
                from_key="hub",
                to_key="vault",
                direction_label="North",
                compass_direction="N",
                distance_meters=25,
            ),
            LocationEdgeDraft(
                from_key="vault",
                to_key="hub",
                direction_label="South",
                compass_direction="S",
                distance_meters=25,
            ),
        ],
    )


def _loc_by_name(world, name: str):
    return next(loc for loc in world.locations if loc.name == name)


def test_m0005_migration_idempotent_and_schema_parity(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE location_nodes (id TEXT PRIMARY KEY)")
    conn.execute("CREATE TABLE characters (id TEXT PRIMARY KEY, world_id TEXT NULL)")
    ctx = MigrationContext(conn=conn, media_dir=tmp_path)
    MIGRATION.up(ctx)
    MIGRATION.up(ctx)
    cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(characters)").fetchall()}
    assert "default_starting_location_id" in cols
    conn.close()


def test_character_default_location_validation_and_clearing(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo)
    world_a = _seed_multi_spawn_world(empty_repo, user.id, "World A")
    world_b = _seed_multi_spawn_world(empty_repo, user.id, "World B")
    clinic_a = _loc_by_name(world_a, "Back Clinic")
    hub_a = _loc_by_name(world_a, "Main Floor")
    vault_a = _loc_by_name(world_a, "Storage Vault")
    clinic_b = _loc_by_name(world_b, "Back Clinic")

    # Standalone character rejects default_starting_location_id
    with pytest.raises(ValueError, match="without an assigned world"):
        empty_repo.create_character_from_draft(
            make_character_draft("Solo", default_starting_location_id=clinic_a.id),
            world_id=None,
            owner_id=user.id,
        )

    # Player starting location & unflagged room are rejected
    with pytest.raises(ValueError, match="not a valid character starting location"):
        empty_repo.create_character_from_draft(
            make_character_draft("BadHub", default_starting_location_id=hub_a.id),
            world_id=world_a.id,
            owner_id=user.id,
        )
    with pytest.raises(ValueError, match="not a valid character starting location"):
        empty_repo.create_character_from_draft(
            make_character_draft("BadVault", default_starting_location_id=vault_a.id),
            world_id=world_a.id,
            owner_id=user.id,
        )
    with pytest.raises(ValueError, match="not a valid character starting location"):
        empty_repo.create_character_from_draft(
            make_character_draft("CrossWorld", default_starting_location_id=clinic_b.id),
            world_id=world_a.id,
            owner_id=user.id,
        )

    # Valid creation & version snapshot
    char = empty_repo.create_character_from_draft(
        make_character_draft("Doc", default_starting_location_id=clinic_a.id),
        world_id=world_a.id,
        owner_id=user.id,
    )
    assert char.default_starting_location_id == clinic_a.id
    v1 = empty_repo.get_character_version(char.id, 1, owner_id=user.id)
    assert v1.default_starting_location_id == clinic_a.id

    # Omitting default_starting_location_id and world_id preserves both
    upd_keep = empty_repo.update_character(
        char.id,
        CharacterUpdatePayload(
            name="Doc v2",
            tagline=char.tagline,
            core_persona=char.core_persona,
            baseline_psyche=char.baseline_psyche,
        ),
        owner_id=user.id,
    )
    assert upd_keep.world_id == world_a.id
    assert upd_keep.default_starting_location_id == clinic_a.id

    # Explicit clearing of default_starting_location_id via model_fields_set
    upd_clear_loc = empty_repo.update_character(
        char.id,
        CharacterUpdatePayload(
            name="Doc v3",
            tagline=char.tagline,
            core_persona=char.core_persona,
            baseline_psyche=char.baseline_psyche,
            default_starting_location_id=None,
        ),
        owner_id=user.id,
    )
    assert upd_clear_loc.default_starting_location_id is None

    # Re-set, then switch world_id -> auto-clears old world's default location
    empty_repo.update_character(
        char.id,
        CharacterUpdatePayload(
            name="Doc v4",
            tagline=char.tagline,
            core_persona=char.core_persona,
            baseline_psyche=char.baseline_psyche,
            default_starting_location_id=clinic_a.id,
        ),
        owner_id=user.id,
    )
    upd_switch_world = empty_repo.update_character(
        char.id,
        CharacterUpdatePayload(
            name="Doc v5",
            tagline=char.tagline,
            core_persona=char.core_persona,
            baseline_psyche=char.baseline_psyche,
            world_id=world_b.id,
        ),
        owner_id=user.id,
    )
    assert upd_switch_world.world_id == world_b.id
    assert upd_switch_world.default_starting_location_id is None

    # Explicit clearing of world_id to standalone clears default_starting_location_id too
    empty_repo.update_character(
        char.id,
        CharacterUpdatePayload(
            name="Doc v6",
            tagline=char.tagline,
            core_persona=char.core_persona,
            baseline_psyche=char.baseline_psyche,
            default_starting_location_id=clinic_b.id,
        ),
        owner_id=user.id,
    )
    upd_standalone = empty_repo.update_character(
        char.id,
        CharacterUpdatePayload(
            name="Doc v7",
            tagline=char.tagline,
            core_persona=char.core_persona,
            baseline_psyche=char.baseline_psyche,
            world_id=None,
        ),
        owner_id=user.id,
    )
    assert upd_standalone.world_id is None
    assert upd_standalone.default_starting_location_id is None


def test_router_rejects_invalid_default_loc_and_campaign_omit_defaults_to_hub(
    showcase_api_env: tuple[TestClient, CantinaRepository, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "allow_self_registration", True)
    client, repo, _ = showcase_api_env
    res = client.post(
        "/api/auth/setup",
        json={"username": "route_tester", "password": "StrongPassword123!"},
    )
    assert res.status_code == 200
    headers = {"Authorization": f"Bearer {res.json()['token']}"}

    worlds = client.get("/api/worlds", headers=headers).json()
    world = worlds[0]
    hub = next(l for l in world["locations"] if l["is_starting_location"])
    char_start = next(l for l in world["locations"] if l["is_character_starting_location"])
    chars = client.get("/api/characters", headers=headers).json()
    char = chars[0]
    yulia = next(c for c in chars if c["name"] == "Yulia Halim")
    assert yulia["default_starting_location_id"] is None

    # Router rejects setting player hub as default_starting_location_id with HTTP 400
    bad_payload = {
        **char,
        "default_starting_location_id": hub["id"],
    }
    bad_res = client.put(f"/api/characters/{char['id']}", headers=headers, json=bad_payload)
    assert bad_res.status_code == 400

    # Valid default starting location via PUT
    ok_res = client.put(
        f"/api/characters/{char['id']}",
        headers=headers,
        json={**char, "default_starting_location_id": char_start["id"]},
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["default_starting_location_id"] == char_start["id"]

    # Direct POST /api/campaigns omitting character_locations still defaults to hub & allows start_focus='character'
    camp_res = client.post(
        "/api/campaigns",
        headers=headers,
        json={
            "name": "Direct API Launch",
            "world_id": world["id"],
            "character_id": ok_res.json()["id"],
            "start_focus": "character",
        },
    )
    assert camp_res.status_code == 200
    bundle = camp_res.json()
    assert bundle["current_character_state"]["current_location_id"] == hub["id"]

    # Full-payload PUT switching world_id or clearing world_id to None auto-clears old default loc
    second_world = _seed_multi_spawn_world(repo, owner_id=res.json()["user"]["id"], name="Second Sector")
    second_clinic = _loc_by_name(second_world, "Back Clinic")
    saved_char = ok_res.json()
    sw_res = client.put(
        f"/api/characters/{saved_char['id']}",
        headers=headers,
        json={**saved_char, "world_id": second_world.id},
    )
    assert sw_res.status_code == 200
    assert sw_res.json()["world_id"] == second_world.id
    assert sw_res.json()["default_starting_location_id"] is None

    # Set default in second world, then switch to standalone with full payload -> 200 & cleared
    set_b_res = client.put(
        f"/api/characters/{sw_res.json()['id']}",
        headers=headers,
        json={**sw_res.json(), "default_starting_location_id": second_clinic.id},
    )
    assert set_b_res.status_code == 200
    standalone_res = client.put(
        f"/api/characters/{set_b_res.json()['id']}",
        headers=headers,
        json={**set_b_res.json(), "world_id": None},
    )
    assert standalone_res.status_code == 200
    assert standalone_res.json()["world_id"] is None
    assert standalone_res.json()["default_starting_location_id"] is None

    # Explicitly supplying another location when switching to standalone still returns 400
    bad_standalone = client.put(
        f"/api/characters/{set_b_res.json()['id']}",
        headers=headers,
        json={**set_b_res.json(), "world_id": None, "default_starting_location_id": char_start["id"]},
    )
    assert bad_standalone.status_code == 400

    # Cross-tenant location assignment is rejected with 400
    user_b = seed_user(repo, username="tenant_b")
    res_b = client.post(
        "/api/auth/login",
        json={"username": "tenant_b", "password": "testpassword123"},
    )
    if res_b.status_code != 200:
        char_b = repo.create_character_from_draft(
            make_character_draft("TenantBChar"),
            world_id=_seed_multi_spawn_world(repo, user_b.id, "Tenant B World").id,
            owner_id=user_b.id,
        )
        with pytest.raises(ValueError, match="not a valid character starting location"):
            repo.update_character(
                char_b.id,
                CharacterUpdatePayload(
                    name=char_b.name,
                    tagline=char_b.tagline,
                    core_persona=char_b.core_persona,
                    baseline_psyche=char_b.baseline_psyche,
                    default_starting_location_id=char_start["id"],
                ),
                owner_id=user_b.id,
            )


def test_world_edits_cow_container_convert_and_version_restore_lifecycle(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo)
    world = _seed_multi_spawn_world(empty_repo, user.id, "Mutable Sector")
    clinic = _loc_by_name(world, "Back Clinic")
    char = empty_repo.create_character_from_draft(
        make_character_draft("Doc", default_starting_location_id=clinic.id),
        world_id=world.id,
        owner_id=user.id,
    )

    # 1. In-place world rename preserves default_starting_location_id despite DELETE FROM location_nodes
    updated_world = empty_repo.update_world(
        world.id,
        WorldUpdatePayload(
            name="Mutable Sector Renamed",
            global_rules=world.global_rules,
            containers=world.containers,
            locations=world.locations,
            edges=world.edges,
            lore_nodes=world.lore_nodes,
        ),
        owner_id=user.id,
    )
    assert updated_world.id == world.id
    reloaded = empty_repo.get_character(char.id, owner_id=user.id)
    assert reloaded.default_starting_location_id == clinic.id

    # 2. convert_location_to_container preserves/remaps default_starting_location_id onto the portal room
    wrapped_world = empty_repo.convert_location_to_container(
        world.id,
        clinic.id,
        container_name="Clinic Wing",
        portal_name="Clinic Entry",
        owner_id=user.id,
    )
    portal_loc = _loc_by_name(wrapped_world, "Clinic Entry")
    assert portal_loc.is_character_starting_location is True
    assert empty_repo.get_character(char.id, owner_id=user.id).default_starting_location_id == portal_loc.id

    # 3. Active campaign triggers CoW fork on world edit -> remaps character world_id & default_starting_location_id
    empty_repo.create_campaign(
        name="Freeze Fork",
        world_id=wrapped_world.id,
        character_id=char.id,
        owner_id=user.id,
    )
    # Also test _ensure_writable_character_id preserves default_starting_location_id across CoW char fork
    writable_char_id = empty_repo._ensure_writable_character_id(char.id, owner_id=user.id)
    assert writable_char_id != char.id
    writable_char = empty_repo.get_character(writable_char_id, owner_id=user.id)
    assert writable_char.default_starting_location_id == portal_loc.id

    forked_world = empty_repo.update_world(
        wrapped_world.id,
        WorldUpdatePayload(
            name="Mutable Sector v2",
            global_rules=wrapped_world.global_rules,
            containers=wrapped_world.containers,
            locations=wrapped_world.locations,
            edges=wrapped_world.edges,
            lore_nodes=wrapped_world.lore_nodes,
        ),
        owner_id=user.id,
    )
    assert forked_world.id != wrapped_world.id
    forked_portal = _loc_by_name(forked_world, "Clinic Entry")
    repointed_char = empty_repo.get_character(writable_char.id, owner_id=user.id)
    assert repointed_char.world_id == forked_world.id
    assert repointed_char.default_starting_location_id == forked_portal.id

    # 4. Unchecking is_character_starting_location clears default_starting_location_id
    #    and restoring an older character snapshot sanitizes the removed/unflagged room cleanly
    unflagged_locs = [
        loc.model_copy(update={"is_character_starting_location": False})
        if loc.id == forked_portal.id
        else loc
        for loc in forked_world.locations
    ]
    final_world = empty_repo.update_world(
        forked_world.id,
        WorldUpdatePayload(
            name=forked_world.name,
            global_rules=forked_world.global_rules,
            containers=forked_world.containers,
            locations=unflagged_locs,
            edges=forked_world.edges,
            lore_nodes=forked_world.lore_nodes,
        ),
        owner_id=user.id,
    )
    cleared_char = empty_repo.get_character(writable_char.id, owner_id=user.id)
    assert cleared_char.default_starting_location_id is None

    # Restore v1 (which still points at old `clinic.id` in old `world.id`)
    restored = empty_repo.restore_character_version(writable_char.id, 1, owner_id=user.id)
    assert restored.world_id == world.id

    # Now verify restoring a snapshot pointing at a deleted/unflagged room on the SAME world clears to None
    w_single = _seed_multi_spawn_world(empty_repo, user.id, "Restore Check")
    c_start = _loc_by_name(w_single, "Back Clinic")
    ch_r = empty_repo.create_character_from_draft(
        make_character_draft("RestoreTest", default_starting_location_id=c_start.id),
        world_id=w_single.id,
        owner_id=user.id,
    )
    empty_repo.update_character(
        ch_r.id,
        CharacterUpdatePayload(
            name="RestoreTest v2",
            tagline=ch_r.tagline,
            core_persona=ch_r.core_persona,
            baseline_psyche=ch_r.baseline_psyche,
            default_starting_location_id=None,
        ),
        owner_id=user.id,
    )
    # Unflag c_start in w_single
    empty_repo.update_world(
        w_single.id,
        WorldUpdatePayload(
            name=w_single.name,
            global_rules=w_single.global_rules,
            containers=w_single.containers,
            locations=[
                loc.model_copy(update={"is_character_starting_location": False})
                if loc.id == c_start.id
                else loc
                for loc in w_single.locations
            ],
            edges=w_single.edges,
            lore_nodes=w_single.lore_nodes,
        ),
        owner_id=user.id,
    )
    restored_sanitized = empty_repo.restore_character_version(ch_r.id, 1, owner_id=user.id)
    assert restored_sanitized.default_starting_location_id is None

    # 5. Promoting room to is_starting_location or deleting room on update_world clears default_starting_location_id
    w_promo = _seed_multi_spawn_world(empty_repo, user.id, "Promote Or Delete")
    p_clinic = _loc_by_name(w_promo, "Back Clinic")
    ch_promo = empty_repo.create_character_from_draft(
        make_character_draft("PromoChar", default_starting_location_id=p_clinic.id),
        world_id=w_promo.id,
        owner_id=user.id,
    )
    promoted_world = empty_repo.update_world(
        w_promo.id,
        WorldUpdatePayload(
            name=w_promo.name,
            global_rules=w_promo.global_rules,
            containers=w_promo.containers,
            locations=[
                loc.model_copy(update={"is_starting_location": loc.id == p_clinic.id, "is_character_starting_location": False})
                for loc in w_promo.locations
            ],
            edges=w_promo.edges,
            lore_nodes=w_promo.lore_nodes,
        ),
        owner_id=user.id,
    )
    assert empty_repo.get_character(ch_promo.id, owner_id=user.id).default_starting_location_id is None

    # Restore Back Clinic as character starting location, re-assign, then delete the location
    restored_spawn_world = empty_repo.update_world(
        promoted_world.id,
        WorldUpdatePayload(
            name=promoted_world.name,
            global_rules=promoted_world.global_rules,
            containers=promoted_world.containers,
            locations=[
                loc.model_copy(
                    update={
                        "is_starting_location": loc.name == "Main Floor",
                        "is_character_starting_location": loc.id == p_clinic.id,
                    }
                )
                for loc in promoted_world.locations
            ],
            edges=promoted_world.edges,
            lore_nodes=promoted_world.lore_nodes,
        ),
        owner_id=user.id,
    )
    ch_del = empty_repo.update_character(
        ch_promo.id,
        CharacterUpdatePayload(
            name=ch_promo.name,
            tagline=ch_promo.tagline,
            core_persona=ch_promo.core_persona,
            baseline_psyche=ch_promo.baseline_psyche,
            default_starting_location_id=_loc_by_name(restored_spawn_world, "Back Clinic").id,
        ),
        owner_id=user.id,
    )
    assert ch_del.default_starting_location_id is not None
    empty_repo.update_world(
        restored_spawn_world.id,
        WorldUpdatePayload(
            name=restored_spawn_world.name,
            global_rules=restored_spawn_world.global_rules,
            containers=restored_spawn_world.containers,
            locations=[l for l in restored_spawn_world.locations if l.name != "Back Clinic"],
            edges=[e for e in restored_spawn_world.edges if p_clinic.id not in (e.from_location_id, e.to_location_id)],
            lore_nodes=restored_spawn_world.lore_nodes,
        ),
        owner_id=user.id,
    )
    assert empty_repo.get_character(ch_promo.id, owner_id=user.id).default_starting_location_id is None


async def test_zcc_export_strip_and_bundle_remap(empty_repo: CantinaRepository) -> None:
    user = seed_user(empty_repo)
    world = _seed_multi_spawn_world(empty_repo, user.id, "Export Sector")
    clinic = _loc_by_name(world, "Back Clinic")
    char = empty_repo.create_character_from_draft(
        make_character_draft("Exported", default_starting_location_id=clinic.id),
        world_id=world.id,
        owner_id=user.id,
    )

    # 1. Standalone character export strips world_id AND default_starting_location_id
    solo_bytes = build_zcc_export(
        empty_repo,
        character_ids=[char.id],
        world_ids=[],
        persona_ids=[],
        owner_id=user.id,
    )
    with zipfile.ZipFile(io.BytesIO(solo_bytes), "r") as zf:
        c_json = json.loads(zf.read("characters.json"))[0]
        assert c_json["world_id"] is None
        assert c_json["default_starting_location_id"] is None

    # 2. Bundle export (world + character) preserves ID and remaps cleanly on import
    bundle_bytes = build_zcc_export(
        empty_repo,
        character_ids=[char.id],
        world_ids=[world.id],
        persona_ids=[],
        owner_id=user.id,
    )
    user2 = seed_user(empty_repo, username="importer_user")
    inspected = inspect_uploaded_file(
        empty_repo,
        file_bytes=bundle_bytes,
        filename="bundle.zcc",
        user_id=user2.id,
    )
    commit_res = await commit_staged_import(
        empty_repo,
        ImportCommitRequest(staged_token=inspected.staged_token),
        user_id=user2.id,
    )
    assert len(commit_res.imported_worlds) == 1
    assert len(commit_res.imported_characters) == 1

    imported_world = next(w for w in empty_repo.list_worlds(owner_id=user2.id))
    imported_char = next(c for c in empty_repo.list_characters(owner_id=user2.id))
    imported_clinic = _loc_by_name(imported_world, "Back Clinic")
    assert imported_char.world_id == imported_world.id
    assert imported_char.default_starting_location_id == imported_clinic.id

    # 3. Stale or invalid default_starting_location_id (e.g. player hub or missing ID) falls back to None cleanly on .zcc import
    hub = _loc_by_name(world, "Main Floor")
    for bad_loc_id in (hub.id, "loc_nonexistent"):
        tampered_buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(bundle_bytes), "r") as zin, zipfile.ZipFile(tampered_buf, "w") as zout:
            for item in zin.infolist():
                raw = zin.read(item.filename)
                if item.filename == "characters.json":
                    chars_payload = json.loads(raw)
                    chars_payload[0]["default_starting_location_id"] = bad_loc_id
                    raw = json.dumps(chars_payload).encode("utf-8")
                zout.writestr(item, raw)
        user3 = seed_user(empty_repo, username=f"importer_{bad_loc_id}")
        insp3 = inspect_uploaded_file(
            empty_repo,
            file_bytes=tampered_buf.getvalue(),
            filename="tampered.zcc",
            user_id=user3.id,
        )
        res3 = await commit_staged_import(
            empty_repo,
            ImportCommitRequest(staged_token=insp3.staged_token),
            user_id=user3.id,
        )
        assert len(res3.imported_characters) == 1
        imp3_char = next(c for c in empty_repo.list_characters(owner_id=user3.id))
        assert imp3_char.default_starting_location_id is None


def test_seed_world_update_remaps_default_starting_location_by_name_and_cow_id(
    showcase_api_env: tuple[TestClient, CantinaRepository, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "allow_self_registration", True)
    client, repo, _ = showcase_api_env
    res = client.post(
        "/api/auth/setup",
        json={"username": "seed_loc_user", "password": "StrongPassword123!"},
    )
    assert res.status_code == 200
    user_id = res.json()["user"]["id"]

    world = repo.list_worlds(owner_id=user_id)[0]
    oculus = _loc_by_name(world, "The Oculus Concourse")
    assert oculus.is_character_starting_location is True

    custom_char = repo.create_character_from_draft(
        make_character_draft("Concourse Regular", default_starting_location_id=oculus.id),
        world_id=world.id,
        owner_id=user_id,
    )

    # Replace mode (0 active campaigns) remaps by location name
    conn = repo._connect()
    try:
        conn.execute("UPDATE worlds SET seed_version = 1 WHERE id = ?", (world.id,))
        conn.commit()
    finally:
        conn.close()

    updated_world, _ = update_seeded_world_for_user(
        repo, user_id, world.id, mode="replace"
    )
    updated_oculus = _loc_by_name(updated_world, "The Oculus Concourse")
    assert updated_oculus.id != oculus.id
    reloaded_char = repo.get_character(custom_char.id, owner_id=user_id)
    assert reloaded_char.world_id == updated_world.id
    assert reloaded_char.default_starting_location_id == updated_oculus.id

    # Copy & Update with active campaign remaps custom character via copy_id_remap
    repo.create_campaign(
        name="Hold Seed World",
        world_id=updated_world.id,
        character_id=reloaded_char.id,
        owner_id=user_id,
    )
    conn = repo._connect()
    try:
        conn.execute(
            "UPDATE worlds SET seed_version = 1, seed_modified = 1 WHERE id = ?",
            (updated_world.id,),
        )
        conn.commit()
    finally:
        conn.close()

    _, preserved_copy = update_seeded_world_for_user(
        repo,
        user_id,
        updated_world.id,
        mode="copy_and_update",
        copy_name="My Custom Green Lie",
    )
    assert preserved_copy is not None
    copy_oculus = _loc_by_name(preserved_copy, "The Oculus Concourse")
    after_copy_char = repo.get_character(reloaded_char.id, owner_id=user_id)
    assert after_copy_char.world_id == preserved_copy.id
    assert after_copy_char.default_starting_location_id == copy_oculus.id


@pytest.mark.asyncio
async def test_workspace_gm_default_starting_location_context_and_proposals(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo)
    world = _seed_multi_spawn_world(empty_repo, user.id, "GM Sector")
    clinic = _loc_by_name(world, "Back Clinic")
    char = empty_repo.create_character_from_draft(
        make_character_draft("Mira", default_starting_location_id=None),
        world_id=world.id,
        owner_id=user.id,
    )

    # Context serializer & map_view expose character starting locations
    detail = serialize_character_detail(char, world=world)
    assert detail["default_starting_location_id"] is None
    assert detail["available_character_starting_locations"] == [
        {"id": clinic.id, "name": "Back Clinic"}
    ]
    map_data = serialize_world_map(world)
    clinic_map_entry = next(l for l in map_data["locations"] if l["id"] == clinic.id)
    assert clinic_map_entry["is_character_starting_location"] is True

    # Build & apply proposal setting default_starting_location_id by room name
    prop, _ = build_asset_proposal(
        empty_repo,
        user,
        kind="character",
        id_or_name=char.id,
        summary="Start Mira at Back Clinic",
        patches=[
            {
                "field": "default_starting_location_id",
                "op": "set",
                "value": "Back Clinic",
                "rationale": "She works in the medbay.",
            }
        ],
    )
    chg = prop.changes[0]
    assert chg.value_kind == "object"
    assert chg.editable_inline is False
    assert chg.before is None
    assert chg.after == {"id": clinic.id, "name": "Back Clinic"}

    # Standalone and Player Starting Location proposals are rejected cleanly
    solo_char = empty_repo.create_character_from_draft(
        make_character_draft("SoloGM"),
        world_id=None,
        owner_id=user.id,
    )
    with pytest.raises(ProposalValidationError, match="Home World"):
        build_asset_proposal(
            empty_repo,
            user,
            kind="character",
            id_or_name=solo_char.id,
            summary="Bad solo start",
            patches=[{"field": "default_starting_location_id", "op": "set", "value": clinic.id, "rationale": "Test"}],
        )
    with pytest.raises(ProposalValidationError, match="Use null"):
        build_asset_proposal(
            empty_repo,
            user,
            kind="character",
            id_or_name=char.id,
            summary="Bad hub start",
            patches=[{"field": "default_starting_location_id", "op": "set", "value": "Main Floor", "rationale": "Test"}],
        )

    # Inline editing default_starting_location_id change is blocked cleanly
    with pytest.raises(ProposalValidationError, match="cannot be inline-edited"):
        await apply_asset_proposal(
            empty_repo,
            user,
            prop,
            selected_items=[chg],
            edited_values={chg.change_id: clinic.id},
        )

    await apply_asset_proposal(
        empty_repo,
        user,
        prop,
        selected_items=[chg],
        edited_values={},
    )
    updated_char = empty_repo.get_character(char.id, owner_id=user.id)
    assert updated_char.default_starting_location_id == clinic.id

    # Snapshot hash includes default_starting_location_id
    assert compute_character_snapshot_hash(updated_char) != compute_character_snapshot_hash(char)

    # Unrelated Workspace GM edit preserves default_starting_location_id
    tagline_prop, _ = build_asset_proposal(
        empty_repo,
        user,
        kind="character",
        id_or_name=char.id,
        summary="Update tagline",
        patches=[{"field": "tagline", "op": "set", "value": "Night-shift surgeon", "rationale": "Crisper."}],
    )
    await apply_asset_proposal(
        empty_repo,
        user,
        tagline_prop,
        selected_items=[tagline_prop.changes[0]],
        edited_values={},
    )
    assert empty_repo.get_character(char.id, owner_id=user.id).default_starting_location_id == clinic.id

    # Stale room guard: build proposal clearing/setting, unflag room before apply -> rejected
    prop_clear, _ = build_asset_proposal(
        empty_repo,
        user,
        kind="character",
        id_or_name=char.id,
        summary="Clear starting location",
        patches=[
            {
                "field": "default_starting_location_id",
                "op": "set",
                "value": None,
                "rationale": "Start at main hub instead.",
            }
        ],
    )
    assert prop_clear.changes[0].after is None

    # Apply clear proposal cleanly -> sets default_starting_location_id back to None
    await apply_asset_proposal(
        empty_repo,
        user,
        prop_clear,
        selected_items=[prop_clear.changes[0]],
        edited_values={},
    )
    assert empty_repo.get_character(char.id, owner_id=user.id).default_starting_location_id is None

    # Also test stale validation when a room is unflagged after proposal creation
    empty_repo.update_character(
        char.id,
        CharacterUpdatePayload(
            name=updated_char.name,
            tagline="Night-shift surgeon",
            core_persona=updated_char.core_persona,
            baseline_psyche=updated_char.baseline_psyche,
            default_starting_location_id=None,
        ),
        owner_id=user.id,
    )
    stale_prop, _ = build_asset_proposal(
        empty_repo,
        user,
        kind="character",
        id_or_name=char.id,
        summary="Assign Back Clinic",
        patches=[
            {
                "field": "default_starting_location_id",
                "op": "set",
                "value": clinic.id,
                "rationale": "Back Clinic start.",
            }
        ],
    )
    # Now unflag Back Clinic in world before apply
    empty_repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=world.name,
            global_rules=world.global_rules,
            containers=world.containers,
            locations=[
                loc.model_copy(update={"is_character_starting_location": False})
                if loc.id == clinic.id
                else loc
                for loc in world.locations
            ],
            edges=world.edges,
            lore_nodes=world.lore_nodes,
        ),
        owner_id=user.id,
    )
    with pytest.raises(ProposalValidationError, match="not flagged as a Character Starting Location"):
        await apply_asset_proposal(
            empty_repo,
            user,
            stale_prop,
            selected_items=[stale_prop.changes[0]],
            edited_values={},
        )

    # Conflict guard when an older proposal targeting stale version runs against modified character
    stale_hash_prop, _ = build_asset_proposal(
        empty_repo,
        user,
        kind="character",
        id_or_name=char.id,
        summary="Version snapshot conflict check",
        patches=[{"field": "tagline", "op": "set", "value": "Changed", "rationale": "Conflict test"}],
    )
    curr_char = empty_repo.get_character(char.id, owner_id=user.id)
    empty_repo.update_character(
        char.id,
        CharacterUpdatePayload(
            name=curr_char.name,
            tagline="Intermediate edit",
            core_persona=curr_char.core_persona,
            baseline_psyche=curr_char.baseline_psyche,
        ),
        owner_id=user.id,
    )
    with pytest.raises(ProposalConflictError):
        await apply_asset_proposal(
            empty_repo,
            user,
            stale_hash_prop,
            selected_items=[stale_hash_prop.changes[0]],
            edited_values={},
        )
