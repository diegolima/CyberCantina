"""Phase B unit & API integration tests for world-bundled cast lifecycle and .zcc I/O."""

from __future__ import annotations

import asyncio
import io
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.auth import get_current_user
from app.config import settings
from app.db.repository import CantinaRepository
from app.db.seed_updates import update_seeded_world_for_user
from app.main import app
from app.schemas.character import (
    CognitionBlock,
    ItemInstance,
    WorldCastCreatePayload,
)
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn import PreTurnAnalysis, WorldStateSnapshot
from app.schemas.world import (
    CampaignSaveWorldRequest,
    LocationEdgeDraft,
    LocationNodeDraft,
    WorldLoreNodeDraft,
    WorldUpdatePayload,
)
from app.services.zcc.exporter import build_campaign_zcc_export_to_file, build_zcc_export
from app.services.zcc.importer import commit_staged_import
from app.services.zcc.inspector import inspect_uploaded_file
from tests.factories import seed_campaign, seed_character, seed_user, seed_world


def _setup_repo_and_client(tmp_path: Path) -> tuple[CantinaRepository, TestClient]:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / "phase_b.db"), media_dir=str(media_dir))
    repo.init_db()
    client = TestClient(app)
    return repo, client


def test_world_cast_router_crud_ownership_and_cloning(tmp_path: Path, monkeypatch: Any) -> None:
    repo, client = _setup_repo_and_client(tmp_path)
    monkeypatch.setattr("app.routers.world_cast.get_repo", lambda: repo)
    monkeypatch.setattr("app.routers.world_cast.run_entity_pruner", lambda: None)
    monkeypatch.setattr("app.routers.characters.get_repo", lambda: repo)

    u1 = seed_user(repo, user_id="u1", username="owner1")
    u2 = seed_user(repo, user_id="u2", username="other2")
    world = seed_world(
        repo,
        owner_id=u1.id,
        name="Outpost",
        locations=[
            LocationNodeDraft(id="l1", key="l1", name="Dock", summary="Gate", description="Main dock.", is_starting_location=True),
            LocationNodeDraft(id="l2", key="l2", name="Backroom", summary="Secret", description="Hidden backroom."),
        ],
        edges=[
            LocationEdgeDraft(from_key="l1", to_key="l2", direction_label="E", distance_meters=10, is_secret=True),
        ],
    )
    secret_loc = next(loc for loc in world.locations if loc.name == "Backroom")
    lib_hero = seed_character(repo, owner_id=u1.id, world_id=world.id, name="Hero")

    app.dependency_overrides[get_current_user] = lambda: u1
    try:
        # POST /api/worlds/{world_id}/cast with full-sheet fields, then Quick-Edit omitting them
        res = client.post(
            f"/api/worlds/{world.id}/cast",
            json={
                "name": "Barkeep Mara",
                "tagline": "Quiet Drink Mixer",
                "address_aliases": ["mara", "barkeep"],
                "core_persona": "Knows every Spacer by drink.",
                "default_starting_location_id": secret_loc.id,
                "temperament_archetype": "steady_anchor",
                "species": "Replicant",
                "character_bio": "Former orbital rig machinist.",
                "equipped": [{"id": "eq1", "name": "Chrome Flask", "flags": []}],
                "memory_shards": [
                    {
                        "title": "Harbor Oath",
                        "content": "Never rats out dockworkers.",
                        "keywords": ["oath"],
                        "emotional_weight": 0.8,
                    }
                ],
            },
        )
        assert res.status_code == 200, res.text
        created = res.json()
        assert created["character_scope"] == "world_bundled"
        assert created["default_starting_location_id"] == secret_loc.id
        cid = created["id"]

        # GET /api/characters hides world_bundled; GET /api/worlds/{id}/cast lists it
        assert [c["id"] for c in client.get("/api/characters").json()] == [lib_hero.id]
        assert [c["id"] for c in client.get(f"/api/worlds/{world.id}/cast").json()] == [cid]

        # Quick-Edit PUT omitting full-sheet fields must preserve them (zero data loss)
        upd = client.put(
            f"/api/worlds/{world.id}/cast/{cid}",
            json={
                "name": "Barkeep Mara",
                "tagline": "Veteran Bartender",
                "address_aliases": ["mara", "bartender"],
                "core_persona": "Polishes glasses calmly.",
                "default_starting_location_id": secret_loc.id,
            },
        )
        assert upd.status_code == 200
        upd_json = upd.json()
        assert upd_json["tagline"] == "Veteran Bartender"
        assert upd_json["species"] == "Replicant"
        assert upd_json["character_bio"] == "Former orbital rig machinist."
        assert upd_json["equipped"][0]["name"] == "Chrome Flask"
        assert upd_json["memory_shards"][0]["title"] == "Harbor Oath"

        # Upload real portrait via character router, copy to library, then prune source
        img_buf = io.BytesIO()
        Image.new("RGB", (32, 32), color=(40, 120, 200)).save(img_buf, format="PNG")
        img_buf.seek(0)
        port_res = client.post(
            f"/api/characters/{cid}/portraits/default",
            files={"file": ("mara.png", img_buf.getvalue(), "image/png")},
        )
        assert port_res.status_code == 200, port_res.text
        assert port_res.json()["portraits"].get("default")

        # POST /api/characters/{cid}/copy-to-library
        copy_res = client.post(
            f"/api/characters/{cid}/copy-to-library",
            json={"name": "Mara Standalone", "clear_world_link": True},
        )
        assert copy_res.status_code == 200
        copied = copy_res.json()
        assert copied["character_scope"] == "library"
        assert copied["world_id"] is None
        assert copied["name"] == "Mara Standalone"
        assert copied["portraits"]["default"].startswith("/api/media/assets/")

        # Negative case: import-from-library rejects world_bundled source (400)
        bad_imp = client.post(
            f"/api/worlds/{world.id}/cast/import-from-library",
            json={"source_character_id": cid},
        )
        assert bad_imp.status_code == 400

        # Non-admin media quota check (413) when cloning legacy dir bytes exceeds quota
        legacy_dir = Path(repo.media_dir) / "characters" / lib_hero.id / "portraits"
        legacy_dir.mkdir(parents=True, exist_ok=True)
        (legacy_dir / "default.webp").write_bytes(b"x" * 2048)
        prev_quota = settings.user_media_quota_mb
        settings.user_media_quota_mb = 0.001
        app.dependency_overrides[get_current_user] = lambda: u1.model_copy(update={"role": "user"})
        try:
            quota_res = client.post(
                f"/api/worlds/{world.id}/cast/import-from-library",
                json={"source_character_id": lib_hero.id},
            )
            assert quota_res.status_code == 413
        finally:
            settings.user_media_quota_mb = prev_quota
            app.dependency_overrides[get_current_user] = lambda: u1
            (legacy_dir / "default.webp").unlink(missing_ok=True)

        # POST /api/worlds/{world_id}/cast/import-from-library
        imp_res = client.post(
            f"/api/worlds/{world.id}/cast/import-from-library",
            json={"source_character_id": lib_hero.id},
        )
        assert imp_res.status_code == 200
        imported_cast = imp_res.json()
        assert imported_cast["character_scope"] == "world_bundled"
        assert imported_cast["world_id"] == world.id

        # Ownership barrier for u2
        app.dependency_overrides[get_current_user] = lambda: u2
        assert client.get(f"/api/worlds/{world.id}/cast").status_code in (403, 404)
        assert client.post(
            f"/api/characters/{cid}/copy-to-library", json={}
        ).status_code in (403, 404)

        # Quick-create with temperament_archetype="proud_rival" and no baseline_psyche seeds archetype worldview
        app.dependency_overrides[get_current_user] = lambda: u1
        arch_res = client.post(
            f"/api/worlds/{world.id}/cast",
            json={
                "name": "Rival Vex",
                "tagline": "Dock Syndicate Fixer",
                "core_persona": "Knows every customs inspector by price.",
                "temperament_archetype": "proud_rival",
            },
        )
        assert arch_res.status_code == 200, arch_res.text
        arch_json = arch_res.json()
        assert arch_json["baseline_psyche"]["temperament"]["archetype"] == "proud_rival"
        assert arch_json["baseline_psyche"]["initial_worldview"]["agency"] == pytest.approx(0.8)
        assert arch_json["baseline_psyche"]["initial_worldview"]["benevolence"] == pytest.approx(-0.3)
        for field in ("core_drive", "core_fear", "default_want", "default_plan"):
            assert arch_json["baseline_psyche"][field]

        # Partial baseline_psyche without motivational fields (stale cached client shape) hydrates defensively
        partial_res = client.post(
            f"/api/worlds/{world.id}/cast",
            json={
                "name": "Partial Rival",
                "tagline": "Smuggler Baron",
                "core_persona": "Never explains twice.",
                "baseline_psyche": {
                    "temperament": {
                        "archetype": "proud_rival",
                        "relational_inertia": 0.84,
                        "negativity_ratio": 4,
                        "theta_pos_base": 0.18,
                        "theta_neg_base": -0.12,
                        "composure_resilience": 1.4,
                    },
                    "initial_worldview": {
                        "benevolence": -0.3,
                        "belonging": -0.1,
                        "agency": 0.8,
                    },
                },
            },
        )
        assert partial_res.status_code == 200, partial_res.text
        partial_json = partial_res.json()
        assert partial_json["baseline_psyche"]["temperament"]["archetype"] == "proud_rival"
        assert partial_json["baseline_psyche"]["core_drive"] == "Smuggler Baron"
        assert partial_json["baseline_psyche"]["core_fear"]
        assert partial_json["baseline_psyche"]["default_want"]
        assert partial_json["baseline_psyche"]["default_plan"]

        # GET /api/worlds/{id}/delete-impact reports bundled_cast_count
        monkeypatch.setattr("app.routers.worlds.get_repo", lambda: repo)
        impact_res = client.get(f"/api/worlds/{world.id}/delete-impact")
        assert impact_res.status_code == 200
        assert impact_res.json()["bundled_cast_count"] == 4

        # DELETE /api/worlds/{world_id}/cast/{cid} + prune keeps copied lib portrait asset alive
        del_res = client.delete(f"/api/worlds/{world.id}/cast/{cid}")
        assert del_res.status_code == 200
        repo.prune_pending_deletion_characters()
        asset_id = copied["portraits"]["default"].rsplit("/", 1)[-1]
        asset_rec = repo.get_media_asset(asset_id)
        assert asset_rec is not None
        assert repo.resolve_asset_disk_path(asset_rec).is_file()
        assert {c["id"] for c in client.get(f"/api/worlds/{world.id}/cast").json()} == {
            imported_cast["id"],
            arch_json["id"],
            partial_json["id"],
        }
    finally:
        app.dependency_overrides.clear()


