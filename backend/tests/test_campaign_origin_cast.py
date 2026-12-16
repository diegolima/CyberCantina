"""Phase 1 tests for migration m0013, origin_campaign_id isolation, lifecycle cleanup, and .zcc round-trip."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.config import AppSettings
from app.db.repository import CantinaRepository
from app.engine.bundled_activation import filter_eligible_mention_characters
from app.engine.workspace_gm.character_lookup import list_accessible_characters
from app.engine.workspace_gm.character_proposals import apply_character_proposal
from app.engine.workspace_gm.context_builder import _resolve_reference_block
from app.engine.workspace_gm.proposals_common import ProposalConflictError
from app.main import app
from app.schemas.character import (
    BaselinePsyche,
    CharacterUpdatePayload,
    CharacterWizardDraft,
    MemoryShard,
    WorldCastCreatePayload,
)
from app.schemas.world import WorldUpdatePayload
from app.schemas.workspace_gm import WorkspaceGmChangeItem, WorkspaceGmProposal
from app.schemas.import_export import ImportCommitRequest
from app.services.zcc.exporter import build_campaign_zcc_export_to_file, build_zcc_export_to_file
from app.services.zcc.importer import commit_staged_import
from app.services.zcc.inspector import inspect_uploaded_path
from tests.factories import seed_character, seed_linear_world, seed_user


def _make_repo(tmp_path: Path, name: str = "phase1.db") -> CantinaRepository:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / name), media_dir=str(media_dir))
    repo.init_db()
    return repo


def _sample_psyche() -> BaselinePsyche:
    return BaselinePsyche(
        mood_label="Alert",
        core_drive="Keep the dock secure",
        core_fear="Missing a smuggler",
        default_want="Watch the pier",
        default_plan="Question newcomers",
    )


def _npc_draft(name: str = "Dock Guard Mara", *, shard_title: str = "Pier Shift") -> CharacterWizardDraft:
    return CharacterWizardDraft(
        name=name,
        tagline="Harbor checkpoint sentry",
        address_aliases=["sentry", "mara"],
        core_persona="Blunt, observant, and suspicious of forged manifests.",
        baseline_psyche=_sample_psyche(),
        memory_shards=[
            MemoryShard(
                title=shard_title,
                content="Checked cargo manifests on Turn 2.",
                keywords=["cargo", "pier"],
            )
        ],
    )


def test_fresh_schema_and_m0013_migration_enforce_origin_campaign_constraints(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "fresh.db")
    user = seed_user(repo, user_id="u_m13", username="m13_user")
    world, _locs = seed_linear_world(repo, owner_id=user.id)
    lead = seed_character(repo, owner_id=user.id, world_id=world.id, name="Lead")
    camp = repo.create_campaign(name="Camp", world_id=world.id, character_id=lead.id, owner_id=user.id)

    with sqlite3.connect(repo.db_path) as conn:
        char_cols = {r[1] for r in conn.execute("PRAGMA table_info(characters)").fetchall()}
        assert "origin_campaign_id" in char_cols
        gm_cols = {r[1] for r in conn.execute("PRAGMA table_info(gm_chat_messages)").fetchall()}
        assert "character_proposals_json" in gm_cols

        # Library characters cannot carry origin_campaign_id
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO characters (
                    id, owner_id, character_scope, origin_campaign_id, world_id,
                    name, tagline, core_persona, baseline_psyche_json, created_at
                )
                VALUES ('c_bad_origin', ?, 'library', ?, ?, 'Bad', 'Tag', 'Persona', '{}', '2026-01-01T00:00:00Z')
                """,
                (user.id, camp.id, world.id),
            )

    # Verify pre-m0013 DB without origin_campaign_id / character_proposals_json upgrades cleanly via init_db
    legacy_db = tmp_path / "legacy.db"
    schema_sql = (Path(__file__).resolve().parents[1] / "app" / "db" / "schema.sql").read_text(encoding="utf-8")
    pre_m13_sql = "\n".join(
        line
        for line in schema_sql.splitlines()
        if "origin_campaign_id" not in line and "character_proposals_json" not in line
    )
    # Remove trailing comma left on characters CHECK before dropped origin_campaign_id CHECK
    pre_m13_sql = pre_m13_sql.replace(
        "CHECK (character_scope != 'world_bundled' OR world_id IS NOT NULL),\n)",
        "CHECK (character_scope != 'world_bundled' OR world_id IS NOT NULL)\n)",
    )
    with sqlite3.connect(legacy_db) as conn:
        conn.executescript(pre_m13_sql)
        conn.commit()

    legacy_repo = CantinaRepository(str(legacy_db), media_dir=str(tmp_path / "legacy_media"))
    legacy_repo.init_db()
    with sqlite3.connect(legacy_db) as conn:
        char_cols = {r[1] for r in conn.execute("PRAGMA table_info(characters)").fetchall()}
        assert "origin_campaign_id" in char_cols
        gm_cols = {r[1] for r in conn.execute("PRAGMA table_info(gm_chat_messages)").fetchall()}
        assert "character_proposals_json" in gm_cols


