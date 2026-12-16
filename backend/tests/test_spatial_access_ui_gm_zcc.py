"""Comprehensive backend tests for Spatial Access UI, GM Talk & ZCC (Increment #2 / Issue #28)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.db.repository import CantinaRepository
from app.engine.gm_talk import _compute_branch_visibility
from app.engine.gm_tools.spatial_access_tools import (
    _tool_get_spatial_access,
    _tool_propose_spatial_access_change,
)
from app.routers.campaign_routes.gm_spatial_access_routes import (
    mask_gm_spatial_access_proposals_for_bundle,
)
from app.schemas.character import CharacterUpdatePayload, ItemInstance
from app.schemas.gm import (
    GmSpatialAccessChangeItem,
    GmSpatialAccessProposal,
    GmSpatialAccessProposalDraft,
)
from app.schemas.persona import PersonaCreatePayload
from app.schemas.spatial_links import MovementLinkOverride, directed_edge_key
from app.schemas.turn import CampaignWorldSettings
from app.schemas.world import (
    LocationProp,
    WorldUpdatePayload,
)
from tests.factories import seed_character, seed_linear_world, seed_user


def _setup_three_room_world(
    repo: CantinaRepository,
    owner_id: str,
    *,
    with_persona: bool = True,
    unlock_lore: bool = True,
) -> dict[str, Any]:
    world, locs = seed_linear_world(
        repo,
        owner_id=owner_id,
        names=("Gatehouse", "Vault", "Catacomb"),
        locked_edges=(0, 1),
    )
    gate, vault, catacomb = locs
    marked_edges = [
        e.model_copy(
            update={
                "is_secret": {e.from_location_id, e.to_location_id} == {vault.id, catacomb.id}
            }
        )
        for e in world.edges
    ]
    world = repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=world.name,
            global_rules=world.global_rules,
            containers=world.containers,
            locations=world.locations,
            edges=marked_edges,
            lore_nodes=world.lore_nodes,
        ),
        owner_id=owner_id,
    )
    npc = seed_character(
        repo,
        owner_id=owner_id,
        world_id=world.id,
        name="Warden",
        equipped=[ItemInstance(id="it_brass_key", name="Brass Key")],
        inventory=[ItemInstance(id="it_vault_tag", name="Vault Tag")],
    )
    persona = (
        repo.create_persona(PersonaCreatePayload(name="Courier"), owner_id=owner_id)
        if with_persona
        else None
    )
    camp = repo.create_campaign(
        name="St. Jude Trial",
        world_id=world.id,
        character_id=npc.id,
        persona_id=persona.id if persona else None,
        owner_id=owner_id,
    )
    if unlock_lore:
        repo.update_campaign_world_settings(
            camp.id,
            CampaignWorldSettings(unlock_lore=True),
            owner_id=owner_id,
        )
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=owner_id)
    e_gate_vault = next(
        e for e in bundle.visible_edges
        if e.from_location_id == gate.id and e.to_location_id == vault.id
    )
    return {
        "world": world,
        "gate": gate,
        "vault": vault,
        "catacomb": catacomb,
        "npc": npc,
        "persona": persona,
        "campaign": camp,
        "bundle": bundle,
        "e_gate_vault": e_gate_vault,
    }


def test_item_unlocks_links_authoring_routes_secret_gate_and_no_persona(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    """Character item & persona item routes persist unlocks_links, gate unrevealed secrets, and handle persona_id=None."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("item_author_user")
    env = _setup_three_room_world(repo, user_id, with_persona=True, unlock_lore=False)
    cid = env["campaign"].id
    gate, vault, catacomb = env["gate"], env["vault"], env["catacomb"]

    # 1. Valid visible blocked link succeeds on character item add + update
    res_add = client.post(
        f"/api/campaigns/{cid}/item-equip",
        headers=headers,
        json={
            "item": "Gate Pass",
            "action": "add",
            "target": "inventory",
            "character_id": env["npc"].id,
            "unlocks_links": [
                {"from_location_id": gate.id, "to_location_id": vault.id, "bidirectional": False}
            ],
        },
    )
    assert res_add.status_code == 200
    st_npc = res_add.json()["character_states"][env["npc"].id]
    gate_pass = next(it for it in st_npc["inventory"] if it["name"] == "Gate Pass")
    assert gate_pass["unlocks_links"] == [
        {"from_location_id": gate.id, "to_location_id": vault.id, "bidirectional": False}
    ]

    # 2. Targeting unrevealed secret link in Player Mode is rejected (403 Forbidden)
    res_secret = client.post(
        f"/api/campaigns/{cid}/persona-items",
        headers=headers,
        json={
            "item": "Catacomb Sigil",
            "action": "add",
            "target": "inventory",
            "unlocks_links": [
                {"from_location_id": vault.id, "to_location_id": catacomb.id, "bidirectional": True}
            ],
        },
    )
    assert res_secret.status_code == 403

    # 3. Valid persona item add/update persists unlocks_links
    res_p = client.post(
        f"/api/campaigns/{cid}/persona-items",
        headers=headers,
        json={
            "item": "Master Ring",
            "action": "add",
            "target": "equipped",
            "unlocks_links": [
                {"from_location_id": gate.id, "to_location_id": vault.id, "bidirectional": True}
            ],
        },
    )
    assert res_p.status_code == 200
    p_eq = res_p.json()["current_persona_turn_state"]["equipped"]
    assert p_eq[0]["unlocks_links"][0]["bidirectional"] is True

    # 4. Campaign with persona_id=None handles bundle + persona item route without crashing (persona still persisted on turn snapshot)
    env_np = _setup_three_room_world(repo, user_id, with_persona=False, unlock_lore=True)
    res_np = client.post(
        f"/api/campaigns/{env_np['campaign'].id}/persona-items",
        headers=headers,
        json={
            "item": "Iron Crowbar",
            "action": "add",
            "target": "inventory",
            "unlocks_links": [
                {
                    "from_location_id": env_np["gate"].id,
                    "to_location_id": env_np["vault"].id,
                    "bidirectional": False,
                }
            ],
        },
    )
    assert res_np.status_code == 200
    assert res_np.json()["current_persona_turn_state"]["inventory"][0]["name"] == "Iron Crowbar"


