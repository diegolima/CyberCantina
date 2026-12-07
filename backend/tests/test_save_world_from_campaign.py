"""Tests for saving evolved campaign worlds to the World Library (Save As & Update Existing)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
import uuid

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.db.repository import CantinaRepository
from app.db.seed import seed_showcase_for_user
from app.db.vector_store import combine_entry_text
from app.routers.campaign_routes.schemas_and_gate import campaign_turn_gate
from app.schemas.character import CognitionBlock, ItemInstance
from app.schemas.turn import (
    CampaignMapUpdatePayload,
    CampaignWorldSettings,
    PostTurnStateDelta,
    PreTurnAnalysis,
    SpawnedLocationProp,
    WorldPostTurnDelta,
    WorldStateSnapshot,
)
from app.schemas.world import (
    LocationContainer,
    LocationEdgeDraft,
    LocationLoreNodeDraft,
    LocationNodeDraft,
    LocationProp,
    WorldLoreNodeDraft,
    WorldUpdatePayload,
)
from tests.factories import (
    seed_campaign,
    seed_character,
    seed_linear_world,
    seed_minimal_scenario,
    seed_world,
)


def _save_simple_turn(
    repo: CantinaRepository,
    *,
    campaign_id: str,
    parent_turn_id: str,
    character_id: str,
    location_id: str,
    world_timestamp: str = "2094-11-16 09:30",
    revealed_edge_ids: list[str] | None = None,
    revealed_lore_ids: list[str] | None = None,
    revealed_prop_ids: list[str] | None = None,
    claimed_prop_ids: list[str] | None = None,
    spawned_props: list[SpawnedLocationProp] | None = None,
    phase5_pending: bool = False,
) -> str:
    parent = repo.get_turn_node(parent_turn_id)
    prev_cs = parent.character_states[character_id]
    new_turn_id = f"turn_{uuid.uuid4().hex[:10]}"
    ws = WorldStateSnapshot(
        turn_id=new_turn_id,
        world_timestamp=world_timestamp,
        active_location_id=location_id,
        visited_location_ids=[location_id],
        revealed_edge_ids=revealed_edge_ids or [],
        revealed_lore_ids=revealed_lore_ids or [],
        revealed_prop_ids=revealed_prop_ids or [],
        claimed_prop_ids=claimed_prop_ids or [],
        spawned_props=spawned_props or [],
    )
    turn = repo.save_turn_node(
        turn_id=new_turn_id,
        campaign_id=campaign_id,
        parent_turn_id=parent_turn_id,
        depth_index=parent.depth_index + 1,
        user_message="Explore",
        actor_id=character_id,
        raw_prose="You inspect the sector.",
        cognition=CognitionBlock(
            internal_monologue="Checking the room.",
            feeling="neutral",
            action_intent="explore",
        ),
        pre_turn=PreTurnAnalysis(
            intent="explore",
            target_actor=character_id,
            keywords=["explore"],
        ),
        world_snapshot=ws,
        character_state=prev_cs.model_copy(
            update={"turn_id": new_turn_id, "current_location_id": location_id}
        ),
        post_turn=PostTurnStateDelta(
            world_delta=WorldPostTurnDelta(time_elapsed_minutes=15)
        ),
        recalled_items=[],
    )
    if phase5_pending:
        conn = repo._connect()
        try:
            conn.execute(
                "UPDATE turn_nodes SET telemetry_json = ? WHERE id = ?",
                (json.dumps({"phase5_pending": True}), turn.id),
            )
            conn.commit()
        finally:
            conn.close()
    return turn.id


def test_save_as_preserves_branch_edits_lore_props_media_and_isolation(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    client, repo, _media = api_env
    headers, user_id, _ = api_user_factory("alice", role="admin")

    artifact_draft = WorldLoreNodeDraft(
        title="Cipher Key",
        category="artifact",
        content="Encrypted hardware token.",
        entity_tags=["cipher", "key"],
    )
    world, locs = seed_linear_world(
        repo,
        owner_id=user_id,
        names=("Main Plaza", "Vault"),
        lore_nodes=[
            artifact_draft,
            WorldLoreNodeDraft(
                title="Old History",
                category="history",
                content="Should survive unless tombstoned.",
                entity_tags=["old", "history"],
            ),
        ],
    )
    # Seed base props on Main Plaza + media link + unsupported_fields
    orig_artifact_id = next(
        ln.id for ln in world.lore_nodes if ln.category == "artifact"
    )
    base_prop = LocationProp(
        id="prop_base_cipher",
        name="Cipher Key",
        note="On the counter.",
        flags=["artifact"],
        lore_id=orig_artifact_id,
        is_hidden=False,
    )
    claimed_prop = LocationProp(
        id="prop_base_medkit",
        name="Field Medkit",
        note="Tucked under the bench.",
        flags=["portable"],
        is_hidden=True,
    )
    base_w = repo.get_world(world.id, base_only=True)
    world = repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=base_w.name,
            global_rules=base_w.global_rules,
            containers=base_w.containers,
            locations=[
                locs[0].model_copy(update={"props": [base_prop, claimed_prop]}),
                locs[1],
            ],
            edges=base_w.edges,
            lore_nodes=base_w.lore_nodes,
            unsupported_fields={"legacy_rating": "M"},
        ),
        owner_id=user_id,
    )
    # Attach a dummy world media asset link
    img_dir = _media / "assets" / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    (img_dir / "scene.webp").write_bytes(b"RIFFWEBP")
    conn = repo._connect()
    try:
        conn.execute(
            """
            INSERT INTO media_assets (
                id, owner_id, entity_scope, media_type, role, filename, label, mime_type, byte_size, is_public, created_at
            )
            VALUES ('ma_test_1', ?, 'world', 'image', 'world_scene', 'scene.webp', 'Plaza', 'image/webp', 12, 0, '2026-01-01T00:00:00Z')
            """,
            (user_id,),
        )
        conn.execute(
            """
            INSERT INTO world_media_links (world_id, media_id, sort_order, label_override, created_at)
            VALUES (?, 'ma_test_1', 0, 'Plaza Art', '2026-01-01T00:00:00Z')
            """,
            (world.id,),
        )
        conn.commit()
    finally:
        conn.close()

    char = seed_character(repo, owner_id=user_id, world_id=world.id, name="Kira")
    camp = seed_campaign(repo, owner_id=user_id, world_id=world.id, character_id=char.id)
    # Unlock GM Mode + toggle campaign-only settings that must NOT leak to saved world
    repo.update_campaign_world_settings(
        camp.id,
        CampaignWorldSettings(
            unlock_lore=True,
            describe_on_first_visit=False,
            auto_spawn_props_on_search_crit=True,
        ),
        owner_id=user_id,
    )

    # Branch A (off-branch) creates a stray location that MUST NOT appear in Branch B snapshot
    t0 = camp.active_leaf_turn_id
    assert t0 is not None
    t_off = _save_simple_turn(
        repo,
        campaign_id=camp.id,
        parent_turn_id=t0,
        character_id=char.id,
        location_id=locs[0].id,
        world_timestamp="2099-01-01 00:00",
    )
    repo.create_linked_location(
        camp.id,
        from_location_id=locs[0].id,
        name="Off-Branch Alley",
        description="Only exists on off-branch.",
        environmental_tags=["alley"],
        compass_direction="W",
        distance_meters=50,
        owner_id=user_id,
    )
    assert t_off

    # Checkout back to t0 and advance Main Branch B
    repo.checkout_turn_branch(camp.id, t0, owner_id=user_id)
    t_b1 = _save_simple_turn(
        repo,
        campaign_id=camp.id,
        parent_turn_id=t0,
        character_id=char.id,
        location_id=locs[0].id,
        world_timestamp="2094-11-16 14:45",
        claimed_prop_ids=["prop_base_medkit"],
        spawned_props=[
            SpawnedLocationProp(
                location_id=locs[0].id,
                id="prop_base_cipher",
                name="Cipher Key (Cracked)",
                note="GM-edited artifact prop.",
                flags=["artifact"],
                lore_id=orig_artifact_id,
                is_hidden=False,
                auto_spawned=False,
            ),
            SpawnedLocationProp(
                location_id=locs[0].id,
                id="prop_gm_added",
                name="GM Datapad",
                note="Added by GM.",
                flags=["portable"],
                is_hidden=False,
                auto_spawned=False,
            ),
            SpawnedLocationProp(
                location_id=locs[0].id,
                id="prop_crit_junk",
                name="Rusty Bolt",
                note="Auto-spawned on /search crit.",
                flags=["portable"],
                is_hidden=False,
                auto_spawned=True,
            ),
        ],
    )
    # Create a branch location + container + Location Major Event override + World Major Event
    bundle = repo.create_linked_location(
        camp.id,
        from_location_id=locs[0].id,
        name="Skybridge",
        description="Glass bridge over the atrium.",
        environmental_tags=["glass", "bridge"],
        compass_direction="E",
        distance_meters=90,
        owner_id=user_id,
    )
    skybridge = next(loc for loc in bundle.visible_locations if loc.name == "Skybridge")
    new_cont = LocationContainer(
        id="new_cont_tower",
        world_id=world.id,
        depth=1,
        name="North Tower",
        description="Upper glass tower.",
        environmental_tags=["tower"],
    )
    repo.update_campaign_map(
        camp.id,
        CampaignMapUpdatePayload(
            containers=[new_cont],
            locations=[
                *[
                    loc.model_copy(
                        update={
                            "container_id": "new_cont_tower",
                            "description": "Glass bridge scarred by laser fire.",
                        }
                    )
                    if loc.id == skybridge.id
                    else loc
                    for loc in bundle.visible_locations
                ]
            ],
            edges=bundle.visible_edges,
        ),
        owner_id=user_id,
    )
    # Add campaign location lore & tombstoned/edited world lore + major event
    repo.update_campaign_location_lore(
        camp.id,
        skybridge.id,
        [
            LocationLoreNodeDraft(
                title="Hidden Hatch",
                category="secret",
                content="Under the third tile.",
                entity_tags=["hatch", "secret"],
            )
        ],
        owner_id=user_id,
    )
    conn = repo._connect()
    try:
        old_hist = next(ln for ln in world.lore_nodes if ln.title == "Old History")
        conn.execute(
            "INSERT INTO campaign_lore_tombstones (campaign_id, turn_id, lore_id) VALUES (?, ?, ?)",
            (camp.id, t_b1, old_hist.id),
        )
        conn.execute(
            """
            INSERT INTO lore_nodes (
                id, world_id, location_id, container_id, campaign_id, created_at_turn_id,
                origin_lore_id, is_major_event, title, category, content, entity_tags_json
            )
            VALUES ('lore_me_1', ?, NULL, NULL, ?, ?, NULL, 1, 'Reactor Meltdown', 'history', 'The east wing burned.', '["reactor","meltdown"]')
            """,
            (world.id, camp.id, t_b1),
        )
        conn.commit()
    finally:
        conn.close()

    # Preview check
    prev_res = client.get(f"/api/campaigns/{camp.id}/save-world-preview", headers=headers)
    assert prev_res.status_code == 200
    prev = prev_res.json()
    assert prev["can_update_existing"] is True
    assert prev["counts"]["major_events"] == 1
    assert prev["counts"]["locations"] == 3
    assert prev["counts"]["containers"] == 1
    assert prev["delta"]["locations_added"] == 1
    assert prev["delta"]["lore_removed"] == 1
    assert prev["validation_errors"] == []

    # Save As with default flags (major_events OFF, clock OFF)
    save_res = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={
            "mode": "save_as",
            "name": "Linear Test Sector (Campaign Copy)",
            "include_major_events": False,
            "use_current_clock": False,
        },
        headers=headers,
    )
    assert save_res.status_code == 200
    body = save_res.json()
    assert body["mode"] == "save_as"
    assert body["major_events_included"] == 0
    saved = body["world"]
    assert saved["id"] != world.id
    assert saved["global_rules"]["starting_timestamp"] == "2094-11-14 23:15"
    assert saved["global_rules"]["describe_on_first_visit"] is True
    assert saved["global_rules"]["auto_spawn_props_on_search_crit"] is False
    assert saved["unsupported_fields"] == {"legacy_rating": "M"}
    assert len(saved["media"]) == 1

    saved_loc_names = {loc["name"] for loc in saved["locations"]}
    assert saved_loc_names == {"Main Plaza", "Vault", "Skybridge"}
    assert "Off-Branch Alley" not in saved_loc_names
    saved_sky = next(loc for loc in saved["locations"] if loc["name"] == "Skybridge")
    assert saved_sky["description"] == "Glass bridge scarred by laser fire."
    assert any(ln["category"] == "secret" and ln["title"] == "Hidden Hatch" for ln in saved_sky["lore_nodes"])

    saved_plaza = next(loc for loc in saved["locations"] if loc["name"] == "Main Plaza")
    prop_names = [p["name"] for p in saved_plaza["props"]]
    assert "Cipher Key (Cracked)" in prop_names
    assert "Field Medkit" in prop_names  # claimed prop restored
    assert "GM Datapad" in prop_names
    assert "Rusty Bolt" not in prop_names  # /search auto-spawned dropped
    assert prop_names.count("Cipher Key (Cracked)") == 1
    cracked_prop = next(p for p in saved_plaza["props"] if p["name"] == "Cipher Key (Cracked)")
    new_artifact_id = next(ln["id"] for ln in saved["lore_nodes"] if ln["category"] == "artifact")
    assert cracked_prop["lore_id"] == new_artifact_id
    assert cracked_prop["lore_id"] != orig_artifact_id

    lore_titles = {ln["title"] for ln in saved["lore_nodes"]}
    assert "Old History" not in lore_titles
    assert "Reactor Meltdown" not in lore_titles

    # Source library character MUST stay linked to original world on save_as
    reloaded_char = repo.get_character(char.id)
    assert reloaded_char.world_id == world.id

    # Save As again with Sequel World flags ON
    seq_res = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={
            "mode": "save_as",
            "name": "Linear Sequel World",
            "include_major_events": True,
            "use_current_clock": True,
        },
        headers=headers,
    )
    assert seq_res.status_code == 200
    seq_body = seq_res.json()
    assert seq_body["major_events_included"] == 1
    assert seq_body["world"]["global_rules"]["starting_timestamp"] == "2094-11-16 14:45"
    me_lore = next(ln for ln in seq_body["world"]["lore_nodes"] if ln["title"] == "Reactor Meltdown")
    assert me_lore["category"] == "history"
    assert me_lore["is_major_event"] is True
    assert me_lore["event_timestamp"] is None


def test_seeded_world_forces_save_as_and_clears_seed_metadata(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("seeded_player", role="user")
    seed_showcase_for_user(repo, user_id)
    worlds = repo.list_worlds(owner_id=user_id)
    chars = repo.list_characters(owner_id=user_id)
    seeded_world = worlds[0]
    seeded_char = chars[0]
    camp = seed_campaign(
        repo,
        owner_id=user_id,
        world_id=seeded_world.id,
        character_id=seeded_char.id,
    )

    prev = client.get(f"/api/campaigns/{camp.id}/save-world-preview", headers=headers).json()
    assert prev["can_update_existing"] is False
    assert prev["update_disabled_reason"] == "seeded_world"

    bad = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={"mode": "update_existing", "name": "Nope"},
        headers=headers,
    )
    assert bad.status_code == 400

    ok = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={"mode": "save_as", "name": prev["suggested_copy_name"]},
        headers=headers,
    )
    assert ok.status_code == 200
    saved = ok.json()["world"]
    assert saved["seed_update"] is None
    conn = repo._connect()
    try:
        row = conn.execute(
            "SELECT seed_key, seed_version, seed_modified, owner_id FROM worlds WHERE id = ?",
            (saved["id"],),
        ).fetchone()
        assert row is not None
        assert row["seed_key"] is None
        assert row["seed_version"] is None
        assert row["seed_modified"] == 0
        assert row["owner_id"] == user_id
    finally:
        conn.close()


def test_update_existing_cow_impact_and_frozen_transition(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("bob", role="admin")

    world, locs = seed_linear_world(
        repo,
        owner_id=user_id,
        names=("Hub", "Dock"),
        lore_nodes=[
            WorldLoreNodeDraft(
                title="Sun Blade",
                category="artifact",
                content="Solar-forged blade.",
                entity_tags=["sun", "blade"],
            )
        ],
    )
    art_id = next(ln.id for ln in world.lore_nodes if ln.category == "artifact")
    char = seed_character(
        repo,
        owner_id=user_id,
        world_id=world.id,
        name="Lyra",
        equipped=[
            ItemInstance(
                id="item_sun",
                name="Sun Blade",
                flags=["artifact"],
                lore_id=art_id,
            )
        ],
    )
    camp1 = seed_campaign(repo, owner_id=user_id, world_id=world.id, character_id=char.id, name="Run 1")
    camp2 = seed_campaign(repo, owner_id=user_id, world_id=world.id, character_id=char.id, name="Run 2")
    assert camp2

    # Tombstone the artifact lore in camp1
    conn = repo._connect()
    try:
        conn.execute(
            "INSERT INTO campaign_lore_tombstones (campaign_id, turn_id, lore_id) VALUES (?, ?, ?)",
            (camp1.id, camp1.active_leaf_turn_id, art_id),
        )
        conn.commit()
    finally:
        conn.close()

    prev = client.get(f"/api/campaigns/{camp1.id}/save-world-preview", headers=headers).json()
    assert prev["can_update_existing"] is True
    impact = prev["update_impact"]
    assert impact["other_campaigns_count"] == 1
    assert [c["name"] for c in impact["linked_characters"]] == ["Lyra"]
    assert len(impact["broken_artifact_links"]) == 1
    assert impact["broken_artifact_links"][0]["item_name"] == "Sun Blade"

    res = client.post(
        f"/api/campaigns/{camp1.id}/save-world",
        json={"mode": "update_existing", "name": "Updated Hub World"},
        headers=headers,
    )
    assert res.status_code == 200
    updated_world = res.json()["world"]
    assert updated_world["id"] != world.id

    # Linked character repointed and broken artifact stripped
    reloaded_char = repo.get_character(char.id)
    assert reloaded_char.world_id == updated_world["id"]
    assert reloaded_char.equipped[0].lore_id is None
    assert "artifact" not in reloaded_char.equipped[0].flags

    # Old campaign stays pinned to frozen snapshot, and next preview reports frozen_cow
    prev_after = client.get(f"/api/campaigns/{camp1.id}/save-world-preview", headers=headers).json()
    assert prev_after["can_update_existing"] is False
    assert prev_after["update_disabled_reason"] == "frozen_cow"


def test_spoiler_safe_preview_and_validation_scrubbing(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("player", role="user")

    world = seed_world(
        repo,
        owner_id=user_id,
        name="Secret World",
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Public Atrium",
                summary="Open lobby.",
                description="Bright lobby.",
                environmental_tags=["lobby"],
                is_starting_location=True,
                is_hub=True,
                lore_nodes=[
                    LocationLoreNodeDraft(
                        title="Hidden Safe",
                        category="secret",
                        content="Behind the painting.",
                        entity_tags=["safe"],
                    )
                ],
                props=[
                    LocationProp(
                        id="prop_hidden_key",
                        name="Hidden Key",
                        note="Under rug.",
                        flags=["portable"],
                        is_hidden=True,
                    )
                ],
            ),
            LocationNodeDraft(
                key="vault",
                name="Secret Vault",
                summary="Hidden bunker.",
                description="Steel bunker.",
                environmental_tags=["bunker"],
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hub",
                to_key="vault",
                direction_label="Trapdoor",
                reverse_direction_label="Ladder Up",
                compass_direction="N",
                reverse_compass_direction="S",
                distance_meters=20,
                is_secret=True,
                bidirectional=True,
            )
        ],
    )
    char = seed_character(repo, owner_id=user_id, world_id=world.id)
    camp = seed_campaign(repo, owner_id=user_id, world_id=world.id, character_id=char.id)
    # Ensure unlock_lore is False
    repo.update_campaign_world_settings(
        camp.id,
        CampaignWorldSettings(unlock_lore=False),
        owner_id=user_id,
    )

    prev = client.get(f"/api/campaigns/{camp.id}/save-world-preview", headers=headers).json()
    assert prev["unlock_lore"] is False
    assert prev["counts"]["locations"] == 1
    assert prev["counts"]["edges"] == 0
    assert prev["counts"]["lore_nodes"] == 0
    assert prev["counts"]["props"] == 0

    # Save As in Player Mode MUST still preserve all unrevealed secrets intact
    res = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={"mode": "save_as", "name": "Player Saved Copy"},
        headers=headers,
    )
    assert res.status_code == 200
    saved = res.json()["world"]
    assert len(saved["locations"]) == 2
    assert len(saved["edges"]) == 2
    atrium = next(loc for loc in saved["locations"] if loc["name"] == "Public Atrium")
    assert len(atrium["lore_nodes"]) == 1
    assert atrium["lore_nodes"][0]["category"] == "secret"
    assert len(atrium["props"]) == 1
    assert atrium["props"][0]["is_hidden"] is True

    # Disconnected secret location scrubs unrevealed room name in Player Mode
    conn = repo._connect()
    try:
        conn.execute("DELETE FROM location_edges WHERE world_id = ?", (world.id,))
        conn.commit()
    finally:
        conn.close()
    prev_broken = client.get(f"/api/campaigns/{camp.id}/save-world-preview", headers=headers).json()
    assert len(prev_broken["validation_errors"]) == 1
    assert "Secret Vault" not in prev_broken["validation_errors"][0]


def test_concurrency_gate_and_fingerprint_cache_behavior(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("concur", role="user")
    scenario = seed_minimal_scenario(repo, owner_id=user_id, with_lore=True)
    camp = scenario.campaign

    # 1. Held campaign_turn_gate returns 409 immediately
    lock = campaign_turn_gate.lock_for(camp.id)
    asyncio.run(lock.acquire())
    try:
        res_locked = client.post(
            f"/api/campaigns/{camp.id}/save-world",
            json={"mode": "save_as", "name": "Blocked Copy"},
            headers=headers,
        )
        assert res_locked.status_code == 409
    finally:
        lock.release()

    # 2. phase5_pending turn returns 409
    _save_simple_turn(
        repo,
        campaign_id=camp.id,
        parent_turn_id=str(camp.active_leaf_turn_id),
        character_id=scenario.character.id,
        location_id=scenario.locations[0].id,
        phase5_pending=True,
    )
    res_p5 = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={"mode": "save_as", "name": "Blocked P5"},
        headers=headers,
    )
    assert res_p5.status_code == 409

    # Clear phase5_pending and test embedding_fingerprint mismatch re-embeds
    conn = repo._connect()
    try:
        conn.execute("UPDATE turn_nodes SET telemetry_json = NULL WHERE campaign_id = ?", (camp.id,))
        conn.execute(
            "UPDATE vector_entries SET embedding_fingerprint = 'stale_fp_old' WHERE world_id = ?",
            (scenario.world.id,),
        )
        conn.commit()
    finally:
        conn.close()

    embed_calls: list[str] = []

    async def _fake_embed(text: str) -> np.ndarray:
        embed_calls.append(text)
        return np.ones(8, dtype=np.float32)

    monkeypatch.setattr("app.db.repository.embed_text", _fake_embed)
    res_ok = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={"mode": "save_as", "name": "Reembedded Copy"},
        headers=headers,
    )
    assert res_ok.status_code == 200
    expected_texts = {
        combine_entry_text(ln.title, ln.content, ln.entity_tags)
        for ln in scenario.world.lore_nodes
    }
    assert expected_texts.issubset(set(embed_calls))