def test_base_world_isolation_cow_preservation_and_world_cast_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_repo(tmp_path, "iso.db")
    user = seed_user(repo, user_id="u_iso", username="iso_user")
    world, _locs = seed_linear_world(repo, owner_id=user.id)
    lead = seed_character(repo, owner_id=user.id, world_id=world.id, name="Lead")
    base_npc = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(name="Base Barkeep", tagline="Owner", core_persona="Friendly."),
        owner_id=user.id,
    )
    camp = repo.create_campaign(name="Run", world_id=world.id, character_id=lead.id, owner_id=user.id)

    origin_npc = repo.create_character_from_draft(
        _npc_draft("Campaign Sentry"),
        world_id=world.id,
        owner_id=user.id,
        character_scope="world_bundled",
        origin_campaign_id=camp.id,
    )
    repo.add_character_to_campaign(camp.id, origin_npc.id, owner_id=user.id)

    # Base world cast queries & counts exclude origin_campaign_id NPCs
    assert [c.id for c in repo.list_world_cast(world.id, owner_id=user.id)] == [base_npc.id]
    assert repo.get_world(world.id, base_only=True, owner_id=user.id).bundled_cast_count == 1
    assert [c.id for c in repo.list_characters(owner_id=user.id, character_scope="world_bundled")] == [base_npc.id]
    assert {c.id for c in repo.list_characters(owner_id=user.id, character_scope="world_bundled", include_campaign_created=True)} == {
        base_npc.id,
        origin_npc.id,
    }
    accessible, _ = list_accessible_characters(repo, user.id, include_bundled=True, world_id=world.id)
    assert [c.id for c in accessible if c.character_scope == "world_bundled"] == [base_npc.id]

    # Workspace Neuromancer pinned ref & character_proposals reject campaign-origin NPCs
    pin_block, pin_src = _resolve_reference_block(
        "character",
        origin_npc.id,
        repo=repo,
        user=user,
        eff=None,
        app_settings=AppSettings(),
        effective_dispatch_mode="sequential",
        effective_disclosure_mode="llm_intent",
    )
    assert pin_block is None
    assert pin_src is None

    bad_prop = WorkspaceGmProposal(
        proposal_id="wprop_bad_origin",
        domain="asset",
        target_kind="character",
        operation="update",
        target_id=origin_npc.id,
        target_label=origin_npc.name,
        target_scope="world_bundled",
        target_world_id=world.id,
        summary="Illegal edit",
        changes=[
            WorkspaceGmChangeItem(
                change_id="c1",
                field_path="tagline",
                op="set",
                label="Tagline",
                value_kind="string",
                before=origin_npc.tagline,
                after="Tampered",
            )
        ],
    )
    import asyncio
    with pytest.raises(ProposalConflictError):
        asyncio.run(
            apply_character_proposal(
                repo,
                user,
                bad_prop,
                selected_items=bad_prop.changes,
                edited_values={},
            )
        )

    # Runtime parity: unmet off-site origin_npc is excluded in Player Mode, visible in-room or once met
    assert (
        filter_eligible_mention_characters(
            [lead, origin_npc],
            present_character_ids={lead.id},
            met_character_ids=[],
            parties=[],
            character_states=None,
            unlock_lore=False,
        )
        == [lead]
    )
    assert (
        filter_eligible_mention_characters(
            [lead, origin_npc],
            present_character_ids={lead.id, origin_npc.id},
            met_character_ids=[],
            parties=[],
            character_states=None,
            unlock_lore=False,
        )
        == [lead, origin_npc]
    )

    # Router & repo reject base world_cast mutations on campaign-origin NPCs
    monkeypatch.setattr("app.dependencies.get_repo", lambda: repo)
    monkeypatch.setattr("app.routers.world_cast.get_repo", lambda: repo)
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        client = TestClient(app)
        del_resp = client.delete(f"/api/worlds/{world.id}/cast/{origin_npc.id}")
        assert del_resp.status_code == 400
        upd_resp = client.put(
            f"/api/worlds/{world.id}/cast/{origin_npc.id}",
            json={"name": "Hijacked", "tagline": "Nope", "core_persona": "Nope"},
        )
        assert upd_resp.status_code == 400
    finally:
        app.dependency_overrides.clear()

    # CoW fork of character preserves origin_campaign_id
    forked_npc = repo.update_character(
        origin_npc.id,
        CharacterUpdatePayload(
            world_id=world.id,
            name="Campaign Sentry Updated",
            tagline="Harbor checkpoint sentry",
            core_persona="Even sharper.",
            baseline_psyche=origin_npc.baseline_psyche,
        ),
        owner_id=user.id,
    )
    assert forked_npc.id != origin_npc.id
    assert forked_npc.origin_campaign_id == camp.id

    # World CoW update does not clone origin_campaign_id NPCs onto the new base world
    updated_world = repo.update_world(
        world.id,
        WorldUpdatePayload(name="Port v2", global_rules=world.global_rules, locations=world.locations, edges=world.edges),
        owner_id=user.id,
    )
    assert updated_world.id != world.id
    assert updated_world.bundled_cast_count == 1
    assert [c.name for c in repo.list_world_cast(updated_world.id, owner_id=user.id)] == ["Base Barkeep"]