def test_cow_world_edit_delete_prune_and_save_world_from_campaign(tmp_path: Path) -> None:
    repo, _ = _setup_repo_and_client(tmp_path)
    user = seed_user(repo, user_id="u_life", username="life_user")
    world = seed_world(
        repo,
        owner_id=user.id,
        name="Harbor",
        locations=[
            LocationNodeDraft(id="h1", key="h1", name="Pier", summary="Pier", description="Main pier.", is_starting_location=True),
            LocationNodeDraft(id="h2", key="h2", name="Vault", summary="Secret", description="Vault."),
        ],
        edges=[
            LocationEdgeDraft(from_key="h1", to_key="h2", direction_label="E", distance_meters=12, is_secret=True),
        ],
        lore_nodes=[
            WorldLoreNodeDraft(id="a1", title="Harbor Seal", content="Brass seal", category="artifact", entity_tags=["seal"], keywords=["seal"]),
        ],
    )
    secret_loc = next(loc for loc in world.locations if loc.name == "Vault")
    art = world.lore_nodes[0]
    bundled = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Quartermaster Reed",
            tagline="Keyholder",
            core_persona="Guards cargo manifests.",
            default_starting_location_id=secret_loc.id,
            equipped=[ItemInstance(id="i1", name="Seal", flags=["artifact"], lore_id=art.id)],
        ),
        owner_id=user.id,
    )
    lib_char = seed_character(repo, owner_id=user.id, world_id=world.id, name="Lead Sailor")
    camp = seed_campaign(repo, owner_id=user.id, world_id=world.id, character_id=lib_char.id)

    # Save World Preview reports bundled_cast_count & Save As carries bundled cast forward
    preview = repo.get_campaign_save_world_preview(camp.id, owner_id=user.id)
    assert preview.bundled_cast_count == 1
    assert [lc.id for lc in preview.update_impact.linked_characters] == [lib_char.id]  # type: ignore[union-attr]

    saved_resp = asyncio.run(
        repo.asave_world_from_campaign(
            camp.id,
            CampaignSaveWorldRequest(mode="save_as", name="Harbor Snapshot"),
            owner_id=user.id,
        )
    )
    assert saved_resp.world.bundled_cast_count == 1
    saved_cast = repo.list_world_cast(saved_resp.world.id, owner_id=user.id)
    assert len(saved_cast) == 1
    assert saved_cast[0].id != bundled.id
    assert saved_cast[0].equipped[0].lore_id is not None

    # Save As world deleted when no campaign uses it -> FK-safe prune deletes bundled cast + world
    impact = repo.get_world_delete_impact(saved_resp.world.id, owner_id=user.id)
    assert impact["bundled_cast_count"] == 1
    repo.mark_world_pending_deletion(saved_resp.world.id, owner_id=user.id)
    assert repo.get_world(saved_resp.world.id).bundled_cast_count == 0
    pruned = repo.prune_pending_deletion_worlds()
    assert saved_resp.world.id in pruned
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT 1 FROM characters WHERE id = ?", (saved_cast[0].id,)).fetchone() is None

    # CoW World Edit when active campaign uses world: clones bundled cast to new world, freezes old
    updated_world = repo.update_world(
        world.id,
        WorldUpdatePayload(
            name="Harbor v2",
            global_rules=world.global_rules,
            containers=world.containers,
            locations=world.locations,
            edges=world.edges,
            lore_nodes=world.lore_nodes,
        ),
        owner_id=user.id,
    )
    assert updated_world.id != world.id
    assert updated_world.bundled_cast_count == 1
    new_cast = repo.list_world_cast(updated_world.id, owner_id=user.id)
    assert len(new_cast) == 1
    assert new_cast[0].id != bundled.id
    assert new_cast[0].default_starting_location_id is not None
    # CoW world fork remaps artifact lore_id rather than wiping it
    assert new_cast[0].equipped[0].lore_id == updated_world.lore_nodes[0].id
    assert "artifact" in new_cast[0].equipped[0].flags
    # Frozen original bundled row kept for running campaign with pending_deletion = 1
    assert repo.get_character(bundled.id).pending_deletion is True
    assert repo.get_character(lib_char.id).world_id == updated_world.id

    # Cross-world campaign still referencing a world_bundled char keeps pending world alive (no IntegrityError)
    w_temp = seed_world(
        repo,
        owner_id=user.id,
        name="Drydock Temp",
        locations=[LocationNodeDraft(id="d1", key="d1", name="Bay", summary="Bay", description="Bay.", is_starting_location=True)],
    )
    w_other = seed_world(
        repo,
        owner_id=user.id,
        name="Other Station",
        locations=[LocationNodeDraft(id="o1", key="o1", name="Deck", summary="Deck", description="Deck.", is_starting_location=True)],
    )
    temp_bundled = repo.create_world_bundled_character(
        w_temp.id,
        WorldCastCreatePayload(name="Bay Welder", tagline="Welder", core_persona="Welds hulls."),
        owner_id=user.id,
    )
    other_hero = seed_character(repo, owner_id=user.id, world_id=w_other.id, name="Captain")
    camp_cross = seed_campaign(repo, owner_id=user.id, world_id=w_other.id, character_id=other_hero.id)
    with repo._connect() as conn:
        conn.execute(
            "INSERT INTO campaign_characters (campaign_id, character_id, joined_at_turn_id, created_at) VALUES (?, ?, NULL, '2026-01-01T00:00:00Z')",
            (camp_cross.id, temp_bundled.id),
        )
        conn.commit()
    repo.mark_world_pending_deletion(w_temp.id, owner_id=user.id)
    pruned_cross = repo.prune_pending_deletion_worlds()
    assert w_temp.id not in pruned_cross
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT 1 FROM worlds WHERE id = ?", (w_temp.id,)).fetchone() is not None
        assert conn.execute("SELECT 1 FROM characters WHERE id = ?", (temp_bundled.id,)).fetchone() is not None