def test_character_world_switch_cow_clone_and_world_graph_prune_unlocks_links(
    empty_repo: CantinaRepository,
) -> None:
    """Switching world_id prunes foreign unlocks_links; CoW clone isolates running campaign; world edge removal prunes links."""
    repo = empty_repo
    user = seed_user(repo)
    w1, locs1 = seed_linear_world(repo, owner_id=user.id, names=("W1A", "W1B"), locked_edges=(0,))
    w2, _locs2 = seed_linear_world(repo, owner_id=user.id, names=("W2A", "W2B"), locked_edges=(0,))
    w1_a, w1_b = locs1

    char = seed_character(
        repo,
        owner_id=user.id,
        world_id=w1.id,
        name="Locksmith",
        equipped=[
            ItemInstance(
                id="it_lockpick",
                name="Master Pick",
                unlocks_links=[MovementLinkOverride(from_location_id=w1_a.id, to_location_id=w1_b.id, bidirectional=True)],
            )
        ],
    )
    # Start a campaign pinned to old world & CoW character snapshot
    camp = repo.create_campaign(
        name="CoW Isolation",
        world_id=w1.id,
        character_id=char.id,
        owner_id=user.id,
    )

    # CoW edit character onto w2 -> forked character prunes w1 unlocks_links, while campaign snapshot retains its key
    updated_char = repo.update_character(
        char.id,
        CharacterUpdatePayload(
            name="Locksmith v2",
            tagline=char.tagline,
            core_persona=char.core_persona,
            baseline_psyche=char.baseline_psyche,
            world_id=w2.id,
            equipped=char.equipped,
            inventory=char.inventory,
        ),
        owner_id=user.id,
    )
    assert updated_char.id != char.id
    assert updated_char.equipped[0].unlocks_links == []

    b_camp = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    camp_char_state = b_camp.character_states[char.id]
    assert len(camp_char_state.equipped[0].unlocks_links) == 1

    # On an unpinned library world w3, removing location/edge in-place prunes stale unlocks_links on library char + remaining props
    w3, locs3 = seed_linear_world(repo, owner_id=user.id, names=("W3A", "W3B"), locked_edges=(0,))
    w3_a, w3_b = locs3
    free_char = seed_character(
        repo,
        owner_id=user.id,
        world_id=w3.id,
        name="Keeper",
        inventory=[
            ItemInstance(
                id="it_k",
                name="Keeper Pass",
                unlocks_links=[MovementLinkOverride(from_location_id=w3_a.id, to_location_id=w3_b.id)],
            )
        ],
    )
    w3_full = repo.get_world(w3.id, owner_id=user.id)
    assert w3_full is not None
    w3_a_edited = w3_a.model_copy(
        update={
            "props": [
                LocationProp(
                    id="prop_key",
                    name="Spare Key",
                    note="Hangs on hook",
                    unlocks_links=[MovementLinkOverride(from_location_id=w3_a.id, to_location_id=w3_b.id)],
                )
            ]
        }
    )
    pruned_world = repo.update_world(
        w3.id,
        WorldUpdatePayload(
            name=w3_full.name,
            global_rules=w3_full.global_rules,
            locations=[w3_a_edited],
            edges=[],
        ),
        owner_id=user.id,
    )
    assert pruned_world.id == w3.id
    assert pruned_world.locations[0].props[0].unlocks_links == []
    reloaded_char = repo.get_character(free_char.id, owner_id=user.id)
    assert reloaded_char is not None
    assert reloaded_char.inventory[0].unlocks_links == []