def test_arrival_cue_suppression_same_turn_undo_and_delete_campaign_cleanup(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "cleanup.db")
    user = seed_user(repo, user_id="u_cl", username="cleanup_user")
    world, locs = seed_linear_world(repo, owner_id=user.id)
    lead = seed_character(repo, owner_id=user.id, world_id=world.id, name="Lead")
    camp = repo.create_campaign(name="Cleanup", world_id=world.id, character_id=lead.id, owner_id=user.id)

    npc1 = repo.create_character_from_draft(
        _npc_draft("Barkeep Sal"),
        world_id=world.id,
        owner_id=user.id,
        character_scope="world_bundled",
        origin_campaign_id=camp.id,
    )
    media_dir1 = Path(repo.media_dir) / "characters" / npc1.id
    media_dir1.mkdir(parents=True, exist_ok=True)
    (media_dir1 / "test.png").write_bytes(b"png")

    bundle = repo.add_character_to_campaign(
        camp.id,
        npc1.id,
        location_id=locs[0].id,
        entry_mode="arrived",
        suppress_arrival_cue=True,
        owner_id=user.id,
    )
    assert bundle.current_world_snapshot is not None
    assert npc1.id in bundle.current_world_snapshot.met_character_ids
    leaf = bundle.active_branch_turns[-1]
    assert leaf.character_states[npc1.id].join_meta is not None
    assert leaf.character_states[npc1.id].join_meta.arrival_cue_pending is False

    # Same-turn undo removes character row, shard vectors, media dir, and reconciles met_character_ids
    undone = repo.remove_leaf_added_character(camp.id, npc1.id, owner_id=user.id)
    assert undone.current_world_snapshot is not None
    assert npc1.id not in undone.current_world_snapshot.met_character_ids
    assert not media_dir1.exists()
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT 1 FROM characters WHERE id = ?", (npc1.id,)).fetchone() is None
        assert conn.execute("SELECT 1 FROM vector_entries WHERE character_id = ?", (npc1.id,)).fetchone() is None

    # Now add a second origin NPC and delete the entire campaign -> full cleanup
    npc2 = repo.create_character_from_draft(
        _npc_draft("Dockhand Rix"),
        world_id=world.id,
        owner_id=user.id,
        character_scope="world_bundled",
        origin_campaign_id=camp.id,
    )
    media_dir2 = Path(repo.media_dir) / "characters" / npc2.id
    media_dir2.mkdir(parents=True, exist_ok=True)
    (media_dir2 / "test2.png").write_bytes(b"png")
    repo.add_character_to_campaign(camp.id, npc2.id, location_id=locs[0].id, owner_id=user.id)

    repo.delete_campaign(camp.id, owner_id=user.id)
    assert not media_dir2.exists()
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT 1 FROM characters WHERE id = ?", (npc2.id,)).fetchone() is None
        assert conn.execute("SELECT 1 FROM vector_entries WHERE character_id = ?", (npc2.id,)).fetchone() is None


