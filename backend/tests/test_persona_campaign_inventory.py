"""Tests for campaign player persona inventory management, item lore, and epistemic isolation."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app import main as main_module
from app.auth import get_current_user
from app.db.repository import CantinaRepository, DuplicatePersonaItemError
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
from app.schemas.world import (
    LocationLoreNodeDraft,
    LocationNodeDraft,
    LocationProp,
    WorldLoreNodeDraft,
)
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
                lore_nodes=[
                    LocationLoreNodeDraft(
                        title="Docking Locker Cache",
                        category="secret",
                        content="A location-scoped secret entry.",
                        entity_tags=["locker"],
                    )
                ],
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
            WorldLoreNodeDraft(
                title="Dock Strike History",
                category="history",
                content="Longshoremen shut down orbital berths in 2088.",
                entity_tags=["strike"],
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

    # User manually deletes Armored Trenchcoat, adds a Flare Gun, and edits Relic Key note on t1
    empty_repo.mutate_campaign_persona_item(
        camp.id, item_id="item_coat", action="remove", owner_id=sc["user"].id
    )
    empty_repo.mutate_campaign_persona_item(
        camp.id, item="Flare Gun", action="add", target="equipped", owner_id=sc["user"].id
    )
    empty_repo.mutate_campaign_persona_item(
        camp.id,
        item_id="prop_relic_key",
        action="update",
        note="Manually polished brass teeth.",
        owner_id=sc["user"].id,
    )

    # Real /retry-phase5 invocation passing parent turn's current_player_state (phase5_dispatch.py:312)
    parent_pts = empty_repo.get_campaign_persona_turn_state(root_turn.id)
    assert parent_pts is not None
    monkeypatch.setattr(
        "app.engine.clerk.stage0_dispatch._compute_world_delta",
        lambda _ctx: _async_return(
            WorldPostTurnDelta(
                elapsed_minutes=2,
                player_physical_stance="standing",
                player_physical_context="by the table",
                claimed_props=[],
            )
        ),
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
        persona_snapshot=sc["persona"],
        current_player_state=parent_pts,
    )
    b_retry = empty_repo.get_campaign_state_bundle(camp.id, owner_id=sc["user"].id)
    pts_retry = b_retry.current_persona_turn_state
    assert pts_retry is not None
    assert all(it.id != "item_coat" for it in [*pts_retry.equipped, *pts_retry.inventory])
    assert any(it.name == "Flare Gun" and not it.is_secret for it in pts_retry.equipped)
    kept_key = next(it for it in pts_retry.inventory if it.id == "prop_relic_key")
    assert kept_key.note == "Manually polished brass teeth."
    assert pts_retry.physical_stance == "standing"
    assert pts_retry.physical_context == "by the table"

    # Direct update_turn_post_clerk(..., claimed_player_items=None) overlays live metadata
    b_pre_overlay = empty_repo.mutate_campaign_persona_item(
        camp.id,
        item="Flare Gun",
        action="update",
        note="Live trigger note",
        flags=["permanent"],
        is_secret=True,
        trigger_keywords=["signal pistol"],
        owner_id=sc["user"].id,
    )
    flare_id = next(
        it.id for it in b_pre_overlay.current_persona_turn_state.equipped if it.name == "Flare Gun"
    )
    clerk_pts_stale = PersonaTurnStateSnapshot(
        turn_id=t1.id,
        equipped=[PersonaItemInstance(id=flare_id, name="Flare Gun", note="", is_secret=False)],
        inventory=[],
        physical_stance="crouched",
        physical_context="behind crate",
    )
    empty_repo.update_turn_post_clerk(
        turn_id=t1.id,
        post_turn=b_retry.active_branch_turns[-1].post_turn,
        updated_world_snapshot=b_retry.current_world_snapshot,
        updated_character_state=b_retry.character_states[npc1.id],
        updated_persona_turn_state=clerk_pts_stale,
        claimed_player_items=None,
    )
    b_overlaid = empty_repo.get_campaign_state_bundle(camp.id, owner_id=sc["user"].id)
    flare_after = next(
        it for it in b_overlaid.current_persona_turn_state.equipped if it.id == flare_id
    )
    assert flare_after.note == "Live trigger note"
    assert flare_after.flags == ["permanent"]
    assert flare_after.is_secret is True
    assert flare_after.trigger_keywords == ["signal pistol"]


@pytest.mark.asyncio
async def test_phase5_claim_deduplicates_against_equipped_item(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sc = _make_persona_scenario(
        empty_repo,
        equipped=[
            PersonaItemInstance(
                id="prop_relic_key",
                name="Relic Key",
                note="Already worn on lanyard.",
                is_secret=False,
            )
        ],
        inventory=[],
    )
    camp = sc["campaign"]
    npc1 = sc["npc1"]
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=sc["user"].id)
    root_turn = b0.active_branch_turns[-1]
    t1 = empty_repo.save_turn_node(
        turn_id="turn_eq_dedup",
        campaign_id=camp.id,
        parent_turn_id=root_turn.id,
        depth_index=1,
        actor_id=npc1.id,
        user_message="I inspect the Relic Key.",
        raw_prose="*Checked.*",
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
                claimed_props=[PropClaim(prop_id="prop_relic_key", holder_id="player")],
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
        active_location=sc["location"],
        neighbors=[],
        present_characters=[npc1],
        all_participants=[npc1],
    )
    b_after = empty_repo.get_campaign_state_bundle(camp.id, owner_id=sc["user"].id)
    pts = b_after.current_persona_turn_state
    assert pts is not None
    assert len([it for it in pts.equipped if it.id == "prop_relic_key"]) == 1
    assert all(it.id != "prop_relic_key" for it in pts.inventory)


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

    # Reject cross-campaign / cross-branch / non-artifact / location-scoped / tombstoned artifact lore_id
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

    history_ln = next(ln for ln in sc["world"].lore_nodes if ln.category == "history")
    with pytest.raises(ValueError, match="not a valid world-level 'artifact'"):
        empty_repo.mutate_campaign_persona_item(
            camp.id,
            item_id=compass.id,
            action="update",
            flags=["artifact"],
            lore_id=history_ln.id,
            owner_id=user.id,
        )

    loc_art = next(
        ln for ln in sc["location"].lore_nodes if ln.title == "Docking Locker Cache"
    )
    with pytest.raises(ValueError, match="not a valid world-level 'artifact'"):
        empty_repo.mutate_campaign_persona_item(
            camp.id,
            item_id=compass.id,
            action="update",
            flags=["artifact"],
            lore_id=loc_art.id,
            owner_id=user.id,
        )

    # Same-world DIFFERENT-campaign campaign-created artifact must be rejected
    sibling_camp = empty_repo.create_campaign(
        name="Other Campaign Same World",
        world_id=sc["world"].id,
        character_id=sc["npc1"].id,
        persona_id=sc["persona"].id,
        opening_prose="*Elsewhere.*",
        owner_id=user.id,
    )
    empty_repo.update_campaign_world_settings(
        sibling_camp.id, CampaignWorldSettings(unlock_lore=True), owner_id=user.id
    )
    sib_bundle = empty_repo.update_campaign_world_lore(
        sibling_camp.id,
        [
            *[
                WorldLoreNodeDraft(
                    id=ln.id,
                    title=ln.title,
                    category=ln.category,
                    content=ln.content,
                    entity_tags=list(ln.entity_tags),
                )
                for ln in sc["world"].lore_nodes
            ],
            WorldLoreNodeDraft(
                title="Other Campaign Artifact",
                category="artifact",
                content="Forged in a separate timeline.",
                entity_tags=["other"],
            ),
        ],
        owner_id=user.id,
    )
    other_camp_art = next(
        ln for ln in sib_bundle.world_lore_nodes if ln.title == "Other Campaign Artifact"
    )
    with pytest.raises(ValueError, match="belongs to a different campaign"):
        empty_repo.mutate_campaign_persona_item(
            camp.id,
            item_id=compass.id,
            action="update",
            flags=["artifact"],
            lore_id=other_camp_art.id,
            owner_id=user.id,
        )

    # Same-campaign OTHER-branch artifact must be rejected on active branch
    b_branch = empty_repo.save_turn_node(
        turn_id="turn_alt_branch",
        campaign_id=camp.id,
        parent_turn_id=root_turn.id,
        depth_index=1,
        actor_id=sc["npc1"].id,
        user_message="Side branch",
        raw_prose="*Branch.*",
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(active_speaker_id=sc["npc1"].id),
        world_snapshot=b6.current_world_snapshot,
        character_state=b6.character_states[sc["npc1"].id],
        recalled_items=[],
    )
    assert b_branch.id == "turn_alt_branch"
    alt_bundle = empty_repo.update_campaign_world_lore(
        camp.id,
        [
            *[
                WorldLoreNodeDraft(
                    id=ln.id,
                    title=ln.title,
                    category=ln.category,
                    content=ln.content,
                    entity_tags=list(ln.entity_tags),
                )
                for ln in sc["world"].lore_nodes
            ],
            WorldLoreNodeDraft(
                title="Alternate Branch Artifact",
                category="artifact",
                content="Created on another branch.",
                entity_tags=["alt"],
            ),
        ],
        owner_id=user.id,
    )
    alt_branch_art = next(
        ln for ln in alt_bundle.world_lore_nodes if ln.title == "Alternate Branch Artifact"
    )
    empty_repo.checkout_turn_branch(camp.id, t1.id, owner_id=user.id)
    with pytest.raises(ValueError, match="does not exist on the active campaign branch"):
        empty_repo.mutate_campaign_persona_item(
            camp.id,
            item_id=compass.id,
            action="update",
            flags=["artifact"],
            lore_id=alt_branch_art.id,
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

    # Duplicate-name cross-bucket item_id precision + empty/missing errors
    with pytest.raises(ValueError, match="item name or item_id is required"):
        empty_repo.mutate_campaign_persona_item(
            camp.id, item="   ", action="add", target="inventory", owner_id=user.id
        )
    with pytest.raises(ValueError, match="cannot be empty"):
        empty_repo.mutate_campaign_persona_item(
            camp.id, item_id=compass.id, action="update", new_name="   ", owner_id=user.id
        )
    with pytest.raises(ValueError, match="not found"):
        empty_repo.mutate_campaign_persona_item(
            camp.id,
            item="Silver Chronometer",
            item_id="missing_id_999",
            action="update",
            new_name="Broken",
            owner_id=user.id,
        )
    b_dup_eq = empty_repo.mutate_campaign_persona_item(
        camp.id, item="Iron Key", action="add", target="equipped", owner_id=user.id
    )
    b_dup_inv = empty_repo.mutate_campaign_persona_item(
        camp.id, item="Iron Key", action="add", target="inventory", owner_id=user.id
    )
    with pytest.raises(DuplicatePersonaItemError):
        empty_repo.mutate_campaign_persona_item(
            camp.id, item="  iron key ", action="add", target="inventory", owner_id=user.id
        )
    eq_key = next(it for it in b_dup_inv.current_persona_turn_state.equipped if it.name == "Iron Key")
    inv_key = next(it for it in b_dup_inv.current_persona_turn_state.inventory if it.name == "Iron Key")
    assert eq_key.id != inv_key.id
    assert b_dup_eq.current_persona_turn_state is not None
    # Update inventory copy WITHOUT target -> must NOT touch equipped "Iron Key"
    b_dup_upd = empty_repo.mutate_campaign_persona_item(
        camp.id,
        item="Iron Key",
        item_id=inv_key.id,
        action="update",
        new_name="Skeleton Key",
        owner_id=user.id,
    )
    assert any(
        it.id == eq_key.id and it.name == "Iron Key"
        for it in b_dup_upd.current_persona_turn_state.equipped
    )
    assert any(
        it.id == inv_key.id and it.name == "Skeleton Key"
        for it in b_dup_upd.current_persona_turn_state.inventory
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
        c for c in empty_repo.list_campaigns(owner_id=user.id) if c.id not in {camp.id, sibling_camp.id}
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

    # 1. Narrator scene (is_narrator=True, NPCs present): omniscient recall injects secret note + artifact into shared
    narr_shared, _, _ = resolve_phase2_item_lore_and_known_personas(
        world=world,
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=[],
        present_characters=[npc1, npc2],
        all_character_states={
            npc1.id: bundle.character_states[npc1.id],
            npc2.id: bundle.character_states[npc2.id],
        },
        pre_turn=PreTurnAnalysis(revealed_persona_keys=[]),
        user_message="Narrate the obsidian blade humming at Kaelen's belt.",
        narrator_directive="Describe the blade's glow.",
        shared_scene_items=[],
        per_character_recalled_items={},
        is_narrator=True,
        persona_snapshot=sc["persona"],
        current_player_state=pts,
    )
    assert any(m.id == art_seal.id for m in narr_shared)
    assert any(m.id == "item_lore:player:item_dagger" for m in narr_shared)

    # 2. Solo scene (is_narrator=False, present_characters=[]): triggers via trigger_keyword "obsidian blade"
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

    # 3. NPC scene with UNREVEALED secret item -> neither shared nor per_char sees secret artifact or note
    unrev_shared, unrev_per_char, _ = resolve_phase2_item_lore_and_known_personas(
        world=world,
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=[],
        present_characters=[npc1, npc2],
        all_character_states={
            npc1.id: bundle.character_states[npc1.id],
            npc2.id: bundle.character_states[npc2.id],
        },
        pre_turn=PreTurnAnalysis(revealed_persona_keys=[]),
        user_message="I adjust my concealed dagger under my coat without showing the obsidian blade.",
        narrator_directive=None,
        shared_scene_items=[],
        per_character_recalled_items={},
        is_narrator=False,
        persona_snapshot=sc["persona"],
        current_player_state=pts,
    )
    assert all(m.id != art_seal.id for m in unrev_shared)
    assert all(m.id != "item_lore:player:item_dagger" for m in unrev_shared)
    assert all(m.id != art_seal.id for m in unrev_per_char[npc1.id])
    assert all(m.id != "item_lore:player:item_dagger" for m in unrev_per_char[npc1.id])
    assert all(m.id != art_seal.id for m in unrev_per_char[npc2.id])
    assert all(m.id != "item_lore:player:item_dagger" for m in unrev_per_char[npc2.id])

    # 4. NPC scene with PUBLIC item (is_secret=False) having note + linked artifact -> artifact shared, note per_char for both
    pub_bundle = empty_repo.mutate_campaign_persona_item(
        camp.id,
        item="Sunfire Medallion",
        action="add",
        target="equipped",
        note="Glows faint gold in vacuum locks.",
        flags=["artifact"],
        lore_id=sc["art_sunfire"].id,
        is_secret=False,
        owner_id=sc["user"].id,
    )
    pub_shared, pub_per_char, _ = resolve_phase2_item_lore_and_known_personas(
        world=world,
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=[],
        present_characters=[npc1, npc2],
        all_character_states={
            npc1.id: bundle.character_states[npc1.id],
            npc2.id: bundle.character_states[npc2.id],
        },
        pre_turn=PreTurnAnalysis(revealed_persona_keys=[]),
        user_message="Check out my Sunfire Medallion.",
        narrator_directive=None,
        shared_scene_items=[],
        per_character_recalled_items={},
        is_narrator=False,
        persona_snapshot=sc["persona"],
        current_player_state=pub_bundle.current_persona_turn_state,
    )
    assert any(m.id == sc["art_sunfire"].id for m in pub_shared)
    assert any("Medallion" in m.title for m in pub_per_char[npc1.id])
    assert any("Medallion" in m.title for m in pub_per_char[npc2.id])

    # 5. NPC scene with PUBLIC (non-whisper) same-turn reveal -> BOTH npc1 and npc2 receive artifact, note, and known_inventory
    public_msg = '*holds up the blade* "Examine this obsidian blade."'
    pub_decomp = decompose_user_message(public_msg, [npc1, npc2], {npc1.id, npc2.id})
    shared_p, per_char_p, known_p = resolve_phase2_item_lore_and_known_personas(
        world=world,
        branch_turns=bundle.active_branch_turns,
        episodic_chunks=[],
        present_characters=[npc1, npc2],
        all_character_states={
            npc1.id: bundle.character_states[npc1.id],
            npc2.id: bundle.character_states[npc2.id],
        },
        pre_turn=PreTurnAnalysis(revealed_persona_keys=["item_dagger"]),
        user_message=public_msg,
        narrator_directive=None,
        shared_scene_items=[],
        per_character_recalled_items={},
        is_narrator=False,
        persona_snapshot=sc["persona"],
        current_player_state=pts,
        decomposed_message=pub_decomp,
    )
    assert all(m.id != art_seal.id for m in shared_p)
    assert any(m.id == art_seal.id for m in per_char_p[npc1.id])
    assert any(m.id == art_seal.id for m in per_char_p[npc2.id])
    assert any(m.id == "item_lore:player:item_dagger" for m in per_char_p[npc1.id])
    assert any(m.id == "item_lore:player:item_dagger" for m in per_char_p[npc2.id])
    assert any(it.id == "item_dagger" for it in known_p[npc1.id].known_inventory)
    assert any(it.id == "item_dagger" for it in known_p[npc2.id].known_inventory)

    # 6. NPC scene with whisper-only same-turn reveal to npc1 (npc2 is bystander)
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

    # 7. Working-window deduplication: if item note is already substantively in recent turn prose, omit item_lore
    root_turn = bundle.active_branch_turns[-1]
    t_recent = empty_repo.save_turn_node(
        turn_id="turn_wm_dedup",
        campaign_id=camp.id,
        parent_turn_id=root_turn.id,
        depth_index=1,
        actor_id=npc1.id,
        user_message="Look at the coat.",
        raw_prose="Lined with matte ceramic weave, the Armored Trenchcoat catches the neon rain.",
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(active_speaker_id=npc1.id),
        world_snapshot=bundle.current_world_snapshot,
        character_state=bundle.character_states[npc1.id],
        recalled_items=[],
    )
    wm_bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=sc["user"].id)
    assert t_recent.id in [t.id for t in wm_bundle.active_branch_turns]
    _, dedup_per_char, _ = resolve_phase2_item_lore_and_known_personas(
        world=world,
        branch_turns=wm_bundle.active_branch_turns,
        episodic_chunks=[],
        present_characters=[npc1],
        all_character_states={npc1.id: wm_bundle.character_states[npc1.id]},
        pre_turn=PreTurnAnalysis(revealed_persona_keys=[]),
        user_message="Tell me about the Armored Trenchcoat.",
        narrator_directive=None,
        shared_scene_items=[],
        per_character_recalled_items={},
        is_narrator=False,
        persona_snapshot=sc["persona"],
        current_player_state=pts,
    )
    assert all(m.id != "item_lore:player:item_coat" for m in dedup_per_char[npc1.id])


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
    player_user = seed_user(empty_repo, role="user")
    other_user = seed_user(empty_repo, role="user")
    world = seed_world(empty_repo, owner_id=player_user.id)
    persona = empty_repo.create_persona(
        PersonaCreatePayload(name="Standard Player"), owner_id=player_user.id
    )
    npc = seed_character(empty_repo, owner_id=player_user.id, world_id=world.id, name="Mira")
    camp = empty_repo.create_campaign(
        name="Non-GM Player Run",
        world_id=world.id,
        character_id=npc.id,
        persona_id=persona.id,
        opening_prose="*Quiet dock.*",
        owner_id=player_user.id,
    )
    assert camp.world_settings.unlock_lore is False

    main_module.app.dependency_overrides[get_current_user] = lambda: player_user
    client = TestClient(main_module.app)
    try:
        # 1. Add carried (GM Mode OFF, non-admin owner)
        res_add = client.post(
            f"/api/campaigns/{camp.id}/persona-items",
            json={"item": "Plasma Torch", "action": "add", "target": "inventory"},
        )
        assert res_add.status_code == 200
        pts = res_add.json()["current_persona_turn_state"]
        torch = next(it for it in pts["inventory"] if it["name"] == "Plasma Torch")
        assert torch["is_secret"] is True

        # 2. Equip -> auto-flips Public
        res_eq = client.post(
            f"/api/campaigns/{camp.id}/persona-items",
            json={"item": "Plasma Torch", "item_id": torch["id"], "action": "equip"},
        )
        assert res_eq.status_code == 200
        pts_eq = res_eq.json()["current_persona_turn_state"]
        assert any(
            it["id"] == torch["id"] and it["is_secret"] is False for it in pts_eq["equipped"]
        )

        # 3. Update note & manual secrecy
        res_upd = client.post(
            f"/api/campaigns/{camp.id}/persona-items",
            json={
                "item": "Plasma Torch",
                "item_id": torch["id"],
                "action": "update",
                "note": "Runs hot in tight vents.",
                "is_secret": True,
            },
        )
        assert res_upd.status_code == 200
        pts_upd = res_upd.json()["current_persona_turn_state"]
        assert any(
            it["id"] == torch["id"]
            and it["note"] == "Runs hot in tight vents."
            and it["is_secret"] is True
            for it in pts_upd["equipped"]
        )

        # 4. Unequip -> auto-flips Secret
        res_un = client.post(
            f"/api/campaigns/{camp.id}/persona-items",
            json={"item": "Plasma Torch", "item_id": torch["id"], "action": "unequip"},
        )
        assert res_un.status_code == 200
        pts_un = res_un.json()["current_persona_turn_state"]
        assert any(
            it["id"] == torch["id"] and it["is_secret"] is True for it in pts_un["inventory"]
        )

        # 5. Remove
        res_rm = client.post(
            f"/api/campaigns/{camp.id}/persona-items",
            json={"item": "Plasma Torch", "item_id": torch["id"], "action": "remove"},
        )
        assert res_rm.status_code == 200
        pts_rm = res_rm.json()["current_persona_turn_state"]
        assert all(
            it["id"] != torch["id"] for it in [*pts_rm["equipped"], *pts_rm["inventory"]]
        )

        # Validation failures (400 / 422) return curated static messages without leaking internals
        res_bad = client.post(
            f"/api/campaigns/{camp.id}/persona-items",
            json={"item": "Ghost", "action": "add", "flags": ["artifact"]},
        )
        assert res_bad.status_code == 400
        assert res_bad.json()["detail"] == "Invalid persona item update request."

        res_missing = client.post(
            f"/api/campaigns/{camp.id}/persona-items",
            json={"item": "Missing", "item_id": "nope_999", "action": "update", "new_name": "X"},
        )
        assert res_missing.status_code == 400
        assert res_missing.json()["detail"] == "Invalid persona item update request."

        res_422 = client.post(
            f"/api/campaigns/{camp.id}/persona-items",
            json={"item": "Plasma Torch", "action": "bogus"},
        )
        assert res_422.status_code == 422

        # Duplicate same-bucket add returns 409 Conflict with curated message; cross-bucket add still succeeds
        assert (
            client.post(
                f"/api/campaigns/{camp.id}/persona-items",
                json={"item": "Compass", "action": "add", "target": "inventory"},
            ).status_code
            == 200
        )
        res_dup = client.post(
            f"/api/campaigns/{camp.id}/persona-items",
            json={"item": "  compass ", "action": "add", "target": "inventory"},
        )
        assert res_dup.status_code == 409
        assert "already exists" in res_dup.json()["detail"].lower()

        res_cross = client.post(
            f"/api/campaigns/{camp.id}/persona-items",
            json={"item": "Compass", "action": "add", "target": "equipped"},
        )
        assert res_cross.status_code == 200

        # Non-owner cannot mutate and does not allocate campaign_turn_gate lock
        import app.routers.campaigns as campaigns_facade

        locked_ids: list[str] = []
        real_gate = campaigns_facade.campaign_turn_gate

        class _SpyGate:
            def lock_for(self, cid: str):
                locked_ids.append(cid)
                return real_gate.lock_for(cid)

        old_gate = campaigns_facade.campaign_turn_gate
        campaigns_facade.campaign_turn_gate = _SpyGate()  # type: ignore[assignment]
        try:
            main_module.app.dependency_overrides[get_current_user] = lambda: other_user
            res_other = client.post(
                f"/api/campaigns/{camp.id}/persona-items",
                json={"item": "Stolen", "action": "add", "target": "inventory"},
            )
            assert res_other.status_code == 404
            assert res_other.json()["detail"] == "Campaign not found."
            assert locked_ids == []

            main_module.app.dependency_overrides[get_current_user] = lambda: player_user
            res_ok = client.post(
                f"/api/campaigns/{camp.id}/persona-items",
                json={"item": "Lantern", "action": "add", "target": "inventory"},
            )
            assert res_ok.status_code == 200
            assert locked_ids == [camp.id]
        finally:
            campaigns_facade.campaign_turn_gate = old_gate
    finally:
        main_module.app.dependency_overrides.pop(get_current_user, None)
