"""Tests for Workspace Neuromancer discovery, mentions, disambiguation, and editing of world-bundled cast."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app import main as main_module
from app.config import AppSettings
from app.db.repository import CantinaRepository
from app.engine.workspace_gm import (
    ProposalConflictError,
    ProposalValidationError,
    apply_asset_proposal,
    build_asset_proposal,
    build_workspace_gm_context,
    execute_workspace_gm_tool,
    search_workspace_gm_mentions,
)
from app.engine.workspace_gm.context_builder import _build_catalog_summary
from app.routers import characters as characters_router
from app.routers import workspace_gm as workspace_gm_router
from app.schemas.character import WorldCastCreatePayload
from app.schemas.llm_tools import LlmToolCall
from app.schemas.party import CharacterDefaultRoutineSpec, RoutineEntry
from app.schemas.world import (
    LocationEdgeDraft,
    LocationNodeDraft,
    WorldGlobalRules,
    WorldUpdatePayload,
    WorldWizardDraft,
)
from app.schemas.workspace_gm import (
    WorkspaceGmActiveContext,
    WorkspaceGmMentionRef,
    WorkspaceGmMessage,
    WorkspaceGmProposal,
)
from tests.factories import seed_character, seed_user, seed_world


def _make_repo(tmp_path: Path, name: str = "wgm_cast.db") -> CantinaRepository:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / name), media_dir=str(media_dir))
    repo.init_db()
    return repo


def _create_two_room_world(repo: CantinaRepository, owner_id: str, name: str) -> Any:
    return repo.create_world_from_draft(
        WorldWizardDraft(
            name=name,
            global_rules=WorldGlobalRules(
                genre="Cyberpunk",
                tone="Noir",
                setting_overview="Rain-soaked sprawl.",
                tech_or_magic_rules="Chrome and street rumors.",
            ),
            locations=[
                LocationNodeDraft(
                    key="loc_gate",
                    name=f"{name} Gate",
                    summary="Player start.",
                    description="Neon archways.",
                    is_starting_location=True,
                ),
                LocationNodeDraft(
                    key="loc_bar",
                    name=f"{name} Cantina",
                    summary="Regular room.",
                    description="Smoky bar.",
                    is_starting_location=False,
                    is_character_starting_location=False,
                ),
                LocationNodeDraft(
                    key="loc_loft",
                    name=f"{name} Loft",
                    summary="Char start.",
                    description="Upper balcony.",
                    is_starting_location=False,
                    is_character_starting_location=True,
                ),
            ],
            edges=[
                LocationEdgeDraft(from_key="loc_gate", to_key="loc_bar", direction_label="in"),
                LocationEdgeDraft(from_key="loc_bar", to_key="loc_gate", direction_label="out"),
                LocationEdgeDraft(from_key="loc_bar", to_key="loc_loft", direction_label="up"),
                LocationEdgeDraft(from_key="loc_loft", to_key="loc_bar", direction_label="down"),
            ],
            lore_nodes=[],
        ),
        owner_id=owner_id,
    )


def test_discovery_catalog_mentions_and_archived_world_exclusion(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "discovery.db")
    user = seed_user(repo, username="cast_owner", role="user")
    other = seed_user(repo, username="stranger", role="user")

    world_a = _create_two_room_world(repo, user.id, "Neon Harbor")
    world_b = _create_two_room_world(repo, user.id, "Rust Spire")
    archived_world = seed_world(repo, owner_id=user.id, name="Ghost Town")

    lib_char = seed_character(
        repo,
        owner_id=user.id,
        name="Solo Kira",
    )
    local_a = repo.create_world_bundled_character(
        world_a.id,
        WorldCastCreatePayload(
            name="Jin",
            tagline="Noodle vendor",
            address_aliases=["noodle guy", "chef"],
            core_persona="Warm but observant.",
            default_starting_location_id=world_a.locations[1].id,
        ),
        owner_id=user.id,
    )
    local_b = repo.create_world_bundled_character(
        world_b.id,
        WorldCastCreatePayload(
            name="Maren",
            tagline="Spire lookout",
            address_aliases=["lookout"],
            core_persona="Terse.",
        ),
        owner_id=user.id,
    )
    orphan_local = repo.create_world_bundled_character(
        archived_world.id,
        WorldCastCreatePayload(name="OrphanGhost", tagline="Archived local", core_persona="Archived."),
        owner_id=user.id,
    )
    # Soft-delete archived_world directly while leaving orphan row marked/unpruned
    conn = repo._connect()
    try:
        conn.execute("UPDATE worlds SET pending_deletion = 1 WHERE id = ?", (archived_world.id,))
        conn.commit()
    finally:
        conn.close()

    # Other user's bundled character should never leak
    other_world = seed_world(repo, owner_id=other.id, name="Other World")
    repo.create_world_bundled_character(
        other_world.id,
        WorldCastCreatePayload(name="OtherLocal", tagline="Other local", core_persona="Hidden."),
        owner_id=other.id,
    )

    # Catalog summary keeps Characters library-only, appends cast count to Worlds
    catalog_txt = _build_catalog_summary(repo, user)
    assert f"Solo Kira [{lib_char.id}]" in catalog_txt
    assert f"Neon Harbor [{world_a.id}] (1 cast)" in catalog_txt
    assert local_a.name not in catalog_txt
    assert orphan_local.name not in catalog_txt

    # get_asset(kind="world", section="overview" / "cast") includes bundled cast summaries
    out_ov, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=None,
        app_settings=AppSettings(),
        call=LlmToolCall(id="1", name="get_asset", arguments={"kind": "world", "id_or_name": world_a.id, "section": "overview"}),
    )
    assert "Jin" in out_ov["fenced_asset"]
    assert "noodle guy" in out_ov["fenced_asset"]

    out_cast, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=None,
        app_settings=AppSettings(),
        call=LlmToolCall(id="2", name="get_asset", arguments={"kind": "world", "id_or_name": "Neon Harbor", "section": "cast"}),
    )
    assert local_a.id in out_cast["fenced_asset"]
    assert "Neon Harbor Cantina" in out_cast["fenced_asset"]

    # list_workspace_assets(kind="character") defaults to library-only; filters work
    default_list, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=None,
        app_settings=AppSettings(),
        call=LlmToolCall(id="3", name="list_workspace_assets", arguments={"kind": "character"}),
    )
    assert [it["id"] for it in default_list["items"]] == [lib_char.id]

    filtered_list, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=None,
        app_settings=AppSettings(),
        call=LlmToolCall(
            id="4",
            name="list_workspace_assets",
            arguments={"kind": "character", "world_id": "Neon Harbor", "query": "noodle"},
        ),
    )
    assert len(filtered_list["items"]) == 1
    assert filtered_list["items"][0]["id"] == local_a.id
    assert filtered_list["items"][0]["scope"] == "world_bundled"
    assert filtered_list["items"][0]["world_name"] == "Neon Harbor"

    all_list, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=None,
        app_settings=AppSettings(),
        call=LlmToolCall(id="5", name="list_workspace_assets", arguments={"kind": "character", "include_bundled": True}),
    )
    all_ids = {it["id"] for it in all_list["items"]}
    assert all_ids == {lib_char.id, local_a.id, local_b.id}

    # Mentions rank library first by default, boost active_world_id, match address_aliases, and badge World Cast
    default_mentions = search_workspace_gm_mentions(repo, user=user, category="characters")
    assert default_mentions[0].id == lib_char.id
    jin_m = next(m for m in default_mentions if m.id == local_a.id)
    assert jin_m.badge == "World Cast · Neon Harbor"
    assert all(m.id != orphan_local.id for m in default_mentions)

    boosted_mentions = search_workspace_gm_mentions(
        repo, user=user, category="characters", active_world_id=world_b.id
    )
    assert [m.id for m in boosted_mentions] == [local_b.id, lib_char.id, local_a.id]

    alias_mentions = search_workspace_gm_mentions(repo, user=user, category="characters", q="noodle guy")
    assert [m.id for m in alias_mentions] == [local_a.id]

    # Pinned context / mention on archived-world orphan excludes orphan_local (Defect #1 fix)
    orphan_ctx_prep = build_workspace_gm_context(
        repo,
        user=user,
        eff=None,
        app_settings=AppSettings(),
        user_message="Check this orphaned local",
        active_context=WorkspaceGmActiveContext(kind="world", id=archived_world.id, label=archived_world.name),
        mentions=[WorkspaceGmMentionRef(kind="character", id=orphan_local.id, label=orphan_local.name)],
        context_size=8192,
        gm_max_tokens=1024,
        gm_tools_enabled=True,
    )
    assert orphan_local.name not in orphan_ctx_prep.messages[0]["content"]
    assert archived_world.name not in orphan_ctx_prep.messages[0]["content"]
    assert all(src.id not in (orphan_local.id, archived_world.id) for src in orphan_ctx_prep.all_sources)

    # Context builder with pinned world includes bundled cast summary
    prep = build_workspace_gm_context(
        repo,
        user=user,
        eff=None,
        app_settings=AppSettings(),
        user_message="Who is in this world's cast?",
        active_context=WorkspaceGmActiveContext(kind="world", id=world_a.id, label=world_a.name),
        mentions=[],
        context_size=8192,
        gm_max_tokens=1024,
        gm_tools_enabled=True,
    )
    assert "Jin" in prep.messages[0]["content"]


def test_ambiguous_name_disambiguation_and_router_mentions_active_world_id(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "disambig.db")
    user = seed_user(repo, username="disambig_u", role="user")
    w1 = _create_two_room_world(repo, user.id, "Alpha Dock")
    w2 = _create_two_room_world(repo, user.id, "Beta Spire")

    b1 = repo.create_world_bundled_character(
        w1.id, WorldCastCreatePayload(name="Bartender", tagline="Dock barman", core_persona="Grumpy."), owner_id=user.id
    )
    b2 = repo.create_world_bundled_character(
        w2.id, WorldCastCreatePayload(name="Bartender", tagline="Spire barman", core_persona="Cheerful."), owner_id=user.id
    )

    # Ambiguous get_asset returns structured candidates
    err_out, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=None,
        app_settings=AppSettings(),
        call=LlmToolCall(id="1", name="get_asset", arguments={"kind": "character", "id_or_name": "Bartender"}),
    )
    assert "Multiple characters matched" in err_out["error"]
    assert {c["id"] for c in err_out["candidates"]} == {b1.id, b2.id}

    # Exact ID or world_id disambiguates cleanly
    ok_id, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=None,
        app_settings=AppSettings(),
        call=LlmToolCall(id="2", name="get_asset", arguments={"kind": "character", "id_or_name": b2.id}),
    )
    assert "Cheerful." in ok_id["fenced_asset"]

    ok_w, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=None,
        app_settings=AppSettings(),
        call=LlmToolCall(
            id="3",
            name="get_asset",
            arguments={"kind": "character", "id_or_name": "Bartender", "world_id": "Alpha Dock"},
        ),
    )
    assert "Grumpy." in ok_w["fenced_asset"]

    # Library + world_bundled same-name collision also disambiguates cleanly with both scopes
    lib_bartender = seed_character(repo, owner_id=user.id, name="Bartender")
    mixed_err, _ = execute_workspace_gm_tool(
        repo,
        user=user,
        eff=None,
        app_settings=AppSettings(),
        call=LlmToolCall(id="4", name="get_asset", arguments={"kind": "character", "id_or_name": "Bartender"}),
    )
    assert "Multiple characters matched" in mixed_err["error"]
    assert {c["scope"] for c in mixed_err["candidates"]} == {"library", "world_bundled"}
    assert any(c["id"] == lib_bartender.id and c["world_name"] is None for c in mixed_err["candidates"])

    # Ambiguous proposal rejects cleanly
    with pytest.raises(ProposalValidationError, match="Multiple characters matched"):
        build_asset_proposal(
            repo,
            user,
            kind="character",
            id_or_name="Bartender",
            summary="Rename",
            patches=[{"field": "tagline", "op": "set", "value": "Updated", "rationale": "clarity"}],
        )

    # Router /mentions honors active_world_id
    old_override = main_module.app.dependency_overrides.get(main_module.get_current_user)
    old_get_repo = workspace_gm_router.get_repo
    workspace_gm_router.get_repo = lambda: repo  # type: ignore[assignment]
    main_module.app.dependency_overrides[main_module.get_current_user] = lambda: user
    try:
        res = TestClient(main_module.app).get(
            f"/api/workspace/gm/mentions?category=characters&active_world_id={w2.id}"
        )
        assert res.status_code == 200
        items = res.json()["items"]
        assert items[0]["id"] == b2.id
        assert items[0]["badge"] == "World Cast · Beta Spire"
    finally:
        workspace_gm_router.get_repo = old_get_repo
        if old_override is not None:
            main_module.app.dependency_overrides[main_module.get_current_user] = old_override
        else:
            main_module.app.dependency_overrides.pop(main_module.get_current_user, None)


@pytest.mark.asyncio
async def test_bundled_character_proposal_aliases_start_location_cow_and_world_fork_conflict(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "apply_cast.db")
    user = seed_user(repo, username="editor_u", role="user")
    world = _create_two_room_world(repo, user.id, "Dockside")
    gate_id = world.locations[0].id
    cantina_id = world.locations[1].id

    # Create bundled local with aliases, portrait, and default_routine
    local = repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Old Jin",
            tagline="Noodle vendor",
            address_aliases=["jin", "noodle vendor"],
            core_persona="Patient and sly.",
            default_starting_location_id=cantina_id,
            default_routine=CharacterDefaultRoutineSpec(
                routine_entries=[RoutineEntry(target_time="08:00", location_id=cantina_id, label="Open stall")]
            ),
        ),
        owner_id=user.id,
    )
    lib_char = seed_character(
        repo,
        owner_id=user.id,
        world_id=world.id,
        name="Lib Hero",
    )

    # 1. Editing non-alias fields preserves address_aliases & default_routine; starting_location allows is_starting_location for bundled
    prop_preserve, _ = build_asset_proposal(
        repo,
        user,
        kind="character",
        id_or_name=local.id,
        summary="Update tagline and move start to gate",
        patches=[
            {"field": "tagline", "op": "set", "value": "Midnight noodle vendor", "rationale": "mood"},
            {"field": "default_starting_location_id", "op": "set", "value": gate_id, "rationale": "greet at gate"},
        ],
    )
    assert prop_preserve.target_scope == "world_bundled"
    assert prop_preserve.target_world_id == world.id
    assert prop_preserve.target_world_name == "Dockside"

    forked, new_id, _ = await apply_asset_proposal(
        repo,
        user,
        prop_preserve,
        selected_items=prop_preserve.changes,
        edited_values={},
    )
    assert not forked
    assert new_id == local.id
    updated = repo.get_character(local.id, owner_id=user.id)
    assert updated.tagline == "Midnight noodle vendor"
    assert updated.address_aliases == ["jin", "noodle vendor"]
    assert updated.default_starting_location_id == gate_id
    assert updated.default_routine is not None and updated.default_routine.routine_entries[0].location_id == cantina_id
    assert updated.character_scope == "world_bundled"

    # Library character rejects both is_starting_location=True and ordinary unflagged room (cantina_id)
    for bad_lib_loc in (gate_id, cantina_id):
        with pytest.raises(ProposalValidationError, match="Starting Location"):
            build_asset_proposal(
                repo,
                user,
                kind="character",
                id_or_name=lib_char.id,
                summary="Bad start",
                patches=[{"field": "default_starting_location_id", "op": "set", "value": bad_lib_loc, "rationale": "bad"}],
            )

    # Bundled character allows setting ordinary unflagged room (cantina_id) and rejects immutable fields
    prop_ordinary_loc, _ = build_asset_proposal(
        repo,
        user,
        kind="character",
        id_or_name=local.id,
        summary="Move back to cantina",
        patches=[{"field": "default_starting_location_id", "op": "set", "value": cantina_id, "rationale": "post"}],
    )
    assert prop_ordinary_loc.changes[0].after == {"id": cantina_id, "name": "Dockside Cantina"}

    for immutable_field in ("world_id", "character_scope", "default_routine"):
        with pytest.raises(ProposalValidationError):
            build_asset_proposal(
                repo,
                user,
                kind="character",
                id_or_name=local.id,
                summary="Try immutable",
                patches=[{"field": immutable_field, "op": "set", "value": "x", "rationale": "invalid"}],
            )

    # 2. Editing address_aliases + CoW fork + portrait reconciliation when campaign uses the world
    buf = BytesIO()
    Image.new("RGB", (64, 64), color="amber" if False else "orange").save(buf, format="PNG")
    old_override = main_module.app.dependency_overrides.get(main_module.get_current_user)
    old_get_repo = characters_router.get_repo
    characters_router.get_repo = lambda: repo  # type: ignore[assignment]
    main_module.app.dependency_overrides[main_module.get_current_user] = lambda: user
    try:
        res_p = TestClient(main_module.app).post(
            f"/api/characters/{local.id}/portraits/default",
            files={"file": ("default.png", buf.getvalue(), "image/png")},
        )
        assert res_p.status_code == 200
        portrait_url = res_p.json()["portraits"]["default"]
    finally:
        characters_router.get_repo = old_get_repo
        if old_override is not None:
            main_module.app.dependency_overrides[main_module.get_current_user] = old_override
        else:
            main_module.app.dependency_overrides.pop(main_module.get_current_user, None)

    camp = repo.create_campaign(
        name="Dockside Run",
        world_id=world.id,
        character_id=None,
        owner_id=user.id,
    )
    assert camp.id

    prop_alias, _ = build_asset_proposal(
        repo,
        user,
        kind="character",
        id_or_name="Old Jin",
        world_id=world.id,
        summary="Refine aliases",
        patches=[
            {"field": "address_aliases", "op": "set", "value": ["Old Jin", "broth master", "jin"], "rationale": "aliases"},
            {"field": "equipped", "op": "add_item", "value": {"name": "Ladle", "note": "Steel"}, "rationale": "prop"},
        ],
    )
    assert prop_alias.will_fork_cow is True
    assert prop_alias.campaigns_using >= 1

    forked2, forked_id, _ = await apply_asset_proposal(
        repo,
        user,
        prop_alias,
        selected_items=prop_alias.changes,
        edited_values={"chg_01": ["Old Jin", "broth master", "Noodle Chef"]},
    )
    assert forked2 is True
    assert forked_id != local.id
    forked_rec = repo.get_character(forked_id, owner_id=user.id)
    assert forked_rec.character_scope == "world_bundled"
    assert forked_rec.address_aliases == ["Old Jin", "broth master", "Noodle Chef"]
    assert forked_rec.portraits.get("default") == portrait_url
    assert any(it.name == "Ladle" for it in forked_rec.equipped)

    # 3. Parent-World CoW fork between proposal generation and apply triggers ProposalConflictError
    stale_prop, _ = build_asset_proposal(
        repo,
        user,
        kind="character",
        id_or_name=forked_id,
        summary="Stale edit",
        patches=[{"field": "tagline", "op": "set", "value": "Stale", "rationale": "test"}],
    )
    await repo.aupdate_world(
        world.id,
        WorldUpdatePayload(
            name="Dockside v2",
            global_rules=world.global_rules,
            locations=world.locations,
            containers=world.containers,
            edges=world.edges,
            lore_nodes=world.lore_nodes,
        ),
        owner_id=user.id,
    )
    with pytest.raises(ProposalConflictError, match="archived"):
        await apply_asset_proposal(
            repo,
            user,
            stale_prop,
            selected_items=stale_prop.changes,
            edited_values={},
        )

    # 4. Backwards compatibility: legacy WorkspaceGmProposal & WorkspaceGmActiveContext JSON deserialize cleanly
    legacy_msg = WorkspaceGmMessage.model_validate(
        {
            "id": "wgm_legacy",
            "user_id": user.id,
            "role": "assistant",
            "content": "Legacy",
            "active_context": {"kind": "world", "id": world.id, "label": "Dockside"},
            "proposals": [
                WorkspaceGmProposal(
                    proposal_id="p_old",
                    domain="asset",
                    target_kind="character",
                    target_id=lib_char.id,
                    target_label="Lib Hero",
                    summary="Old",
                    changes=[],
                ).model_dump(exclude={"target_scope", "target_world_id", "target_world_name"})
            ],
            "created_at": "2026-01-01T00:00:00Z",
        }
    )
    assert legacy_msg.active_context is not None and legacy_msg.active_context.world_id is None
    assert legacy_msg.proposals[0].target_scope is None

    # 5. Router HTTP POST /apply after parent-World CoW fork returns curated 409 Conflict with zero traceback leak
    _, asst_msg = repo.append_workspace_gm_message_pair(
        user.id,
        "Apply stale bundled proposal",
        WorkspaceGmActiveContext(kind="character", id=forked_id, label="Old Jin", world_id=world.id, world_name="Dockside"),
        [],
        "Staged.",
        [],
        assistant_proposals=[stale_prop],
    )
    old_override2 = main_module.app.dependency_overrides.get(main_module.get_current_user)
    old_get_repo2 = workspace_gm_router.get_repo
    workspace_gm_router.get_repo = lambda: repo  # type: ignore[assignment]
    main_module.app.dependency_overrides[main_module.get_current_user] = lambda: user
    try:
        res_apply_409 = TestClient(main_module.app).post(
            f"/api/workspace/gm/proposals/{asst_msg.id}/{stale_prop.proposal_id}/apply",
            json={"selected_change_ids": [stale_prop.changes[0].change_id], "edited_values": {}},
        )
        assert res_apply_409.status_code == 409
        detail = res_apply_409.json()["detail"]
        assert "archived" in detail.lower()
        assert "traceback" not in detail.lower()
    finally:
        workspace_gm_router.get_repo = old_get_repo2
        if old_override2 is not None:
            main_module.app.dependency_overrides[main_module.get_current_user] = old_override2
        else:
            main_module.app.dependency_overrides.pop(main_module.get_current_user, None)