@pytest.mark.asyncio
async def test_zcc_single_world_excludes_and_campaign_roundtrip_remaps_origin_npc(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "zcc_src.db")
    user = seed_user(repo, user_id="u_zcc", username="zcc_user")
    world, locs = seed_linear_world(repo, owner_id=user.id)
    lead = seed_character(repo, owner_id=user.id, world_id=world.id, name="Lead")
    base_npc = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(name="Base Local", tagline="Local", core_persona="Lives here."),
        owner_id=user.id,
    )
    camp = repo.create_campaign(
        name="Voyage",
        world_id=world.id,
        character_id=lead.id,
        owner_id=user.id,
        include_world_cast=True,
    )
    origin_npc = repo.create_character_from_draft(
        _npc_draft("Improvised Fixer"),
        world_id=world.id,
        owner_id=user.id,
        character_scope="world_bundled",
        origin_campaign_id=camp.id,
    )
    repo.add_character_to_campaign(camp.id, origin_npc.id, location_id=locs[0].id, owner_id=user.id)

    # 1. Single-world .zcc export excludes campaign-created origin NPCs
    world_zip = build_zcc_export_to_file(
        repo,
        character_ids=[],
        world_ids=[world.id],
        persona_ids=[],
        owner_id=user.id,
    )
    with zipfile.ZipFile(world_zip, "r") as zf:
        chars_payload = json.loads(zf.read("characters.json"))
        assert {c["id"] for c in chars_payload} == {base_npc.id}

    # 2. Campaign .zcc export & import preserves and remaps origin_campaign_id
    camp_zip, _ = build_campaign_zcc_export_to_file(repo, camp.id, owner_id=user.id)

    dst_repo = _make_repo(tmp_path, "zcc_dst.db")
    dst_user = seed_user(dst_repo, user_id="u_dst", username="dst_user")
    staged_copy = tmp_path / "staged_camp.zcc"
    staged_copy.write_bytes(camp_zip.read_bytes())
    staged = inspect_uploaded_path(dst_repo, staged_copy, "camp.zcc", user_id=dst_user.id)
    res = await commit_staged_import(
        dst_repo,
        ImportCommitRequest(
            staged_token=staged.staged_token,
            conflict_strategy="copy",
            import_campaign_assets_as_standalone=True,
        ),
        user_id=dst_user.id,
    )
    assert res.imported_campaigns
    dst_camps = dst_repo.list_campaigns(owner_id=dst_user.id)
    assert len(dst_camps) == 1
    dst_camp = dst_camps[0]
    dst_bundle = dst_repo.get_campaign_state_bundle(dst_camp.id, owner_id=dst_user.id)
    imported_fixers = [
        c for c in dst_bundle.character_records.values() if c.name == "Improvised Fixer"
    ]
    assert len(imported_fixers) == 1
    assert imported_fixers[0].character_scope == "world_bundled"
    assert imported_fixers[0].origin_campaign_id == dst_camp.id
    # Base world cast on imported world remains clean (Base Local only)
    assert [c.name for c in dst_repo.list_world_cast(dst_camp.world_id, owner_id=dst_user.id)] == ["Base Local"]

    # 3. Standalone import (no campaigns) skips characters with origin_campaign_id
    standalone_zip = tmp_path / "standalone_with_origin.zcc"
    with zipfile.ZipFile(camp_zip, "r") as src_zf, zipfile.ZipFile(standalone_zip, "w") as dst_zf:
        for item in src_zf.infolist():
            if item.filename == "campaigns.json":
                continue
            dst_zf.writestr(item, src_zf.read(item.filename))
    standalone_repo = _make_repo(tmp_path, "zcc_standalone.db")
    standalone_user = seed_user(standalone_repo, user_id="u_std", username="std_user")
    staged_std = inspect_uploaded_path(
        standalone_repo, standalone_zip, "standalone.zcc", user_id=standalone_user.id
    )
    std_res = await commit_staged_import(
        standalone_repo,
        ImportCommitRequest(staged_token=staged_std.staged_token, conflict_strategy="copy"),
        user_id=standalone_user.id,
    )
    assert any("Improvised Fixer" in sk for sk in std_res.skipped_entities)
    all_std_chars = standalone_repo.list_characters(
        owner_id=standalone_user.id, character_scope=None, include_campaign_created=True
    )
    assert {c.name for c in all_std_chars} == {"Base Local", "Lead"}

    # 4. Dangling origin_campaign_id not matching any incoming campaign skips cleanly
    dangling_zip = tmp_path / "dangling_origin.zcc"
    with zipfile.ZipFile(camp_zip, "r") as src_zf, zipfile.ZipFile(dangling_zip, "w") as dst_zf:
        for item in src_zf.infolist():
            if item.filename == "characters.json":
                chars_data = json.loads(src_zf.read("characters.json"))
                chars_data.append(
                    {
                        **next(c for c in chars_data if c.get("origin_campaign_id")),
                        "id": "c_dangling_orphan",
                        "name": "Orphan Phantom",
                        "origin_campaign_id": "camp_nonexistent_999",
                    }
                )
                dst_zf.writestr(item, json.dumps(chars_data))
            else:
                dst_zf.writestr(item, src_zf.read(item.filename))
    dang_repo = _make_repo(tmp_path, "zcc_dangling.db")
    dang_user = seed_user(dang_repo, user_id="u_dang", username="dang_user")
    staged_dang = inspect_uploaded_path(dang_repo, dangling_zip, "dangling.zcc", user_id=dang_user.id)
    dang_res = await commit_staged_import(
        dang_repo,
        ImportCommitRequest(
            staged_token=staged_dang.staged_token,
            conflict_strategy="copy",
            import_campaign_assets_as_standalone=True,
        ),
        user_id=dang_user.id,
    )
    assert any("Orphan Phantom" in sk for sk in dang_res.skipped_entities)
    assert all(
        c.name != "Orphan Phantom"
        for c in dang_repo.list_characters(
            owner_id=dang_user.id, character_scope=None, include_campaign_created=True
        )
    )

    # 5. Rolled-back campaign import cleans up pending origin_campaign_id NPCs even when standalone=True
    rb_repo = _make_repo(tmp_path, "zcc_rollback.db")
    rb_user = seed_user(rb_repo, user_id="u_rb", username="rb_user")
    staged_rb_copy = tmp_path / "staged_rb.zcc"
    staged_rb_copy.write_bytes(camp_zip.read_bytes())
    staged_rb = inspect_uploaded_path(rb_repo, staged_rb_copy, "camp_rb.zcc", user_id=rb_user.id)

    def _boom_turns(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("Injected campaign turn failure")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("app.services.zcc.campaign_ingest_state._insert_turn_nodes", _boom_turns)
        rb_res = await commit_staged_import(
            rb_repo,
            ImportCommitRequest(
                staged_token=staged_rb.staged_token,
                conflict_strategy="copy",
                import_campaign_assets_as_standalone=True,
            ),
            user_id=rb_user.id,
        )
    assert rb_res.errors
    assert all(
        c.name != "Improvised Fixer"
        for c in rb_repo.list_characters(
            owner_id=rb_user.id, character_scope=None, include_campaign_created=True
        )
    )