def test_seed_update_copy_preserves_world_bundled_cast(tmp_path: Path) -> None:
    repo, _ = _setup_repo_and_client(tmp_path)
    user = seed_user(repo, user_id="u_seed", username="seed_user")
    from app.db.seed_catalog import SHOWCASE_WORLD_SEED_KEY

    world = seed_world(
        repo,
        owner_id=user.id,
        name="The Green Lie",
        locations=[
            LocationNodeDraft(id="g1", key="g1", name="The Atrium Dock", summary="Atrium", description="Dock.", is_starting_location=True),
            LocationNodeDraft(id="g2", key="g2", name="Lower Maintenance Spine", summary="Spine", description="Spine."),
        ],
    )
    secret_loc = next(loc for loc in world.locations if loc.name == "Lower Maintenance Spine")
    with repo._connect() as conn:
        conn.execute(
            "UPDATE worlds SET seed_key = ?, seed_version = 1, seed_modified = 1 WHERE id = ?",
            (SHOWCASE_WORLD_SEED_KEY, world.id),
        )
        conn.commit()
    bundled = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Spine Tech",
            tagline="Maintainer",
            core_persona="Works the ducts.",
            default_starting_location_id=secret_loc.id,
        ),
        owner_id=user.id,
    )
    lib_char = seed_character(repo, owner_id=user.id, world_id=world.id, name="Custom Traveler")
    seed_campaign(repo, owner_id=user.id, world_id=world.id, character_id=lib_char.id)

    _updated_w, preserved_copy = update_seeded_world_for_user(
        repo,
        user.id,
        world.id,
        mode="copy_and_update",
        copy_name="My Old Green Lie",
    )
    assert preserved_copy is not None
    assert preserved_copy.bundled_cast_count == 1
    preserved_cast = repo.list_world_cast(preserved_copy.id, owner_id=user.id)
    assert len(preserved_cast) == 1
    assert preserved_cast[0].id != bundled.id
    assert preserved_cast[0].default_starting_location_id is not None


