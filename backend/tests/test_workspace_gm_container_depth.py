"""Tests for Workspace GM `container.depth` proposals, combined validation, and CoW persistence."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app import main as main_module
from app.db.repository import CantinaRepository
from app.engine.workspace_gm.asset_proposals import apply_asset_proposal, build_asset_proposal
from app.engine.workspace_gm.proposals_common import (
    ProposalConflictError,
    ProposalValidationError,
    compute_world_snapshot_hash,
)
from app.routers import worlds as worlds_router
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn.records_and_requests import CampaignMapUpdatePayload
from app.schemas.world import (
    LocationContainerDraft,
    LocationEdgeDraft,
    LocationNodeCommitDraft,
    WorldGlobalRules,
    WorldUpdatePayload,
    WorldWizardCommitPayload,
)
from tests.factories import seed_character, seed_user


def _make_repo(tmp_path: Path, name: str = "wgm_depth.db") -> CantinaRepository:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / name), media_dir=str(media_dir))
    repo.init_db()
    return repo


def _create_hierarchy_world(repo: CantinaRepository, owner_id: str) -> tuple[str, dict[str, str]]:
    world = repo.create_world_from_draft(
        WorldWizardCommitPayload(
            name="Archipelago",
            containers=[
                LocationContainerDraft(
                    id="cont_l3",
                    depth=3,
                    name="Outer Reach",
                    description="Macro city/region.",
                    icon="globe-2",
                ),
                LocationContainerDraft(
                    id="cont_l2",
                    parent_container_id="cont_l3",
                    depth=2,
                    name="Dock Ward",
                    description="Harbor district.",
                    icon="map",
                ),
                LocationContainerDraft(
                    id="cont_l1",
                    parent_container_id="cont_l2",
                    depth=1,
                    name="Salt Tavern",
                    description="Briny tavern.",
                    icon="building-2",
                    lore_nodes=[
                        {
                            "id": "clore_1",
                            "title": "Smuggler Hatch",
                            "category": "secret",
                            "content": "Under the kegs.",
                            "entity_tags": ["smugglers"],
                        },
                        {
                            "id": "clore_2",
                            "title": "Old Bell",
                            "category": "rumor",
                            "content": "Rings at low tide.",
                            "entity_tags": ["bell"],
                        },
                    ],
                ),
                LocationContainerDraft(
                    id="cont_leaf",
                    depth=1,
                    name="Signal Tower",
                    description="Lonely beacon.",
                    icon="castle",
                ),
            ],
            locations=[
                LocationNodeCommitDraft(
                    key="pier",
                    name="Harbor Pier",
                    summary="Stone quay.",
                    description="Waves slap against timber.",
                    is_starting_location=True,
                ),
                LocationNodeCommitDraft(
                    key="taproom",
                    container_id="cont_l1",
                    is_entry_exit=True,
                    name="Taproom",
                    summary="Smoky hall.",
                    description="Lanterns swing.",
                ),
                LocationNodeCommitDraft(
                    key="beacon",
                    container_id="cont_leaf",
                    is_entry_exit=True,
                    name="Beacon Deck",
                    summary="Windy deck.",
                    description="Iron brazier.",
                ),
            ],
            edges=[
                LocationEdgeDraft(
                    from_key="pier",
                    to_key="taproom",
                    direction_label="Into Salt Tavern",
                    reverse_direction_label="Out to Pier",
                    compass_direction="N",
                    distance_meters=30,
                ),
                LocationEdgeDraft(
                    from_key="pier",
                    to_key="beacon",
                    direction_label="Up to Beacon",
                    reverse_direction_label="Down to Pier",
                    compass_direction="E",
                    distance_meters=80,
                ),
            ],
            global_rules=WorldGlobalRules(
                genre="Maritime Fantasy",
                tone="Salt and intrigue",
                setting_overview="Tidewater port and outer reefs.",
            ),
            lore_nodes=[],
        ),
        owner_id=owner_id,
    )
    by_name = {c.name: c.id for c in world.containers}
    return world.id, by_name


@pytest.mark.asyncio
async def test_container_depth_validation_bounds_and_icon_sync(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    user = seed_user(repo, username="depth_owner", role="user")
    world_id, ids = _create_hierarchy_world(repo, user.id)

    # Reject invalid depth values, duplicates, child-floor and parent-ceiling inversions, and lore guard
    for bad_patches in (
        [{"field": "container.depth", "op": "set", "target_id": ids["Signal Tower"], "value": 0}],
        [{"field": "container.depth", "op": "set", "target_id": ids["Signal Tower"], "value": 5}],
        [{"field": "container.depth", "op": "set", "target_id": ids["Signal Tower"], "value": True}],
        [{"field": "container.depth", "op": "set", "target_id": ids["Signal Tower"], "value": 2.5}],
        [{"field": "container.depth", "op": "set", "target_id": ids["Signal Tower"], "value": "2"}],
        [
            {"field": "container.depth", "op": "set", "target_id": ids["Signal Tower"], "value": 2},
            {"field": "container.depth", "op": "set", "target_id": ids["Signal Tower"], "value": 3},
        ],
        # Child floor: Outer Reach (L3) holds Dock Ward (L2), cannot lower to L2
        [{"field": "container.depth", "op": "set", "target_id": ids["Outer Reach"], "value": 2}],
        # Parent ceiling: Dock Ward (L2) sits inside Outer Reach (L3), cannot raise to L3
        [{"field": "container.depth", "op": "set", "target_id": ids["Dock Ward"], "value": 3}],
        # L1 lore guard: Salt Tavern has 2 lore entries, cannot raise without removing lore
        [{"field": "container.depth", "op": "set", "target_id": ids["Salt Tavern"], "value": 2}],
    ):
        with pytest.raises(ProposalValidationError):
            build_asset_proposal(
                repo,
                user,
                kind="world",
                id_or_name=world_id,
                summary="Invalid depth test",
                patches=bad_patches,
            )

    # No-op depth patch (value == current depth) raises ProposalValidationError for no changes
    with pytest.raises(ProposalValidationError, match="no changes"):
        build_asset_proposal(
            repo,
            user,
            kind="world",
            id_or_name=world_id,
            summary="No-op depth",
            patches=[{"field": "container.depth", "op": "set", "target_id": ids["Signal Tower"], "value": 1}],
        )

    # Custom icon ("castle") is preserved when promoting Signal Tower L1 -> L3
    prop_custom, _ = build_asset_proposal(
        repo,
        user,
        kind="world",
        id_or_name=world_id,
        summary="Promote Signal Tower to L3",
        patches=[
            {
                "field": "container.depth",
                "op": "set",
                "target_id": ids["Signal Tower"],
                "value": 3,
                "rationale": "Signal Tower spans multiple coastal zones.",
            }
        ],
    )
    assert prop_custom.changes[0].value_kind == "number"
    assert prop_custom.changes[0].min_value == 1
    assert prop_custom.changes[0].max_value == 4

    # Inline float or out-of-range edits (0, 5, 2.5) must fail cleanly on apply
    for bad_inline in (0, 5, 2.5):
        with pytest.raises(ProposalValidationError):
            await apply_asset_proposal(
                repo,
                user,
                prop_custom,
                selected_items=prop_custom.changes,
                edited_values={prop_custom.changes[0].change_id: bad_inline},
            )

    # Inline edit to current depth (1 -> 1) is an accepted no-op
    _, _, no_op_world = await apply_asset_proposal(
        repo,
        user,
        prop_custom,
        selected_items=prop_custom.changes,
        edited_values={prop_custom.changes[0].change_id: 1},
    )
    tower_noop = next(c for c in no_op_world["containers"] if c["id"] == ids["Signal Tower"])
    assert tower_noop["depth"] == 1
    assert tower_noop["icon"] == "castle"

    # Re-stage and apply L1 -> L3: custom icon stays "castle"
    prop_custom2, _ = build_asset_proposal(
        repo,
        user,
        kind="world",
        id_or_name=world_id,
        summary="Promote Signal Tower to L3",
        patches=[{"field": "container.depth", "op": "set", "target_id": ids["Signal Tower"], "value": 3}],
    )
    _, _, updated_dict = await apply_asset_proposal(
        repo,
        user,
        prop_custom2,
        selected_items=prop_custom2.changes,
        edited_values={},
    )
    tower_after = next(c for c in updated_dict["containers"] if c["id"] == ids["Signal Tower"])
    assert tower_after["depth"] == 3
    assert tower_after["icon"] == "castle"

    # Default icon ("building-2") syncs when demoting/promoting an uncustomized container
    world_obj = repo.get_world(world_id, base_only=True, owner_id=user.id)
    repo.update_world(
        world_id,
        WorldUpdatePayload(
            name=world_obj.name,
            global_rules=world_obj.global_rules,
            containers=[
                c.model_copy(update={"icon": "globe-2"}) if c.id == ids["Signal Tower"] else c
                for c in world_obj.containers
            ],
            locations=world_obj.locations,
            edges=world_obj.edges,
            lore_nodes=world_obj.lore_nodes,
        ),
        owner_id=user.id,
    )
    prop_default_sync, _ = build_asset_proposal(
        repo,
        user,
        kind="world",
        id_or_name=world_id,
        summary="Lower Signal Tower to L1",
        patches=[{"field": "container.depth", "op": "set", "target_id": ids["Signal Tower"], "value": 1}],
    )
    _, _, synced_dict = await apply_asset_proposal(
        repo,
        user,
        prop_default_sync,
        selected_items=prop_default_sync.changes,
        edited_values={},
    )
    tower_synced = next(c for c in synced_dict["containers"] if c["id"] == ids["Signal Tower"])
    assert tower_synced["depth"] == 1
    assert tower_synced["icon"] == "building-2"

    # icon=None also syncs to new tier's default icon
    world_none_icon = repo.get_world(world_id, base_only=True, owner_id=user.id)
    repo.update_world(
        world_id,
        WorldUpdatePayload(
            name=world_none_icon.name,
            global_rules=world_none_icon.global_rules,
            containers=[
                c.model_copy(update={"icon": None}) if c.id == ids["Signal Tower"] else c
                for c in world_none_icon.containers
            ],
            locations=world_none_icon.locations,
            edges=world_none_icon.edges,
            lore_nodes=world_none_icon.lore_nodes,
        ),
        owner_id=user.id,
    )
    prop_none_sync, _ = build_asset_proposal(
        repo,
        user,
        kind="world",
        id_or_name=world_id,
        summary="Promote iconless tower to L2",
        patches=[{"field": "container.depth", "op": "set", "target_id": ids["Signal Tower"], "value": 2}],
    )
    _, _, none_synced_dict = await apply_asset_proposal(
        repo,
        user,
        prop_none_sync,
        selected_items=prop_none_sync.changes,
        edited_values={},
    )
    tower_none = next(c for c in none_synced_dict["containers"] if c["id"] == ids["Signal Tower"])
    assert tower_none["depth"] == 2
    assert tower_none["icon"] == "map"


@pytest.mark.asyncio
async def test_container_depth_multi_batch_partial_checkbox_and_cow(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "wgm_depth_batch.db")
    user = seed_user(repo, username="batch_owner", role="user")
    world_id, ids = _create_hierarchy_world(repo, user.id)
    base_world = repo.get_world(world_id, base_only=True, owner_id=user.id)
    tavern = next(c for c in base_world.containers if c.id == ids["Salt Tavern"])
    lore_ids = [ln.id for ln in tavern.lore_nodes]
    assert len(lore_ids) == 2

    # Partial lore removal (1 of 2) + L1 -> L2 must fail at staging time
    with pytest.raises(ProposalValidationError):
        build_asset_proposal(
            repo,
            user,
            kind="world",
            id_or_name=world_id,
            summary="Partial lore removal fail",
            patches=[
                {
                    "field": "container.lore_nodes",
                    "op": "remove_item",
                    "parent_id": ids["Salt Tavern"],
                    "target_id": lore_ids[0],
                },
                {
                    "field": "container.depth",
                    "op": "set",
                    "target_id": ids["Salt Tavern"],
                    "value": 2,
                },
            ],
        )

    # Valid multi-container + full lore-removal batch:
    # Outer Reach L3->L4, Dock Ward L2->L3, remove both lore entries + Salt Tavern L1->L2
    prop_promote, _ = build_asset_proposal(
        repo,
        user,
        kind="world",
        id_or_name=world_id,
        summary="Re-tier Archipelago upward by 1",
        patches=[
            {"field": "container.depth", "op": "set", "target_id": ids["Outer Reach"], "value": 4},
            {"field": "container.depth", "op": "set", "target_id": ids["Dock Ward"], "value": 3},
            {
                "field": "container.lore_nodes",
                "op": "remove_item",
                "parent_id": ids["Salt Tavern"],
                "target_id": lore_ids[0],
            },
            {
                "field": "container.lore_nodes",
                "op": "remove_item",
                "parent_id": ids["Salt Tavern"],
                "target_id": lore_ids[1],
            },
            {"field": "container.depth", "op": "set", "target_id": ids["Salt Tavern"], "value": 2},
        ],
    )
    assert len(prop_promote.changes) == 5

    # Unchecking Outer Reach L3->L4 while keeping Dock Ward L2->L3 fails on apply
    partial_missing_parent = [
        c for c in prop_promote.changes if c.target_id != ids["Outer Reach"]
    ]
    with pytest.raises(ProposalValidationError):
        await apply_asset_proposal(
            repo, user, prop_promote, selected_items=partial_missing_parent, edited_values={}
        )

    # Create an active campaign referencing this world so applying triggers a CoW fork
    char = seed_character(repo, owner_id=user.id)
    persona = repo.create_persona(PersonaCreatePayload(name="Sailor"), owner_id=user.id)
    campaign = repo.create_campaign(
        name="Tidewater Run",
        world_id=world_id,
        character_id=char.id,
        persona_id=persona.id,
        owner_id=user.id,
    )
    forked, new_world_id, forked_dict = await apply_asset_proposal(
        repo, user, prop_promote, selected_items=prop_promote.changes, edited_values={}
    )
    assert forked is True
    assert new_world_id != world_id

    camp_world = repo.get_world(campaign.world_id, base_only=True, owner_id=user.id)
    assert next(c for c in camp_world.containers if c.name == "Salt Tavern").depth == 1

    tavern_new = next(c for c in forked_dict["containers"] if c["name"] == "Salt Tavern")
    dock_new = next(c for c in forked_dict["containers"] if c["name"] == "Dock Ward")
    reach_new = next(c for c in forked_dict["containers"] if c["name"] == "Outer Reach")
    assert tavern_new["depth"] == 2
    assert tavern_new["icon"] == "map"
    assert tavern_new["lore_nodes"] == []
    assert dock_new["depth"] == 3
    assert dock_new["icon"] == "globe-2"
    assert reach_new["depth"] == 4

    # Batch L2 -> L1 + container.description + container.lore_nodes add_item
    prop_demote, _ = build_asset_proposal(
        repo,
        user,
        kind="world",
        id_or_name=new_world_id,
        summary="Restore Salt Tavern to L1 with description and lore",
        patches=[
            {"field": "container.depth", "op": "set", "target_id": tavern_new["id"], "value": 1},
            {
                "field": "container.description",
                "op": "set",
                "target_id": tavern_new["id"],
                "value": "Oak beams and brine.",
            },
            {
                "field": "container.lore_nodes",
                "op": "add_item",
                "parent_id": tavern_new["id"],
                "value": {
                    "title": "Harbor Ledger",
                    "category": "rumor",
                    "content": "Kept behind the bar.",
                    "entity_tags": ["ledger"],
                },
            },
        ],
    )
    # Unchecking L2->L1 while leaving container.description checked must fail (no L2 mutation bypass)
    only_desc = [c for c in prop_demote.changes if c.field_path == "container.description"]
    with pytest.raises(ProposalValidationError):
        await apply_asset_proposal(
            repo, user, prop_demote, selected_items=only_desc, edited_values={}
        )

    # Unchecking L2->L1 while leaving container.lore_nodes add_item checked must fail
    only_lore = [c for c in prop_demote.changes if c.field_path == "container.lore_nodes"]
    with pytest.raises(ProposalValidationError):
        await apply_asset_proposal(
            repo, user, prop_demote, selected_items=only_lore, edited_values={}
        )

    # Full checked batch succeeds
    _, _, demoted_dict = await apply_asset_proposal(
        repo, user, prop_demote, selected_items=prop_demote.changes, edited_values={}
    )
    restored = next(c for c in demoted_dict["containers"] if c["id"] == tavern_new["id"])
    assert restored["depth"] == 1
    assert restored["icon"] == "building-2"
    assert restored["description"] == "Oak beams and brine."
    assert len(restored["lore_nodes"]) == 1


@pytest.mark.asyncio
async def test_snapshot_hash_detects_container_reparent_and_icon_changes(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "wgm_hash.db")
    user = seed_user(repo, username="hash_owner", role="user")
    world_id, ids = _create_hierarchy_world(repo, user.id)
    world = repo.get_world(world_id, base_only=True, owner_id=user.id)
    base_hash = compute_world_snapshot_hash(world)

    reparented = world.model_copy(
        update={
            "containers": [
                c.model_copy(update={"parent_container_id": ids["Outer Reach"]})
                if c.id == ids["Signal Tower"]
                else c
                for c in world.containers
            ]
        }
    )
    assert compute_world_snapshot_hash(reparented) != base_hash

    reiconed = world.model_copy(
        update={
            "containers": [
                c.model_copy(update={"icon": "anchor"})
                if c.id == ids["Signal Tower"]
                else c
                for c in world.containers
            ]
        }
    )
    assert compute_world_snapshot_hash(reiconed) != base_hash

    prop, _ = build_asset_proposal(
        repo,
        user,
        kind="world",
        id_or_name=world_id,
        summary="Raise Signal Tower to L2",
        patches=[{"field": "container.depth", "op": "set", "target_id": ids["Signal Tower"], "value": 2}],
    )
    # Simulate Map Editor reparenting Signal Tower under Dock Ward (L2) before user applies
    repo.update_world(
        world_id,
        WorldUpdatePayload(
            name=world.name,
            global_rules=world.global_rules,
            containers=[
                c.model_copy(update={"parent_container_id": ids["Dock Ward"]})
                if c.id == ids["Signal Tower"]
                else c
                for c in world.containers
            ],
            locations=world.locations,
            edges=world.edges,
            lore_nodes=world.lore_nodes,
        ),
        owner_id=user.id,
    )
    with pytest.raises(ProposalConflictError):
        await apply_asset_proposal(
            repo, user, prop, selected_items=prop.changes, edited_values={}
        )


@pytest.mark.asyncio
async def test_put_world_route_and_campaign_isolation(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "wgm_http_depth.db")
    user = seed_user(repo, username="http_owner", role="user")
    world_id, ids = _create_hierarchy_world(repo, user.id)
    world = repo.get_world(world_id, base_only=True, owner_id=user.id)

    old_override = main_module.app.dependency_overrides.get(main_module.get_current_user)
    old_get_repo = worlds_router.get_repo
    worlds_router.get_repo = lambda: repo  # type: ignore[assignment]
    main_module.app.dependency_overrides[main_module.get_current_user] = lambda: user
    try:
        client = TestClient(main_module.app)
        # Valid PUT /api/worlds/{world_id} updating Signal Tower L1 -> L4
        valid_payload = WorldUpdatePayload(
            name=world.name,
            global_rules=world.global_rules,
            containers=[
                c.model_copy(update={"depth": 4, "icon": "globe-2"})
                if c.id == ids["Signal Tower"]
                else c
                for c in world.containers
            ],
            locations=world.locations,
            edges=world.edges,
            lore_nodes=world.lore_nodes,
        )
        res_ok = client.put(f"/api/worlds/{world_id}", json=valid_payload.model_dump())
        assert res_ok.status_code == 200
        updated_tower = next(c for c in res_ok.json()["containers"] if c["id"] == ids["Signal Tower"])
        assert updated_tower["depth"] == 4

        # Invalid PUT /api/worlds/{world_id}: Dock Ward (L2) raised to L3 inside Outer Reach (L3)
        bad_hier_raw = valid_payload.model_dump()
        for c in bad_hier_raw["containers"]:
            if c["id"] == ids["Dock Ward"]:
                c["depth"] = 3
        res_bad_hier = client.put(f"/api/worlds/{world_id}", json=bad_hier_raw)
        assert res_bad_hier.status_code == 422

        # Invalid PUT /api/worlds/{world_id}: Salt Tavern (has lore) raised to L2
        bad_lore_raw = valid_payload.model_dump()
        for c in bad_lore_raw["containers"]:
            if c["id"] == ids["Salt Tavern"]:
                c["depth"] = 2
        res_bad_lore = client.put(f"/api/worlds/{world_id}", json=bad_lore_raw)
        assert res_bad_lore.status_code == 422
    finally:
        worlds_router.get_repo = old_get_repo
        if old_override is not None:
            main_module.app.dependency_overrides[main_module.get_current_user] = old_override
        else:
            main_module.app.dependency_overrides.pop(main_module.get_current_user, None)

    # Active campaign update_campaign_map still rejects depth changes on existing containers
    char = seed_character(repo, owner_id=user.id)
    persona = repo.create_persona(PersonaCreatePayload(name="Captain"), owner_id=user.id)
    campaign = repo.create_campaign(
        name="Campaign Lock",
        world_id=world_id,
        character_id=char.id,
        persona_id=persona.id,
        owner_id=user.id,
    )
    camp_world = repo.get_world(campaign.world_id, base_only=True, owner_id=user.id)
    with pytest.raises(ValueError, match="Cannot change depth level"):
        repo.update_campaign_map(
            campaign.id,
            CampaignMapUpdatePayload(
                containers=[
                    c.model_copy(update={"depth": 2}) if c.name == "Signal Tower" else c
                    for c in camp_world.containers
                ],
                locations=camp_world.locations,
                edges=camp_world.edges,
            ),
            owner_id=user.id,
        )
