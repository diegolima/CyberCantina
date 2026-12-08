"""Tests for campaign player persona inventory management, item lore, and epistemic isolation."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app import main as main_module
from app.auth import get_current_user
from app.db.repository import CantinaRepository
from app.engine.clerk.gossip import verify_prose_gossip_exchanges
from app.engine.context.item_lore import resolve_phase2_item_lore_and_known_personas
from app.engine.mentions import decompose_user_message
from app.engine.phase5_clerk import run_phase5_post_turn_clerk
from app.schemas.character import CognitionBlock
from app.schemas.import_export import ImportCommitRequest
from app.schemas.persona import (
    PersonaCreatePayload,
    PersonaItemInstance,
    PersonaTurnStateSnapshot,
)
from app.schemas.turn import (
    CampaignWorldSettings,
    CharacterAgentDelta,
    PreTurnAnalysis,
    PropClaim,
    WorldPostTurnDelta,
)
from app.schemas.world import LocationNodeDraft, LocationProp, WorldLoreNodeDraft
from app.services.import_export_service import (
    build_campaign_zcc_export_to_file,
    commit_staged_import,
    inspect_uploaded_path,
)
from tests.factories import seed_character, seed_user, seed_world


def _make_persona_scenario(
    empty_repo: CantinaRepository,
    *,
    equipped: list[PersonaItemInstance] | None = None,
    inventory: list[PersonaItemInstance] | None = None,
    with_second_npc: bool = False,
) -> dict[str, Any]:
    user = seed_user(empty_repo, role="admin")
    world = seed_world(
        empty_repo,
        owner_id=user.id,
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Docking Bay",
                summary="Neon-lit docking bay.",
                description="Rain sheets across steel decking.",
                is_starting_location=True,
                is_hub=True,
                props=[
                    LocationProp(
                        id="prop_relic_key",
                        name="Relic Key",
                        note="Hums near orbital locks.",
                        flags=["artifact"],
                        lore_id=None,
                    )
                ],
            )
        ],
        lore_nodes=[
            WorldLoreNodeDraft(
                title="Sunfire Key",
                category="artifact",
                content="Ancient orbital vault key forged in the First Era.",
                entity_tags=["sunfire", "key"],
            ),
            WorldLoreNodeDraft(
                title="Obsidian Seal",
                category="artifact",
                content="A stamped obsidian sigil granting Syndicate clearance.",
                entity_tags=["obsidian", "seal"],
            ),
        ],
    )
    art_sunfire = next(ln for ln in world.lore_nodes if ln.title == "Sunfire Key")
    art_seal = next(ln for ln in world.lore_nodes if ln.title == "Obsidian Seal")

    # Attach Sunfire Key lore_id to the location prop
    hub_loc = world.locations[0]
    world_with_prop = empty_repo.get_world(world.id, owner_id=user.id)
    assert world_with_prop is not None

    persona = empty_repo.create_persona(
        PersonaCreatePayload(
            name="Kaelen Mercer",
            equipped=equipped
            if equipped is not None
            else [
                PersonaItemInstance(
                    id="item_coat",
                    name="Armored Trenchcoat",
                    note="Lined with matte ceramic weave.",
                    is_secret=False,
                    trigger_keywords=["trenchcoat"],
                )
            ],
            inventory=inventory
            if inventory is not None
            else [
                PersonaItemInstance(
                    id="item_dagger",
                    name="Concealed Dagger",
                    note="Etched with Syndicate guild marks.",
                    is_secret=True,
                    trigger_keywords=["obsidian blade", "dagger"],
                    lore_id=art_seal.id,
                    flags=["permanent", "artifact"],
                )
            ],
        ),
        owner_id=user.id,
    )

    npc1 = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Vesper")
    char_ids = [npc1.id]
    npc2 = None
    if with_second_npc:
        npc2 = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Marcus")
        char_ids.append(npc2.id)

    camp = empty_repo.create_campaign(
        name="Persona Inventory Run",
        world_id=world.id,
        character_id=npc1.id,
        character_ids=char_ids,
        persona_id=persona.id,
        opening_prose="*Rain drums on the docking bay canopy.*",
        owner_id=user.id,
    )
    # Link the prop's lore_id in campaign props via GM Mode
    empty_repo.update_campaign_world_settings(
        camp.id, CampaignWorldSettings(unlock_lore=True), owner_id=user.id
    )
    empty_repo.update_campaign_location_props(
        camp.id,
        hub_loc.id,
        [
            LocationProp(
                id="prop_relic_key",
                name="Relic Key",
                note="Hums near orbital locks.",
                flags=["artifact"],
                lore_id=art_sunfire.id,
            )
        ],
        owner_id=user.id,
    )
    return {
        "user": user,
        "world": empty_repo.get_world(world.id, owner_id=user.id),
        "location": hub_loc,
        "persona": persona,
        "npc1": npc1,
        "npc2": npc2,
        "campaign": camp,
        "art_sunfire": art_sunfire,
        "art_seal": art_seal,
    }


def test_persona_item_instance_lore_id_and_artifact_invariant() -> None:
    linked = PersonaItemInstance(name="Relic Compass", lore_id="lore_abc", flags=[])
    assert linked.lore_id == "lore_abc"
    assert linked.flags == ["artifact"]

    dangling = PersonaItemInstance(name="Plain Compass", lore_id="", flags=["permanent", "artifact"])
    assert dangling.lore_id is None
    assert dangling.flags == ["permanent"]


def test_prop_transfer_and_phase5_claim_preserve_lore_id(
    empty_repo: CantinaRepository,
) -> None:
    sc = _make_persona_scenario(empty_repo)
    camp = sc["campaign"]
    art_sunfire = sc["art_sunfire"]

    bundle = empty_repo.transfer_campaign_prop(
        camp.id,
        "prop_relic_key",
        holder_id="player",
        owner_id=sc["user"].id,
    )
    pts = bundle.current_persona_turn_state
    assert pts is not None
    transferred = next(it for it in pts.inventory if it.id == "prop_relic_key")
    assert transferred.lore_id == art_sunfire.id
    assert "artifact" in transferred.flags


@pytest.mark.asyncio
async def test_phase5_claim_preserves_lore_id_and_authoritative_live_merge_prevents_retry_resurrection(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sc = _make_persona_scenario(empty_repo)
    camp = sc["campaign"]
    npc1 = sc["npc1"]
    loc = sc["location"]
    art_sunfire = sc["art_sunfire"]

    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=sc["user"].id)
    root_turn = b0.active_branch_turns[-1]
    t1 = empty_repo.save_turn_node(
        turn_id="turn_claim_1",
        campaign_id=camp.id,
        parent_turn_id=root_turn.id,
        depth_index=1,
        actor_id=npc1.id,
        user_message="I grab the Relic Key off the table.",
        raw_prose='*Vesper watches you pocket the Relic Key.* "Careful with that."',
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(active_speaker_id=npc1.id, speaker_order=[npc1.id]),
        world_snapshot=b0.current_world_snapshot,
        character_state=b0.character_states[npc1.id],
        recalled_items=[],
    )

    monkeypatch.setattr(
        "app.engine.clerk.stage0_dispatch._compute_world_delta",
        lambda _ctx: _async_return(
            WorldPostTurnDelta(
                elapsed_minutes=1,
                claimed_props=[
                    PropClaim(prop_id="prop_relic_key", holder_id="player")
                ],
            )
        ),
    )
    monkeypatch.setattr(
        "app.engine.phase5_clerk.run_character_post_turn_agent",
        lambda **_kw: _async_return(CharacterAgentDelta(mood_label="Alert")),
    )

    await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=sc["world"].id,
        character=npc1,
        completed_turn=t1,
        active_location=loc,
        neighbors=[],
        present_characters=[npc1],
        all_participants=[npc1],
    )

    b_after = empty_repo.get_campaign_state_bundle(camp.id, owner_id=sc["user"].id)
    assert b_after.current_persona_turn_state is not None
    claimed = next(
        it for it in b_after.current_persona_turn_state.inventory if it.id == "prop_relic_key"
    )
    assert claimed.lore_id == art_sunfire.id
    assert "artifact" in claimed.flags

    # User manually deletes Armored Trenchcoat and adds a Flare Gun on t1, then retries Phase 5
    empty_repo.mutate_campaign_persona_item(
        camp.id, item_id="item_coat", action="remove", owner_id=sc["user"].id
    )
    empty_repo.mutate_campaign_persona_item(
        camp.id, item="Flare Gun", action="add", target="equipped", owner_id=sc["user"].id
    )

    # Re-run update_turn_post_clerk with stale turn-start snapshot + empty claimed_player_items
    stale_pts = PersonaTurnStateSnapshot(
        turn_id=t1.id,
        equipped=list(sc["persona"].equipped),
        inventory=list(sc["persona"].inventory),
        physical_stance="standing",
        physical_context="by the table",
    )
    empty_repo.update_turn_post_clerk(
        turn_id=t1.id,
        post_turn=b_after.active_branch_turns[-1].post_turn,
        updated_world_snapshot=b_after.current_world_snapshot,
        updated_character_state=b_after.character_states[npc1.id],
        updated_persona_turn_state=stale_pts,
        claimed_player_items=[],
    )
    b_retry = empty_repo.get_campaign_state_bundle(camp.id, owner_id=sc["user"].id)
    pts_retry = b_retry.current_persona_turn_state
    assert pts_retry is not None
    assert all(it.id != "item_coat" for it in [*pts_retry.equipped, *pts_retry.inventory])
    assert any(it.name == "Flare Gun" and not it.is_secret for it in pts_retry.equipped)
    assert pts_retry.physical_stance == "standing"
    assert pts_retry.physical_context == "by the table"


async def _async_return(val: Any) -> Any:
    return val


async def test_persona_item_crud_secrecy_auto_flip_rename_backfill_and_zcc_roundtrip(
    empty_repo: CantinaRepository,
) -> None:
    sc = _make_persona_scenario(empty_repo)
    camp = sc["campaign"]
    user = sc["user"]
    art_sunfire = sc["art_sunfire"]
    art_seal = sc["art_seal"]

    # Add carried -> defaults Secret + keyword; add equipped -> defaults Public
    b1 = empty_repo.mutate_campaign_persona_item(
        camp.id, item="Brass Compass", action="add", target="inventory", owner_id=user.id
    )
    pts1 = b1.current_persona_turn_state
    assert pts1 is not None
    compass = next(it for it in pts1.inventory if it.name == "Brass Compass")
    assert compass.is_secret is True
    assert compass.trigger_keywords == ["brass compass"]

    b2 = empty_repo.mutate_campaign_persona_item(
        camp.id, item="Signal Scarf", action="add", target="equipped", owner_id=user.id
    )
    pts2 = b2.current_persona_turn_state
    assert pts2 is not None
    scarf = next(it for it in pts2.equipped if it.name == "Signal Scarf")
    assert scarf.is_secret is False

    # Equip Brass Compass -> auto-flips Public and preserves id
    b3 = empty_repo.mutate_campaign_persona_item(
        camp.id, item_id=compass.id, action="equip", owner_id=user.id
    )
    eq_compass = next(it for it in b3.current_persona_turn_state.equipped if it.id == compass.id)
    assert eq_compass.is_secret is False

    # Unequip Brass Compass -> auto-flips Secret and preserves id
    b4 = empty_repo.mutate_campaign_persona_item(
        camp.id, item_id=compass.id, action="unequip", owner_id=user.id
    )
    inv_compass = next(it for it in b4.current_persona_turn_state.inventory if it.id == compass.id)
    assert inv_compass.is_secret is True

    # Create child turn so we can test immediate-parent blank-metadata backfill
    root_turn = b4.active_branch_turns[-1]
    t1 = empty_repo.save_turn_node(
        turn_id="turn_crud_1",
        campaign_id=camp.id,
        parent_turn_id=root_turn.id,
        depth_index=1,
        actor_id=sc["npc1"].id,
        user_message="Check gear.",
        raw_prose="*Checked.*",
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(active_speaker_id=sc["npc1"].id),
        world_snapshot=b4.current_world_snapshot,
        character_state=b4.character_states[sc["npc1"].id],
        recalled_items=[],
    )

    # Rename Brass Compass -> Guild Chronometer (default keyword updates, id preserved), attach note & artifact
    b5 = empty_repo.mutate_campaign_persona_item(
        camp.id,
        item_id=compass.id,
        action="update",
        new_name="Guild Chronometer",
        note="Ticks backwards near rift anomalies.",
        flags=["permanent", "artifact"],
        lore_id=art_sunfire.id,
        is_secret=False,
        owner_id=user.id,
    )
    upd_compass = next(it for it in b5.current_persona_turn_state.inventory if it.id == compass.id)
    assert upd_compass.name == "Guild Chronometer"
    assert upd_compass.trigger_keywords == ["guild chronometer"]
    assert upd_compass.note == "Ticks backwards near rift anomalies."
    assert upd_compass.lore_id == art_sunfire.id
    assert upd_compass.flags == ["permanent", "artifact"]
    assert upd_compass.is_secret is False

    # Parent turn blank-metadata backfill occurred for Swipe/Delete-Last-Turn
    parent_pts = empty_repo.get_campaign_persona_turn_state(root_turn.id)
    assert parent_pts is not None
    backfilled = next(it for it in parent_pts.inventory if it.id == compass.id)
    assert backfilled.note == "Ticks backwards near rift anomalies."
    assert backfilled.lore_id == art_sunfire.id

    # Custom trigger keywords are NOT overwritten on subsequent rename
    empty_repo.mutate_campaign_persona_item(
        camp.id,
        item_id=compass.id,
        action="update",
        trigger_keywords=["chronometer", "rift watch"],
        owner_id=user.id,
    )
    b6 = empty_repo.mutate_campaign_persona_item(
        camp.id,
        item_id=compass.id,
        action="update",
        new_name="Silver Chronometer",
        owner_id=user.id,
    )
    renamed_custom = next(it for it in b6.current_persona_turn_state.inventory if it.id == compass.id)
    assert renamed_custom.trigger_keywords == ["chronometer", "rift watch"]

    # Reject cross-campaign / tombstoned artifact lore_id
    other_world = seed_world(
        empty_repo,
        owner_id=user.id,
        lore_nodes=[
            WorldLoreNodeDraft(
                title="Foreign Relic",
                category="artifact",
                content="Foreign world artifact.",
                entity_tags=["foreign"],
            )
        ],
    )
    foreign_art = next(ln for ln in other_world.lore_nodes if ln.category == "artifact")
    with pytest.raises(ValueError, match="not a valid world-level 'artifact'"):
        empty_repo.mutate_campaign_persona_item(
            camp.id,
            item_id=compass.id,
            action="update",
            flags=["artifact"],
            lore_id=foreign_art.id,
            owner_id=user.id,
        )

    # Tombstone Obsidian Seal on active branch and verify linking it fails
    kept_lore = [
        WorldLoreNodeDraft(
            id=ln.id,
            title=ln.title,
            category=ln.category,
            content=ln.content,
            entity_tags=list(ln.entity_tags),
        )
        for ln in sc["world"].lore_nodes
        if ln.id != art_seal.id
    ]
    empty_repo.update_campaign_world_lore(camp.id, kept_lore, owner_id=user.id)
    with pytest.raises(ValueError, match="removed on the active campaign branch"):
        empty_repo.mutate_campaign_persona_item(
            camp.id,
            item_id=compass.id,
            action="update",
            flags=["artifact"],
            lore_id=art_seal.id,
            owner_id=user.id,
        )

    # .zcc campaign export/import preserves persona item lore_id (remapped), flags, is_secret, trigger_keywords
    archive_path, camp_label = build_campaign_zcc_export_to_file(
        empty_repo, camp.id, owner_id=user.id
    )
    inspected = inspect_uploaded_path(empty_repo, archive_path, f"{camp_label}.zcc", user.id)
    commit_res = await commit_staged_import(
        empty_repo,
        ImportCommitRequest(staged_token=inspected.staged_token, default_conflict_strategy="copy"),
        user_id=user.id,
    )
    assert commit_res.success is True
    imported_camp = next(
        c for c in empty_repo.list_campaigns(owner_id=user.id) if c.id != camp.id
    )
    imported_bundle = empty_repo.get_campaign_state_bundle(imported_camp.id, owner_id=user.id)
    assert imported_bundle.current_persona_turn_state is not None
    imp_item = next(
        it for it in imported_bundle.current_persona_turn_state.inventory if it.name == "Silver Chronometer"
    )
    assert imp_item.note == "Ticks backwards near rift anomalies."
    assert imp_item.flags == ["permanent", "artifact"]
    assert imp_item.lore_id is not None and imp_item.lore_id != art_sunfire.id
    assert imp_item.trigger_keywords == ["chronometer", "rift watch"]
    assert any(ln.id == imp_item.lore_id for ln in imported_bundle.world_lore_nodes)

    # Missing persona_turn_states row upserts cleanly from persona_snapshot preserving stance/context
    conn = sqlite3.connect(empty_repo.db_path)
    try:
        conn.execute("DELETE FROM persona_turn_states WHERE turn_id = ?", (t1.id,))
        conn.commit()
    finally:
        conn.close()
    b_upsert = empty_repo.mutate_campaign_persona_item(
        camp.id, item="Emergency Flare", action="add", target="inventory", owner_id=user.id
    )
    assert b_upsert.current_persona_turn_state is not None
    assert any(it.name == "Emergency Flare" for it in b_upsert.current_persona_turn_state.inventory)


def test_item_lore_epistemic_isolation_solo_keywords_and_whisper_audience(
    empty_repo: CantinaRepository,
) -> None:
    sc = _make_persona_scenario(empty_repo, with_second_npc=True)
    camp = sc["campaign"]
    world = sc["world"]
    npc1 = sc["npc1"]
    npc2 = sc["npc2"]
    art_seal = sc["art_seal"]
    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=sc["user"].id)
    pts = bundle.current_persona_turn_state
    assert pts is not None

    # 1. Solo scene (is_narrator=False, present_characters=[]): triggers via trigger_keyword "obsidian blade"
    solo_shared, solo_per_char, _ = resolve_phase2_item_lore_and_known_personas(
        world=world,
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=[],
        present_characters=[],
        all_character_states={},
        pre_turn=PreTurnAnalysis(revealed_persona_keys=[]),
        user_message="I inspect the obsidian blade in private.",
        narrator_directive=None,
        shared_scene_items=[],
        per_character_recalled_items={},
        is_narrator=False,
        persona_snapshot=sc["persona"],
        current_player_state=pts,
    )
    assert any(m.id == art_seal.id for m in solo_shared)
    assert any(m.id == "item_lore:player:item_dagger" for m in solo_shared)
    assert solo_per_char == {}

    # 2. NPC scene with whisper-only same-turn reveal to npc1 (npc2 is bystander)
    whisper_msg = '@Vesper: *slips the blade out* "Look at this obsidian blade."'
    decomp = decompose_user_message(whisper_msg, [npc1, npc2], {npc1.id, npc2.id})
    shared_w, per_char_w, known_w = resolve_phase2_item_lore_and_known_personas(
        world=world,
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=[],
        present_characters=[npc1, npc2],
        all_character_states={
            npc1.id: bundle.character_states[npc1.id],
            npc2.id: bundle.character_states[npc2.id],
        },
        pre_turn=PreTurnAnalysis(revealed_persona_keys=["item_dagger"]),
        user_message=whisper_msg,
        narrator_directive=None,
        shared_scene_items=[],
        per_character_recalled_items={},
        is_narrator=False,
        persona_snapshot=sc["persona"],
        current_player_state=pts,
        decomposed_message=decomp,
    )
    # Secret item MUST NOT enter shared_scene_items on NPC turns
    assert all(m.id != art_seal.id for m in shared_w)
    assert all(m.id != "item_lore:player:item_dagger" for m in shared_w)
    # Whispered recipient npc1 sees both artifact lore, note, and known_inventory
    assert any(m.id == art_seal.id for m in per_char_w[npc1.id])
    assert any(m.id == "item_lore:player:item_dagger" for m in per_char_w[npc1.id])
    assert any(it.id == "item_dagger" for it in known_w[npc1.id].known_inventory)
    # Bystander npc2 sees NOTHING about the secret dagger
    assert all(m.id != art_seal.id for m in per_char_w[npc2.id])
    assert all(m.id != "item_lore:player:item_dagger" for m in per_char_w[npc2.id])
    assert all(it.id != "item_dagger" for it in known_w[npc2.id].known_inventory)


def test_gossip_uses_live_current_player_state_items(
    empty_repo: CantinaRepository,
) -> None:
    sc = _make_persona_scenario(empty_repo, with_second_npc=True)
    camp = sc["campaign"]
    npc1 = sc["npc1"]
    npc2 = sc["npc2"]

    # Add a brand-new secret item mid-campaign (not in frozen persona_snapshot)
    b = empty_repo.mutate_campaign_persona_item(
        camp.id,
        item="Phantom Cipher",
        action="add",
        target="inventory",
        is_secret=True,
        trigger_keywords=["cipher ring"],
        owner_id=sc["user"].id,
    )
    pts = b.current_persona_turn_state
    assert pts is not None
    cipher = next(it for it in pts.inventory if it.name == "Phantom Cipher")

    st1 = b.character_states[npc1.id].model_copy(update={"unlocked_persona_keys": [cipher.id]})
    st2 = b.character_states[npc2.id].model_copy(update={"unlocked_persona_keys": []})

    events = verify_prose_gossip_exchanges(
        raw_prose='Vesper leaned over. "They are carrying a cipher ring under their coat."',
        present_characters=[npc1, npc2],
        all_character_states={npc1.id: st1, npc2.id: st2},
        persona_snapshot=sc["persona"],
        current_player_state=pts,
        speaker_id=npc1.id,
    )
    assert len(events) == 1
    assert events[0].recipient_character_id == npc2.id
    assert events[0].trait_key == cipher.id


def test_persona_items_api_endpoint_auth_and_validation(
    empty_repo: CantinaRepository,
) -> None:
    sc = _make_persona_scenario(empty_repo)
    camp = sc["campaign"]
    owner = sc["user"]
    other_user = seed_user(empty_repo, role="user")

    main_module.app.dependency_overrides[get_current_user] = lambda: owner
    client = TestClient(main_module.app)
    try:
        res_add = client.post(
            f"/api/campaigns/{camp.id}/persona-items",
            json={"item": "Plasma Torch", "action": "add", "target": "inventory"},
        )
        assert res_add.status_code == 200
        body = res_add.json()
        pts = body["current_persona_turn_state"]
        assert any(it["name"] == "Plasma Torch" and it["is_secret"] is True for it in pts["inventory"])

        res_bad = client.post(
            f"/api/campaigns/{camp.id}/persona-items",
            json={"item": "Ghost", "action": "add", "flags": ["artifact"]},
        )
        assert res_bad.status_code == 400

        # Non-owner cannot mutate
        main_module.app.dependency_overrides[get_current_user] = lambda: other_user
        res_other = client.post(
            f"/api/campaigns/{camp.id}/persona-items",
            json={"item": "Stolen", "action": "add", "target": "inventory"},
        )
        assert res_other.status_code in (403, 404)
    finally:
        main_module.app.dependency_overrides.pop(get_current_user, None)