def test_zcc_world_and_null_lead_campaign_round_trip(tmp_path: Path) -> None:
    repo, _ = _setup_repo_and_client(tmp_path)
    user = seed_user(repo, user_id="u_zcc", username="zcc_user")
    world = seed_world(
        repo,
        owner_id=user.id,
        name="Station Zero",
        locations=[
            LocationNodeDraft(id="s1", key="s1", name="Airlock", summary="Gate", description="Airlock.", is_starting_location=True),
            LocationNodeDraft(id="s2", key="s2", name="Control", summary="Secret", description="Control."),
        ],
        edges=[
            LocationEdgeDraft(from_key="s1", to_key="s2", direction_label="N", distance_meters=10, is_secret=True),
        ],
    )
    secret_loc = next(loc for loc in world.locations if loc.name == "Control")
    bundled = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Chief Engineer Nix",
            tagline="Reactor Watcher",
            address_aliases=["nix", "chief"],
            core_persona="Taps pipes and mutters readings.",
            default_starting_location_id=secret_loc.id,
        ),
        owner_id=user.id,
    )

    # 1. Export world alone -> includes bundled cast in archive, nested in inspector
    zcc_bytes = build_zcc_export(
        repo,
        character_ids=[],
        world_ids=[world.id],
        persona_ids=[],
        owner_id=user.id,
    )
    staged = inspect_uploaded_file(repo, zcc_bytes, "station.zcc", user.id)
    assert staged.characters == []
    assert len(staged.worlds) == 1
    assert staged.worlds[0].bundled_cast_count == 1

    user_import = seed_user(repo, user_id="u_imp", username="importer")
    staged_u2 = inspect_uploaded_file(repo, zcc_bytes, "station.zcc", user_import.id)
    from app.schemas.import_export import ImportCommitRequest

    commit_res = asyncio.run(
        commit_staged_import(
            repo,
            ImportCommitRequest(staged_token=staged_u2.staged_token),
            user_import.id,
        )
    )
    assert commit_res.success
    assert commit_res.imported_characters == []
    imported_worlds = repo.list_worlds(owner_id=user_import.id)
    assert len(imported_worlds) == 1
    assert imported_worlds[0].bundled_cast_count == 1
    imp_cast = repo.list_world_cast(imported_worlds[0].id, owner_id=user_import.id)
    assert imp_cast[0].character_scope == "world_bundled"
    assert imp_cast[0].address_aliases == ["nix", "chief"]
    assert imp_cast[0].default_starting_location_id is not None

    # 2. Campaign export & import with NULL campaign.character_id and met_character_ids
    persona = repo.create_persona(PersonaCreatePayload(name="Observer"), owner_id=user.id)
    with repo._connect() as conn:
        conn.execute(
            """
            INSERT INTO campaigns (id, owner_id, name, world_id, character_id, persona_id, persona_snapshot_json, world_settings_json, active_leaf_turn_id, created_at)
            VALUES ('camp_zcc_null', ?, 'Null Lead Run', ?, NULL, ?, ?, '{}', NULL, '2026-01-01T00:00:00Z')
            """,
            (user.id, world.id, persona.id, persona.model_dump_json()),
        )
        conn.execute(
            "INSERT INTO campaign_characters (campaign_id, character_id, joined_at_turn_id, created_at) VALUES ('camp_zcc_null', ?, NULL, '2026-01-01T00:00:00Z')",
            (bundled.id,),
        )
        conn.commit()
    repo.save_turn_node(
        turn_id="t0_zcc",
        campaign_id="camp_zcc_null",
        parent_turn_id=None,
        depth_index=0,
        user_message="",
        actor_id="__solo__",
        raw_prose="You dock at Station Zero.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(active_speaker_id="__solo__"),
        world_snapshot=WorldStateSnapshot(
            turn_id="t0_zcc",
            world_timestamp="2026-01-01T12:00",
            active_location_id=next(loc.id for loc in world.locations if loc.is_starting_location),
            met_character_ids=[bundled.id],
        ),
        character_state=None,
        recalled_items=[],
    )
    export_path, _ = build_campaign_zcc_export_to_file(repo, "camp_zcc_null", user.id)
    try:
        camp_bytes = export_path.read_bytes()
    finally:
        export_path.unlink(missing_ok=True)

    user_camp_imp = seed_user(repo, user_id="u_camp_imp", username="camp_importer")
    staged_camp = inspect_uploaded_file(repo, camp_bytes, "camp.zcc", user_camp_imp.id)
    assert "No Main Character" in staged_camp.campaigns[0].tagline
    imp_camp_res = asyncio.run(
        commit_staged_import(
            repo,
            ImportCommitRequest(staged_token=staged_camp.staged_token),
            user_camp_imp.id,
        )
    )
    assert imp_camp_res.success
    camps_u3 = repo.list_campaigns(owner_id=user_camp_imp.id)
    assert len(camps_u3) == 1
    assert camps_u3[0].character_id is None
    bundle_u3 = repo.get_campaign_state_bundle(camps_u3[0].id, owner_id=user_camp_imp.id)
    assert len(bundle_u3.current_world_snapshot.met_character_ids) == 1
    assert bundle_u3.current_world_snapshot.met_character_ids[0] != bundled.id
    assert json.loads(
        sqlite3.connect(repo.db_path)
        .execute("SELECT met_character_ids_json FROM world_state_snapshots WHERE turn_id = ?", (bundle_u3.campaign.active_leaf_turn_id,))
        .fetchone()[0]
    ) == bundle_u3.current_world_snapshot.met_character_ids

    # 3. Importing an archive containing an orphan world_bundled character (no parent world) skips it
    import zipfile

    orphan_buf = io.BytesIO()
    with zipfile.ZipFile(orphan_buf, "w") as zf:
        zf.writestr(
            "manifest.json",
            json.dumps(
                {
                    "package_version": "1.0",
                    "entity_types": ["characters"],
                    "counts": {"characters": 1},
                }
            ),
        )
        zf.writestr(
            "characters.json",
            json.dumps(
                [
                    {
                        "id": "char_orphan_bc",
                        "name": "Orphan Local",
                        "tagline": "No World",
                        "core_persona": "Floating.",
                        "character_scope": "world_bundled",
                        "world_id": "world_missing_parent",
                    }
                ]
            ),
        )
    orphan_staged = inspect_uploaded_file(repo, orphan_buf.getvalue(), "orphan.zcc", user_import.id)
    orphan_commit = asyncio.run(
        commit_staged_import(
            repo,
            ImportCommitRequest(staged_token=orphan_staged.staged_token),
            user_import.id,
        )
    )
    assert any("Orphan Local" in s and "missing parent world" in s for s in orphan_commit.skipped_entities)
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT 1 FROM characters WHERE name = 'Orphan Local'").fetchone() is None
