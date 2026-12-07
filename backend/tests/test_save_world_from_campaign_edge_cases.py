"""Adversarial edge-case, security, and regression tests for Save World from Campaign."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.db.repository import CantinaRepository
from app.db.vector_store import combine_entry_text, current_embedding_fingerprint
from app.routers.campaign_routes.schemas_and_gate import campaign_turn_gate
from app.schemas.turn import CampaignWorldSettings
from app.schemas.world import (
    LocationContainer,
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


def test_update_existing_preserves_branch_nodes_and_reembeds_stale_fingerprints(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TRAP 1 & AUDIT #1: update_existing preserves created_at_turn_id nodes and replaces stale vectors."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("vec_owner", role="admin")

    world, locs = seed_linear_world(
        repo,
        owner_id=user_id,
        names=("Plaza", "Alley"),
        lore_nodes=[
            WorldLoreNodeDraft(
                title="Stale Lore",
                category="history",
                content="Needs fresh embedding on fingerprint mismatch.",
                entity_tags=["stale"],
            ),
            WorldLoreNodeDraft(
                title="Fresh Lore",
                category="rumor",
                content="Already embedded with current fingerprint.",
                entity_tags=["fresh"],
            ),
        ],
    )
    stale_lore = next(ln for ln in world.lore_nodes if ln.title == "Stale Lore")
    fresh_lore = next(ln for ln in world.lore_nodes if ln.title == "Fresh Lore")

    char = seed_character(repo, owner_id=user_id, world_id=world.id, name="Vesper")
    camp = seed_campaign(repo, owner_id=user_id, world_id=world.id, character_id=char.id)
    repo.update_campaign_world_settings(
        camp.id,
        CampaignWorldSettings(unlock_lore=True),
        owner_id=user_id,
    )

    # Create a branch-only location + edge + location secret lore on the campaign
    bundle = repo.create_linked_location(
        camp.id,
        from_location_id=locs[0].id,
        name="Rooftop Annex",
        description="Improvised on the campaign branch.",
        environmental_tags=["roof"],
        compass_direction="N",
        distance_meters=40,
        owner_id=user_id,
    )
    annex = next(loc for loc in bundle.visible_locations if loc.name == "Rooftop Annex")
    repo.update_campaign_location_lore(
        camp.id,
        annex.id,
        [
            LocationLoreNodeDraft(
                title="Secret Trapdoor",
                category="secret",
                content="Must never be indexed into vector_entries.",
                entity_tags=["trapdoor"],
            )
        ],
        owner_id=user_id,
    )

    # Force one world lore vector to have a stale fingerprint and the other to match active fingerprint
    active_fp = current_embedding_fingerprint()
    stale_vec = np.full(8, 9.0, dtype=np.float32)
    cached_vec = np.full(8, 3.0, dtype=np.float32)
    fresh_vec = np.full(8, 7.0, dtype=np.float32)

    conn = repo._connect()
    try:
        conn.execute(
            "UPDATE vector_entries SET embedding_blob = ?, embedding_fingerprint = 'old_model_v0' WHERE id = ?",
            (stale_vec.tobytes(), stale_lore.id),
        )
        conn.execute(
            "UPDATE vector_entries SET embedding_blob = ?, embedding_fingerprint = ? WHERE id = ?",
            (cached_vec.tobytes(), active_fp, fresh_lore.id),
        )
        conn.commit()
    finally:
        conn.close()

    embed_calls: list[str] = []

    async def _fake_embed(text: str) -> np.ndarray:
        embed_calls.append(text)
        return fresh_vec

    monkeypatch.setattr("app.db.repository.embed_text", _fake_embed)

    res = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={"mode": "update_existing", "name": "Updated Linear Sector"},
        headers=headers,
    )
    assert res.status_code == 200
    updated = res.json()["world"]
    assert {loc["name"] for loc in updated["locations"]} == {"Plaza", "Alley", "Rooftop Annex"}
    assert any(
        e["from_location_id"] != e["to_location_id"]
        and {e["from_location_id"], e["to_location_id"]}
        == {
            next(loc["id"] for loc in updated["locations"] if loc["name"] == "Plaza"),
            next(loc["id"] for loc in updated["locations"] if loc["name"] == "Rooftop Annex"),
        }
        for e in updated["edges"]
    )

    stale_text = combine_entry_text(stale_lore.title, stale_lore.content, stale_lore.entity_tags)
    fresh_text = combine_entry_text(fresh_lore.title, fresh_lore.content, fresh_lore.entity_tags)
    assert stale_text in embed_calls
    assert fresh_text not in embed_calls

    # Verify DB rows for updated world have active fingerprint, fresh vector for stale lore,
    # cached blob for fresh lore, and ZERO vector rows for secret lore.
    conn = repo._connect()
    try:
        rows = conn.execute(
            "SELECT title, embedding_blob, embedding_fingerprint FROM vector_entries WHERE world_id = ?",
            (updated["id"],),
        ).fetchall()
    finally:
        conn.close()
    by_title = {r["title"]: r for r in rows}
    assert "Secret Trapdoor" not in by_title
    assert by_title["Stale Lore"]["embedding_fingerprint"] == active_fp
    assert np.allclose(np.frombuffer(by_title["Stale Lore"]["embedding_blob"], dtype=np.float32), fresh_vec)
    assert by_title["Fresh Lore"]["embedding_fingerprint"] == active_fp
    assert np.allclose(np.frombuffer(by_title["Fresh Lore"]["embedding_blob"], dtype=np.float32), cached_vec)


def test_security_ownership_lock_oracle_and_negative_validation_paths(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    """Verify cross-user 404 isolation, lock oracle protection, not_owner, active_leaf, and 400 validation."""
    client, repo, _ = api_env
    headers_a, user_a, _ = api_user_factory("alice_sec", role="user")
    headers_b, user_b, _ = api_user_factory("bob_sec", role="user")

    scenario = seed_minimal_scenario(repo, owner_id=user_a)
    camp = scenario.campaign

    # User B cannot preview or save User A's campaign, even while User A's turn lock is held
    assert client.get(f"/api/campaigns/{camp.id}/save-world-preview", headers=headers_b).status_code == 404

    lock = campaign_turn_gate.lock_for(camp.id)
    asyncio.run(lock.acquire())
    try:
        res_b = client.post(
            f"/api/campaigns/{camp.id}/save-world",
            json={"mode": "save_as", "name": "Stolen Copy"},
            headers=headers_b,
        )
        # Must NOT leak 409 lock status to unauthorized user
        assert res_b.status_code == 404
    finally:
        lock.release()

    # Non-existent campaign_id must 404 and must NOT allocate entries in campaign_turn_gate._locks
    missing_id = "camp_nonexistent_probe"
    assert missing_id not in campaign_turn_gate._locks
    res_missing = client.post(
        f"/api/campaigns/{missing_id}/save-world",
        json={"mode": "save_as", "name": "Probe"},
        headers=headers_b,
    )
    assert res_missing.status_code == 404
    assert missing_id not in campaign_turn_gate._locks

    # Campaign owned by User B whose world_id row is owned by User A triggers `not_owner`
    w_b = seed_world(repo, owner_id=user_b, name="User B Temp World")
    c_b = seed_character(repo, owner_id=user_b, world_id=w_b.id, name="B Char")
    camp_b_on_a_world = seed_campaign(
        repo,
        owner_id=user_b,
        world_id=w_b.id,
        character_id=c_b.id,
        name="Shared World Run",
    )
    conn = repo._connect()
    try:
        conn.execute("UPDATE worlds SET owner_id = ? WHERE id = ?", (user_a, w_b.id))
        conn.commit()
    finally:
        conn.close()
    prev_not_owner = client.get(
        f"/api/campaigns/{camp_b_on_a_world.id}/save-world-preview",
        headers=headers_b,
    )
    assert prev_not_owner.status_code == 200
    assert prev_not_owner.json()["can_update_existing"] is False
    assert prev_not_owner.json()["update_disabled_reason"] == "not_owner"
    res_not_owner_post = client.post(
        f"/api/campaigns/{camp_b_on_a_world.id}/save-world",
        json={"mode": "update_existing", "name": "Overwrite Other"},
        headers=headers_b,
    )
    assert res_not_owner_post.status_code == 400

    # Blank name rejected by Pydantic request schema (422)
    res_blank = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={"mode": "save_as", "name": "   "},
        headers=headers_a,
    )
    assert res_blank.status_code == 422

    # Disconnected secret room -> POST /save-world fails with 400 and scrubs unrevealed name when unlock_lore=False
    secret_world = seed_world(
        repo,
        owner_id=user_a,
        name="Disconnected Secret World",
        locations=[
            LocationNodeDraft(
                key="start",
                name="Public Lobby",
                summary="Start.",
                description="Start room.",
                environmental_tags=["lobby"],
                is_starting_location=True,
                is_hub=True,
            ),
            LocationNodeDraft(
                key="hidden",
                name="Secret Reactor Core",
                summary="Hidden.",
                description="Hidden room.",
                environmental_tags=["reactor"],
            ),
        ],
        edges=[],
    )
    c2 = seed_character(repo, owner_id=user_a, world_id=secret_world.id, name="Scout")
    camp_sec = seed_campaign(repo, owner_id=user_a, world_id=secret_world.id, character_id=c2.id)
    repo.update_campaign_world_settings(
        camp_sec.id, CampaignWorldSettings(unlock_lore=False), owner_id=user_a
    )
    res_disc_player = client.post(
        f"/api/campaigns/{camp_sec.id}/save-world",
        json={"mode": "save_as", "name": "Broken Copy"},
        headers=headers_a,
    )
    assert res_disc_player.status_code == 400
    assert "Secret Reactor Core" not in res_disc_player.json()["detail"]

    repo.update_campaign_world_settings(
        camp_sec.id, CampaignWorldSettings(unlock_lore=True), owner_id=user_a
    )
    res_disc_gm = client.post(
        f"/api/campaigns/{camp_sec.id}/save-world",
        json={"mode": "save_as", "name": "Broken Copy GM"},
        headers=headers_a,
    )
    assert res_disc_gm.status_code == 400
    assert "Secret Reactor Core" in res_disc_gm.json()["detail"]

    # Missing active_leaf_turn_id returns 400 cleanly (never 500)
    conn = repo._connect()
    try:
        conn.execute(
            "UPDATE campaigns SET active_leaf_turn_id = NULL WHERE id = ?",
            (camp.id,),
        )
        conn.commit()
    finally:
        conn.close()
    assert client.get(f"/api/campaigns/{camp.id}/save-world-preview", headers=headers_a).status_code == 400
    assert (
        client.post(
            f"/api/campaigns/{camp.id}/save-world",
            json={"mode": "save_as", "name": "No Turn"},
            headers=headers_a,
        ).status_code
        == 400
    )


def test_copy_suffixing_container_lore_artifact_tombstone_and_media_refcount(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    """Cover copy name numbering, depth-1 container lore, tombstoned artifact prop strip, clock fallback, and media survival."""
    client, repo, media_dir = api_env
    headers, user_id, _ = api_user_factory("carol_edges", role="admin")

    world, locs = seed_linear_world(
        repo,
        owner_id=user_id,
        names=("Gate", "Yard"),
        lore_nodes=[
            WorldLoreNodeDraft(
                title="Relic Key",
                category="artifact",
                content="Opens vault.",
                entity_tags=["relic"],
            )
        ],
    )
    art_id = next(ln.id for ln in world.lore_nodes if ln.category == "artifact")
    base_w = repo.get_world(world.id, base_only=True)
    world = repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=base_w.name,
            global_rules=base_w.global_rules,
            containers=[
                LocationContainer(
                    id="cont_d2",
                    world_id=world.id,
                    depth=2,
                    name="Outer District",
                    description="Depth 2 district.",
                    environmental_tags=["district"],
                ),
                LocationContainer(
                    id="cont_d1",
                    world_id=world.id,
                    parent_container_id="cont_d2",
                    depth=1,
                    name="Gatehouse",
                    description="Depth 1 guardhouse.",
                    environmental_tags=["stone"],
                ),
            ],
            locations=[
                locs[0].model_copy(
                    update={
                        "container_id": "cont_d1",
                        "props": [
                            LocationProp(
                                id="prop_relic",
                                name="Relic Key",
                                note="Hanging by the door.",
                                flags=["artifact", "permanent"],
                                lore_id=art_id,
                            )
                        ],
                    }
                ),
                locs[1],
            ],
            edges=base_w.edges,
            lore_nodes=base_w.lore_nodes,
        ),
        owner_id=user_id,
    )

    # Create a real media file + link on the source world
    img_dir = media_dir / "assets" / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    img_file = img_dir / "refcount.webp"
    img_file.write_bytes(b"RIFFKEEP")
    conn = repo._connect()
    try:
        conn.execute(
            """
            INSERT INTO media_assets (
                id, owner_id, entity_scope, media_type, role, filename, label, mime_type, byte_size, is_public, created_at
            )
            VALUES ('ma_ref_1', ?, 'world', 'image', 'world_scene', 'refcount.webp', 'Gate', 'image/webp', 8, 0, '2026-01-01T00:00:00Z')
            """,
            (user_id,),
        )
        conn.execute(
            """
            INSERT INTO world_media_links (world_id, media_id, sort_order, label_override, created_at)
            VALUES (?, 'ma_ref_1', 0, 'Gate Art', '2026-01-01T00:00:00Z')
            """,
            (world.id,),
        )
        conn.commit()
    finally:
        conn.close()

    char = seed_character(repo, owner_id=user_id, world_id=world.id, name="Nora")
    camp = seed_campaign(repo, owner_id=user_id, world_id=world.id, character_id=char.id)
    repo.update_campaign_world_settings(
        camp.id, CampaignWorldSettings(unlock_lore=True), owner_id=user_id
    )

    d1_cont = next(c for c in repo.get_world(world.id, base_only=True).containers if c.depth == 1)
    repo.update_campaign_container_lore(
        camp.id,
        d1_cont.id,
        [
            LocationLoreNodeDraft(
                title="Watch Roster",
                category="history",
                content="Rotated at midnight.",
                entity_tags=["watch"],
            )
        ],
        owner_id=user_id,
    )

    # Tombstone Relic Key and blank out world_timestamp to verify empty-timestamp clock fallback
    t0 = str(camp.active_leaf_turn_id)
    conn = repo._connect()
    try:
        conn.execute(
            "INSERT INTO campaign_lore_tombstones (campaign_id, turn_id, lore_id) VALUES (?, ?, ?)",
            (camp.id, t0, art_id),
        )
        conn.execute(
            "UPDATE world_state_snapshots SET world_timestamp = '   ' WHERE turn_id = ?",
            (t0,),
        )
        conn.commit()
    finally:
        conn.close()

    prev1 = client.get(f"/api/campaigns/{camp.id}/save-world-preview", headers=headers).json()
    assert prev1["suggested_copy_name"] == f"{world.name} (Campaign Copy)"

    # Save first copy with suggested name + use_current_clock=True (empty clock -> falls back to base)
    save1 = client.post(
        f"/api/campaigns/{camp.id}/save-world",
        json={
            "mode": "save_as",
            "name": prev1["suggested_copy_name"],
            "use_current_clock": True,
        },
        headers=headers,
    )
    assert save1.status_code == 200
    w_copy1 = save1.json()["world"]
    assert w_copy1["global_rules"]["starting_timestamp"] == "2094-11-14 23:15"

    # Level-1 container lore preserved; depth-2 container has no lore
    c1_saved = next(c for c in w_copy1["containers"] if c["depth"] == 1)
    c2_saved = next(c for c in w_copy1["containers"] if c["depth"] == 2)
    assert [ln["title"] for ln in c1_saved["lore_nodes"]] == ["Watch Roster"]
    assert c2_saved["lore_nodes"] == []

    # Tombstoned artifact strips `"artifact"` and clears `lore_id` on saved prop, keeping `"permanent"`
    saved_gate = next(loc for loc in w_copy1["locations"] if loc["name"] == "Gate")
    saved_relic_prop = next(p for p in saved_gate["props"] if p["name"] == "Relic Key")
    assert saved_relic_prop["lore_id"] is None
    assert "artifact" not in saved_relic_prop["flags"]
    assert "permanent" in saved_relic_prop["flags"]

    # Second preview suggests `... (Campaign Copy 2)`
    prev2 = client.get(f"/api/campaigns/{camp.id}/save-world-preview", headers=headers).json()
    assert prev2["suggested_copy_name"] == f"{world.name} (Campaign Copy 2)"

    # Delete campaign and soft-delete + prune original world: media file must survive via refcounted link on w_copy1
    repo.delete_campaign(camp.id, owner_id=user_id)
    repo.mark_world_pending_deletion(world.id, owner_id=user_id)
    pruned = repo.prune_pending_deletion_worlds()
    assert world.id in pruned
    assert img_file.exists()
    assert len(repo.get_world(w_copy1["id"], base_only=True).media) == 1