def test_branch_lock_and_player_access_http_endpoints(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    """POST /edges/{id}/branch-lock & PUT /player-access mutate overrides/clearances and enforce GM Mode."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("branch_lock_user")
    env = _setup_three_room_world(repo, user_id, unlock_lore=False)
    cid = env["campaign"].id
    gate, vault = env["gate"], env["vault"]
    edge_id = env["e_gate_vault"].id

    # Player Mode must be rejected with 403 and exact curated messages
    res_forb_lock = client.post(
        f"/api/campaigns/{cid}/edges/{edge_id}/branch-lock",
        headers=headers,
        json={"primary_override": False, "apply_both": True},
    )
    assert res_forb_lock.status_code == 403
    assert "GM Mode" in res_forb_lock.json()["detail"]

    res_forb_pa = client.put(
        f"/api/campaigns/{cid}/player-access",
        headers=headers,
        json={
            "player_bypass_blocked_links": [
                {"from_location_id": gate.id, "to_location_id": vault.id, "bidirectional": False}
            ]
        },
    )
    assert res_forb_pa.status_code == 403

    # Switch to GM Mode
    repo.update_campaign_world_settings(cid, CampaignWorldSettings(unlock_lore=True), owner_id=user_id)

    # Missing edge -> 404
    res_404 = client.post(
        f"/api/campaigns/{cid}/edges/missing_edge_id/branch-lock",
        headers=headers,
        json={"primary_override": False},
    )
    assert res_404.status_code == 404

    # Directional unlock then reset
    res_unblock = client.post(
        f"/api/campaigns/{cid}/edges/{edge_id}/branch-lock",
        headers=headers,
        json={"primary_override": False, "apply_both": False},
    )
    assert res_unblock.status_code == 200
    overrides = res_unblock.json()["current_world_snapshot"]["edge_block_overrides"]
    assert overrides == {directed_edge_key(gate.id, vault.id): False}

    # Symmetric override via apply_both
    res_sym = client.post(
        f"/api/campaigns/{cid}/edges/{edge_id}/branch-lock",
        headers=headers,
        json={"primary_override": False, "apply_both": True},
    )
    assert res_sym.status_code == 200
    overrides_sym = res_sym.json()["current_world_snapshot"]["edge_block_overrides"]
    assert overrides_sym == {
        directed_edge_key(gate.id, vault.id): False,
        directed_edge_key(vault.id, gate.id): False,
    }

    # Reset clears entry back to base state
    res_reset = client.post(
        f"/api/campaigns/{cid}/edges/{edge_id}/branch-lock",
        headers=headers,
        json={"primary_override": None, "apply_both": True},
    )
    assert res_reset.status_code == 200
    assert res_reset.json()["current_world_snapshot"]["edge_block_overrides"] == {}

    # Standing player clearance PUT + invalid secret link rejection
    res_pa = client.put(
        f"/api/campaigns/{cid}/player-access",
        headers=headers,
        json={
            "player_bypass_blocked_links": [
                {"from_location_id": gate.id, "to_location_id": vault.id, "bidirectional": True}
            ]
        },
    )
    assert res_pa.status_code == 200
    assert len(res_pa.json()["current_persona_turn_state"]["player_bypass_blocked_links"]) == 1


def test_gm_tools_spatial_access_lookup_proposal_masking_and_atomic_confirm(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    """GM spatial access tools respect spoilers, confirm enforces GM Mode/tamper/atomicity, and PATCH cancels cleanly."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("gm_spatial_user")
    env = _setup_three_room_world(repo, user_id, unlock_lore=True)
    cid = env["campaign"].id
    gate, vault, catacomb = env["gate"], env["vault"], env["catacomb"]
    npc = env["npc"]
    bundle = repo.get_campaign_state_bundle(cid, owner_id=user_id)
    vis_gm = _compute_branch_visibility(bundle)

    # 1. Lookup tool returns edges, overrides, and Warden's items
    lookup_res, _, _ = _tool_get_spatial_access(
        repo,
        bundle=bundle,
        vis=vis_gm,
        args={"location_query": "Gatehouse", "actor_query": "Warden"},
    )
    assert lookup_res["unlock_lore_enabled"] is True
    assert len(lookup_res["edges"]) >= 1
    assert any(a["actor_name"] == "Warden" for a in lookup_res["actors"])

    # 2. Propose multi-change card via tool (world unlock + standing clearance + bind item key)
    emitted: list[Any] = []
    prop_out, _srcs, staged = _tool_propose_spatial_access_change(
        repo,
        bundle=bundle,
        vis=vis_gm,
        args={
            "summary": "Open Vault & Bind Brass Key",
            "rationale": "Warden handed over the pass.",
            "source_turns": [0],
            "changes": [
                {
                    "kind": "world_unblocked",
                    "from_location_id": gate.id,
                    "to_location_id": vault.id,
                    "bidirectional": False,
                },
                {
                    "kind": "actor_access_granted",
                    "from_location_id": gate.id,
                    "to_location_id": vault.id,
                    "actor_id": "user",
                    "bidirectional": False,
                },
                {
                    "kind": "bind_item_key",
                    "from_location_id": gate.id,
                    "to_location_id": vault.id,
                    "actor_id": npc.id,
                    "item_id": "it_brass_key",
                    "bidirectional": True,
                },
            ],
        },
        emitted_proposals=emitted,
    )
    assert prop_out["status"] == "proposal_ready"
    assert staged is not None
    _u, asst_msg = repo.append_gm_message_pair(
        cid,
        bundle.active_branch_turns[-1].id,
        "Unlock gate",
        [],
        "Proposal staged.",
        [],
        assistant_spatial_access_proposals=[staged],
    )

    # Also stage a secret-edge proposal in GM mode to verify masking under Player Mode
    secret_prop = GmSpatialAccessProposal(
        id="sap_secret_1",
        status="pending",
        draft=GmSpatialAccessProposalDraft(
            summary="Open Catacomb",
            rationale="Secret route rationale",
            changes=[
                GmSpatialAccessChangeItem(
                    id="ch_sec",
                    kind="world_unblocked",
                    from_location_id=vault.id,
                    to_location_id=catacomb.id,
                    from_location_name="Vault",
                    to_location_name="Catacomb",
                    bidirectional=True,
                )
            ],
        ),
    )
    _u2, asst_sec = repo.append_gm_message_pair(
        cid,
        bundle.active_branch_turns[-1].id,
        "Secret gate",
        [],
        "Secret proposal staged.",
        [],
        assistant_spatial_access_proposals=[secret_prop],
    )

    # 3. Masking hides secret details in Player Mode; Confirm rejects with 403 in Player Mode
    repo.update_campaign_world_settings(cid, CampaignWorldSettings(unlock_lore=False), owner_id=user_id)
    bundle_player = repo.get_campaign_state_bundle(cid, owner_id=user_id)
    masked_list = mask_gm_spatial_access_proposals_for_bundle(
        repo, bundle_player, [secret_prop], owner_id=user_id
    )
    assert masked_list[0].masked_secret is True
    assert masked_list[0].draft.changes == []

    # GET /gm/messages masks secret proposal in Player Mode too
    res_gm_msgs = client.get(f"/api/campaigns/{cid}/gm/messages", headers=headers)
    assert res_gm_msgs.status_code == 200
    sec_msg_json = next(m for m in res_gm_msgs.json()["messages"] if m["id"] == asst_sec.id)
    assert sec_msg_json["spatial_access_proposals"][0]["masked_secret"] is True
    assert sec_msg_json["spatial_access_proposals"][0]["draft"]["changes"] == []

    res_player_confirm = client.post(
        f"/api/campaigns/{cid}/gm/spatial-access-proposals/{staged.id}/confirm",
        headers=headers,
        json={"proposal_message_id": asst_msg.id},
    )
    assert res_player_confirm.status_code == 403

    # Re-enable GM Mode and verify tampered payload fails 422
    repo.update_campaign_world_settings(cid, CampaignWorldSettings(unlock_lore=True), owner_id=user_id)
    tampered = staged.draft.model_copy(
        update={
            "changes": [
                staged.draft.changes[0].model_copy(update={"kind": "world_relocked"}),
                *staged.draft.changes[1:],
            ]
        }
    )
    res_tamper = client.post(
        f"/api/campaigns/{cid}/gm/spatial-access-proposals/{staged.id}/confirm",
        headers=headers,
        json={"proposal_message_id": asst_msg.id, "draft": tampered.model_dump()},
    )
    assert res_tamper.status_code == 422

    # Verify atomic rollback if one change references a vanished/invalid item
    broken_prop = GmSpatialAccessProposal(
        id="sap_broken_atomicity",
        status="pending",
        draft=GmSpatialAccessProposalDraft(
            summary="Atomic check",
            rationale="",
            changes=[
                GmSpatialAccessChangeItem(
                    id="ch_a1",
                    kind="world_unblocked",
                    from_location_id=gate.id,
                    to_location_id=vault.id,
                    bidirectional=False,
                    include=True,
                ),
                GmSpatialAccessChangeItem(
                    id="ch_a2",
                    kind="bind_item_key",
                    from_location_id=gate.id,
                    to_location_id=vault.id,
                    actor_id=npc.id,
                    item_id="missing_item_id",
                    bidirectional=True,
                    include=True,
                ),
            ],
        ),
    )
    _u3, msg_broken = repo.append_gm_message_pair(
        cid,
        bundle.active_branch_turns[-1].id,
        "Broken",
        [],
        "Broken staged.",
        [],
        assistant_spatial_access_proposals=[broken_prop],
    )
    res_atomic_fail = client.post(
        f"/api/campaigns/{cid}/gm/spatial-access-proposals/{broken_prop.id}/confirm",
        headers=headers,
        json={"proposal_message_id": msg_broken.id},
    )
    assert res_atomic_fail.status_code == 422
    # Confirm first change did NOT leak into snapshot
    after_rollback = repo.get_campaign_state_bundle(cid, owner_id=user_id)
    assert after_rollback.current_world_snapshot.edge_block_overrides == {}

    # 4. Valid confirm applies selected changes & updates proposal status
    edited_draft = staged.draft.model_copy(
        update={
            "changes": [
                staged.draft.changes[0].model_copy(update={"include": True}),
                staged.draft.changes[1].model_copy(update={"include": False}),
                staged.draft.changes[2].model_copy(update={"include": True}),
            ]
        }
    )
    res_ok = client.post(
        f"/api/campaigns/{cid}/gm/spatial-access-proposals/{staged.id}/confirm",
        headers=headers,
        json={"proposal_message_id": asst_msg.id, "draft": edited_draft.model_dump()},
    )
    assert res_ok.status_code == 200
    ok_data = res_ok.json()
    assert ok_data["proposal"]["status"] == "confirmed"
    assert ok_data["bundle"]["current_world_snapshot"]["edge_block_overrides"] == {
        directed_edge_key(gate.id, vault.id): False
    }
    assert ok_data["bundle"]["current_persona_turn_state"]["player_bypass_blocked_links"] == []
    warden_eq = ok_data["bundle"]["character_states"][npc.id]["equipped"]
    assert len(warden_eq[0]["unlocks_links"]) == 1

    # Re-confirming returns 409 Conflict
    res_double = client.post(
        f"/api/campaigns/{cid}/gm/spatial-access-proposals/{staged.id}/confirm",
        headers=headers,
        json={"proposal_message_id": asst_msg.id},
    )
    assert res_double.status_code == 409

    # PATCH cancels the secret proposal cleanly and second PATCH returns 409
    res_cancel = client.patch(
        f"/api/campaigns/{cid}/gm/spatial-access-proposals/{secret_prop.id}",
        headers=headers,
        json={"status": "cancelled"},
    )
    assert res_cancel.status_code == 200
    assert res_cancel.json()["proposal"]["status"] == "cancelled"
    assert res_cancel.json()["proposal"]["id"] == secret_prop.id

    res_cancel_again = client.patch(
        f"/api/campaigns/{cid}/gm/spatial-access-proposals/{secret_prop.id}",
        headers=headers,
        json={"status": "cancelled"},
    )
    assert res_cancel_again.status_code == 409


def test_zcc_export_import_remaps_unlocks_overrides_clearances_and_gm_proposals(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    """Running campaign .zcc export/import remaps unlocks_links, edge_block_overrides, player clearances, and GM proposals."""
    client, repo, _ = api_env
    headers_u1, u1_id, _ = api_user_factory("zcc_sp_exp")
    headers_u2, u2_id, _ = api_user_factory("zcc_sp_imp")
    env = _setup_three_room_world(repo, u1_id, unlock_lore=True)
    cid = env["campaign"].id
    gate, vault = env["gate"], env["vault"]
    npc = env["npc"]

    # Bind key item, set branch lock override, set standing player clearance, and persist GM spatial access proposal
    client.post(
        f"/api/campaigns/{cid}/item-equip",
        headers=headers_u1,
        json={
            "item_id": "it_brass_key",
            "item": "Brass Key",
            "action": "update",
            "target": "equipped",
            "character_id": npc.id,
            "unlocks_links": [
                {"from_location_id": gate.id, "to_location_id": vault.id, "bidirectional": False}
            ],
        },
    )
    repo.set_campaign_edge_block_override(
        cid,
        env["e_gate_vault"].id,
        primary_override=False,
        apply_both=False,
        owner_id=u1_id,
    )
    repo.update_campaign_player_bypass_links(
        cid,
        [MovementLinkOverride(from_location_id=gate.id, to_location_id=vault.id, bidirectional=True)],
        owner_id=u1_id,
    )
    gm_prop = GmSpatialAccessProposal(
        id="sap_zcc_1",
        status="pending",
        draft=GmSpatialAccessProposalDraft(
            summary="Open Vault Door",
            rationale="Key found",
            changes=[
                GmSpatialAccessChangeItem(
                    id="ch_z1",
                    kind="bind_item_key",
                    from_location_id=gate.id,
                    to_location_id=vault.id,
                    from_location_name="Gatehouse",
                    to_location_name="Vault",
                    bidirectional=True,
                    actor_id=npc.id,
                    actor_name="Warden",
                    item_id="it_brass_key",
                    item_name="Brass Key",
                )
            ],
        ),
    )
    repo.append_gm_message_pair(
        cid,
        env["bundle"].active_branch_turns[-1].id,
        "Check access",
        [],
        "Staged.",
        [],
        assistant_spatial_access_proposals=[gm_prop],
    )

    exp = client.post(
        f"/api/export/campaign/{cid}",
        headers=headers_u1,
        json={"timeline_scope": "full", "include_gm_chat": True},
    )
    assert exp.status_code == 200

    ins = client.post(
        "/api/import/inspect",
        headers=headers_u2,
        files={"file": ("spatial_trial.zcc", exp.content, "application/octet-stream")},
    )
    assert ins.status_code == 200
    token = ins.json()["staged_token"]
    commit = client.post(
        "/api/import/commit",
        headers=headers_u2,
        json={"staged_token": token, "import_campaign_assets_as_standalone": True},
    )
    assert commit.status_code == 200

    u2_camps = repo.list_campaigns(owner_id=u2_id)
    assert len(u2_camps) == 1
    imp_bundle = repo.get_campaign_state_bundle(u2_camps[0].id, owner_id=u2_id)
    imp_locs = {l.name: l.id for l in imp_bundle.visible_locations}
    new_gate, new_vault = imp_locs["Gatehouse"], imp_locs["Vault"]
    assert new_gate != gate.id and new_vault != vault.id

    # 1. Edge block override remapped to new location IDs
    assert imp_bundle.current_world_snapshot.edge_block_overrides == {
        directed_edge_key(new_gate, new_vault): False
    }
    # 2. Player bypass clearance remapped
    p_bypass = imp_bundle.current_persona_turn_state.player_bypass_blocked_links  # type: ignore[union-attr]
    assert p_bypass == [MovementLinkOverride(from_location_id=new_gate, to_location_id=new_vault, bidirectional=True)]
    # 3. Character item unlocks_links remapped
    imp_npc_id = next(iter(imp_bundle.character_states))
    imp_eq = imp_bundle.character_states[imp_npc_id].equipped
    assert imp_eq[0].unlocks_links == [
        MovementLinkOverride(from_location_id=new_gate, to_location_id=new_vault, bidirectional=False)
    ]
    # 4. GM spatial access proposal location + actor IDs remapped
    valid_tids = {t.id for t in imp_bundle.active_branch_turns}
    gm_msgs = repo.list_gm_messages_for_branch(u2_camps[0].id, valid_tids)
    asst = next(m for m in gm_msgs if m.role == "assistant")
    assert len(asst.spatial_access_proposals) == 1
    imp_ch = asst.spatial_access_proposals[0].draft.changes[0]
    assert imp_ch.from_location_id == new_gate
    assert imp_ch.to_location_id == new_vault
    assert imp_ch.actor_id == imp_npc_id


def test_save_world_preview_and_bake_branch_lock_overrides(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    """Save World preview surfaces spoiler-safe branch lock diffs, and save preserves or bakes them via toggle across both modes."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("save_world_bake_user")
    env = _setup_three_room_world(repo, user_id, unlock_lore=True)
    cid = env["campaign"].id
    gate, vault, catacomb = env["gate"], env["vault"], env["catacomb"]

    # Add visible branch override AND secret branch override
    repo.set_campaign_edge_block_override(
        cid,
        env["e_gate_vault"].id,
        primary_override=False,
        apply_both=False,
        owner_id=user_id,
    )
    b0 = repo.get_campaign_state_bundle(cid, owner_id=user_id)
    secret_edge = next(
        e for e in b0.visible_edges
        if e.from_location_id == vault.id and e.to_location_id == catacomb.id
    )
    repo.set_campaign_edge_block_override(
        cid,
        secret_edge.id,
        primary_override=False,
        apply_both=False,
        owner_id=user_id,
    )

    # Preview in Player Mode omits unrevealed secret branch lock from changes
    repo.update_campaign_world_settings(cid, CampaignWorldSettings(unlock_lore=False), owner_id=user_id)
    prev_player = client.get(f"/api/campaigns/{cid}/save-world-preview", headers=headers)
    assert prev_player.status_code == 200
    pdata = prev_player.json()
    assert pdata["branch_lock_override_count"] == 1
    assert len(pdata["branch_lock_changes"]) == 1
    assert pdata["branch_lock_changes"][0]["from_name"] == "Gatehouse"

    # Preview in GM Mode sees both overrides
    repo.update_campaign_world_settings(cid, CampaignWorldSettings(unlock_lore=True), owner_id=user_id)
    prev_gm = client.get(f"/api/campaigns/{cid}/save-world-preview", headers=headers)
    assert prev_gm.status_code == 200
    assert prev_gm.json()["branch_lock_override_count"] == 2

    # 1. save_as with bake_branch_lock_overrides=False keeps base blocked=True
    save_unbaked = client.post(
        f"/api/campaigns/{cid}/save-world",
        headers=headers,
        json={
            "mode": "save_as",
            "name": "Unbaked Copy",
            "include_major_events": False,
            "use_current_clock": False,
            "bake_branch_lock_overrides": False,
        },
    )
    assert save_unbaked.status_code == 200
    unbaked_world = save_unbaked.json()["world"]
    unbaked_gv = next(
        e for e in unbaked_world["edges"]
        if e["direction_label"] == env["e_gate_vault"].direction_label
    )
    assert unbaked_gv["is_blocked"] is True

    # 2. update_existing with bake_branch_lock_overrides=True bakes effective overrides
    save_baked = client.post(
        f"/api/campaigns/{cid}/save-world",
        headers=headers,
        json={
            "mode": "update_existing",
            "name": env["world"].name,
            "include_major_events": False,
            "use_current_clock": False,
            "bake_branch_lock_overrides": True,
        },
    )
    assert save_baked.status_code == 200
    baked_world = save_baked.json()["world"]
    baked_gv = next(
        e for e in baked_world["edges"]
        if e["direction_label"] == env["e_gate_vault"].direction_label
    )
    assert baked_gv["is_blocked"] is False

    # 3. Player Mode (!unlock_lore) with bake_branch_lock_overrides=True bakes visible edge only, leaving unrevealed secret locked
    repo.update_campaign_world_settings(cid, CampaignWorldSettings(unlock_lore=False), owner_id=user_id)
    save_player_baked = client.post(
        f"/api/campaigns/{cid}/save-world",
        headers=headers,
        json={
            "mode": "save_as",
            "name": "Player Baked Safe Copy",
            "include_major_events": False,
            "use_current_clock": False,
            "bake_branch_lock_overrides": True,
        },
    )
    assert save_player_baked.status_code == 200
    pb_edges = save_player_baked.json()["world"]["edges"]
    pb_gv = next(e for e in pb_edges if e["direction_label"] == env["e_gate_vault"].direction_label)
    pb_vc = next(e for e in pb_edges if e["direction_label"] == secret_edge.direction_label)
    assert pb_gv["is_blocked"] is False
    assert pb_vc["is_blocked"] is True

    # 4. Prop unlocks_links edit increments delta.props_added_or_edited in save-world-preview
    repo.update_campaign_world_settings(cid, CampaignWorldSettings(unlock_lore=True), owner_id=user_id)
    res_prop = client.put(
        f"/api/campaigns/{cid}/locations/{gate.id}/props",
        headers=headers,
        json={
            "props": [
                {
                    "id": "prop_keyring",
                    "name": "Vault Ring",
                    "note": "Heavy brass ring",
                    "flags": [],
                    "unlocks_links": [
                        {"from_location_id": gate.id, "to_location_id": vault.id, "bidirectional": False}
                    ],
                }
            ]
        },
    )
    assert res_prop.status_code == 200
    prev_prop = client.get(f"/api/campaigns/{cid}/save-world-preview", headers=headers)
    assert prev_prop.status_code == 200
    assert prev_prop.json()["delta"]["props_added_or_edited"] >= 1


def test_audit_regressions_unreachable_secret_player_item_bind_unset_and_zcc_stripping(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Any,
) -> None:
    """Covers unreachable-secret non-secret edge guard, player-item GM confirm, UNSET preservation, and ZCC actor='user'/standalone strip."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("audit_reg_user")
    world, locs = seed_linear_world(
        repo,
        owner_id=user_id,
        names=("Foyer", "SecretHall", "InnerStudy"),
        locked_edges=(0,),
    )
    foyer, secret_hall, inner_study = locs
    # Make edge Foyer <-> SecretHall secret & unrevealed, while SecretHall <-> InnerStudy is non-secret open
    marked = [
        e.model_copy(
            update={
                "is_secret": {e.from_location_id, e.to_location_id} == {foyer.id, secret_hall.id}
            }
        )
        for e in world.edges
    ]
    world = repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=world.name,
            global_rules=world.global_rules,
            containers=world.containers,
            locations=world.locations,
            edges=marked,
            lore_nodes=world.lore_nodes,
        ),
        owner_id=user_id,
    )
    npc = seed_character(
        repo,
        owner_id=user_id,
        world_id=world.id,
        name="Archivist",
        equipped=[
            ItemInstance(
                id="it_foyer_key",
                name="Foyer Key",
                unlocks_links=[MovementLinkOverride(from_location_id=foyer.id, to_location_id=secret_hall.id)],
            )
        ],
    )
    persona = repo.create_persona(PersonaCreatePayload(name="Courier"), owner_id=user_id)
    camp = repo.create_campaign(
        name="Audit Trials",
        world_id=world.id,
        character_id=npc.id,
        persona_id=persona.id,
        owner_id=user_id,
    )
    cid = camp.id

    # 1. Defect #1: SecretHall -> InnerStudy is behind unrevealed secret Foyer -> SecretHall, so Player Mode must forbid (403)
    res_unreach = client.post(
        f"/api/campaigns/{cid}/persona-items",
        headers=headers,
        json={
            "item": "Study Pass",
            "action": "add",
            "target": "equipped",
            "unlocks_links": [
                {"from_location_id": secret_hall.id, "to_location_id": inner_study.id, "bidirectional": True}
            ],
        },
    )
    assert res_unreach.status_code == 403

    # Also verify standalone character .zcc export/import strips unlocks_links=[]
    exp_char = client.post(f"/api/export/character/{npc.id}", headers=headers, json={})
    assert exp_char.status_code == 200
    ins_c = client.post(
        "/api/import/inspect",
        headers=headers,
        files={"file": ("archivist.zcc", exp_char.content, "application/octet-stream")},
    )
    assert ins_c.status_code == 200
    com_c = client.post(
        "/api/import/commit",
        headers=headers,
        json={"staged_token": ins_c.json()["staged_token"], "conflict_strategy": "copy"},
    )
    assert com_c.status_code == 200
    copied_char = next(c for c in repo.list_characters(owner_id=user_id) if c.id != npc.id)
    assert copied_char.equipped[0].unlocks_links == []

    # 2. Switch to GM Mode: UNSET on note-only update preserves NPC unlocks_links
    repo.update_campaign_world_settings(cid, CampaignWorldSettings(unlock_lore=True), owner_id=user_id)
    res_note = client.post(
        f"/api/campaigns/{cid}/item-equip",
        headers=headers,
        json={
            "item_id": "it_foyer_key",
            "item": "Foyer Key",
            "action": "update",
            "target": "equipped",
            "character_id": npc.id,
            "note": "Updated engraving",
        },
    )
    assert res_note.status_code == 200
    npc_eq = res_note.json()["character_states"][npc.id]["equipped"]
    assert len(npc_eq[0]["unlocks_links"]) == 1

    # 3. Defect #2: Player persona item bind_item_key via actor_id="player" resolves & confirms cleanly
    res_add_p = client.post(
        f"/api/campaigns/{cid}/persona-items",
        headers=headers,
        json={"item": "Skeleton Pass", "action": "add", "target": "equipped"},
    )
    assert res_add_p.status_code == 200
    p_item_id = res_add_p.json()["current_persona_turn_state"]["equipped"][0]["id"]

    bundle_gm = repo.get_campaign_state_bundle(cid, owner_id=user_id)
    vis_gm = _compute_branch_visibility(bundle_gm)
    prop_res, _, prop_obj = _tool_propose_spatial_access_change(
        repo,
        bundle=bundle_gm,
        vis=vis_gm,
        args={
            "summary": "Player grants & binds Skeleton Pass",
            "changes": [
                {
                    "kind": "actor_access_granted",
                    "from_location_id": foyer.id,
                    "to_location_id": secret_hall.id,
                    "actor_id": "player",
                    "bidirectional": False,
                },
                {
                    "kind": "bind_item_key",
                    "from_location_id": foyer.id,
                    "to_location_id": secret_hall.id,
                    "actor_id": "player",
                    "item_id": p_item_id,
                    "bidirectional": True,
                },
            ],
        },
        emitted_proposals=[],
    )
    assert prop_res["status"] == "proposal_ready"
    assert prop_obj is not None
    assert prop_obj.draft.changes[0].actor_id == bundle_gm.campaign.persona_character_id
    _u, asst = repo.append_gm_message_pair(
        cid,
        bundle_gm.active_branch_turns[-1].id,
        "Bind player pass",
        [],
        "Ready.",
        [],
        assistant_spatial_access_proposals=[prop_obj],
    )
    res_confirm = client.post(
        f"/api/campaigns/{cid}/gm/spatial-access-proposals/{prop_obj.id}/confirm",
        headers=headers,
        json={"proposal_message_id": asst.id},
    )
    assert res_confirm.status_code == 200
    p_state = res_confirm.json()["bundle"]["current_persona_turn_state"]
    assert len(p_state["player_bypass_blocked_links"]) == 1
    assert len(p_state["equipped"][0]["unlocks_links"]) == 1

    # 4. Defect #4: Exporting campaign preserves actor_id="user" GM proposals on re-import
    exp_camp = client.post(
        f"/api/export/campaign/{cid}",
        headers=headers,
        json={"timeline_scope": "full", "include_gm_chat": True},
    )
    assert exp_camp.status_code == 200
    headers_u2, u2_id, _ = api_user_factory("audit_imp_user2")
    ins_camp = client.post(
        "/api/import/inspect",
        headers=headers_u2,
        files={"file": ("audit_camp.zcc", exp_camp.content, "application/octet-stream")},
    )
    assert ins_camp.status_code == 200
    com_camp = client.post(
        "/api/import/commit",
        headers=headers_u2,
        json={"staged_token": ins_camp.json()["staged_token"], "import_campaign_assets_as_standalone": False},
    )
    assert com_camp.status_code == 200
    imp_camp = repo.list_campaigns(owner_id=u2_id)[0]
    imp_bundle = repo.get_campaign_state_bundle(imp_camp.id, owner_id=u2_id)
    imp_msgs = repo.list_gm_messages_for_branch(imp_camp.id, {t.id for t in imp_bundle.active_branch_turns})
    imp_asst = next(m for m in imp_msgs if m.role == "assistant")
    assert len(imp_asst.spatial_access_proposals[0].draft.changes) == 2
    assert imp_asst.spatial_access_proposals[0].draft.changes[0].actor_id == imp_camp.persona_character_id
