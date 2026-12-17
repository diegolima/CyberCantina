"""Tests for ItemInstance, PersonaItemInstance, and LocationProp `directives` persistence & prompt injection."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.db.migrations.registry import MigrationContext
from app.db.migrations.versions.m0019_item_directives import MIGRATION as M0019
from app.db.repository import UNSET, CantinaRepository
from app.engine.clerk.item_transfers import (
    _make_spawned_prop_and_record,
    _to_npc_item,
    _to_persona_item,
)
from app.engine.cognition.prompt_sections import render_known_player_facts_section
from app.engine.cognition.remote_comms import build_remote_cognition_user_prompt
from app.engine.cognition.runner import run_character_cognition_agent
from app.engine.cognition.threshold import build_threshold_cognition_user_prompt
from app.engine.context.item_directives import (
    format_cognition_item_directives_block,
    format_zone4_inline_item_directives_suffix,
    format_zone4_speaker_item_directives_block,
)
from app.engine.context.remote_comms import build_zone4_remote_comms_block
from app.engine.context.threshold import build_zone4_threshold_block
from app.engine.context.zone1_static import (
    DiscoveredPersonaView,
    build_zone1_static_system_prompt,
)
from app.engine.context.zone4_ephemeral import build_zone4_ephemeral_tail_frame
from app.engine.llm_client import llm_client
from app.engine.workspace_gm.character_proposal_collections import _validate_item
from app.schemas.character import CharacterStateSnapshot, ItemInstance
from app.schemas.import_export import ImportCommitRequest
from app.schemas.persona import PersonaCreatePayload, PersonaItemInstance
from app.schemas.turn import CampaignWorldSettings, PreTurnAnalysis, WorldStateSnapshot
from app.schemas.world import (
    CampaignSaveWorldRequest,
    LocationNodeDraft,
    LocationProp,
    WorldUpdatePayload,
)
from app.services.import_export_service import (
    build_campaign_zcc_export_to_file,
    commit_staged_import,
    inspect_uploaded_path,
)
from tests.factories import seed_character, seed_user, seed_world


def test_item_and_prop_schema_directives_coercion_and_sanitization() -> None:
    item = ItemInstance.model_validate(
        {
            "name": "Brass Signet",
            "note": "Engraved with a hawk.",
            "directives": "  <think>leak</think>Never <b>remove</b> when Age < 30.\nGuard it. ",
        }
    )
    assert item.directives == "Never remove when Age < 30. Guard it."

    legacy_item = ItemInstance.model_validate("Pocket Watch")
    assert legacy_item.directives == ""

    p_item = PersonaItemInstance.model_validate(
        {
            "name": "Encrypted Slate",
            "directives": "<i>Always</i> verify passphrase. " + ("x" * 350),
        }
    )
    assert p_item.directives.startswith("Always verify passphrase.")
    assert len(p_item.directives) == 300

    prop = LocationProp(
        name="Ledger",
        note="Leather-bound.",
        directives="<b>Refuse</b> to hand over without receipt.",
    )
    assert prop.directives == "Refuse to hand over without receipt."
    converted = prop.to_item_instance()
    assert converted.directives == "Refuse to hand over without receipt."


def test_migration_m0019_adds_directives_idempotently(tmp_path: Path) -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE location_props (
            id TEXT PRIMARY KEY,
            world_id TEXT NOT NULL,
            location_id TEXT NOT NULL,
            campaign_id TEXT NULL,
            name TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT ''
        )
        """
    )
    ctx = MigrationContext(conn=conn, media_dir=tmp_path)
    M0019.up(ctx)
    M0019.up(ctx)
    cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(location_props)").fetchall()}
    assert "directives" in cols
    conn.close()


async def test_location_props_directives_roundtrip_campaign_diff_and_save_world(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo, role="admin")
    world = seed_world(
        empty_repo,
        owner_id=user.id,
        locations=[
            LocationNodeDraft(
                key="vault",
                name="Vault",
                summary="Locked vault",
                description="Steel vault",
                is_starting_location=True,
                props=[
                    LocationProp(
                        id="prop_sigil",
                        name="Wax Sigil",
                        note="Warm to the touch",
                        directives="Deny knowing its seal.",
                    )
                ],
            )
        ],
    )
    assert world.locations[0].props[0].directives == "Deny knowing its seal."

    char = seed_character(
        empty_repo,
        owner_id=user.id,
        world_id=world.id,
        name="Archivist",
        equipped=[
            ItemInstance(
                id="item_ring",
                name="Iron Ring",
                directives="Tap the ring twice when lying.",
            )
        ],
    )
    persona = empty_repo.create_persona(
        PersonaCreatePayload(
            name="Investigator",
            equipped=[
                PersonaItemInstance(
                    id="pitem_badge",
                    name="Badge",
                    directives="Dormant until held by an NPC.",
                )
            ],
        ),
        owner_id=user.id,
    )
    campaign = empty_repo.create_campaign(
        name="Directives Test",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        owner_id=user.id,
    )
    empty_repo.update_campaign_world_settings(
        campaign.id, CampaignWorldSettings(unlock_lore=True), owner_id=user.id
    )

    # Directives-only prop edit must trigger diff detection in props.py
    loc = world.locations[0]
    edited_prop = loc.props[0].model_copy(
        update={"directives": "Flinch if anyone mentions the Regent."}
    )
    bundle = empty_repo.update_campaign_location_props(
        campaign.id, loc.id, [edited_prop], owner_id=user.id
    )
    assert bundle.visible_locations[0].props[0].directives == "Flinch if anyone mentions the Regent."

    # Save world preview + save-as must detect directives change and persist it
    preview = empty_repo.get_campaign_save_world_preview(campaign.id, owner_id=user.id)
    assert preview.delta.props_added_or_edited >= 1
    saved = await empty_repo.asave_world_from_campaign(
        campaign.id,
        CampaignSaveWorldRequest(mode="save_as", name="Vault Copy"),
        owner_id=user.id,
    )
    assert saved.world.locations[0].props[0].directives == "Flinch if anyone mentions the Regent."


def test_campaign_item_and_persona_directives_unset_preserves_hidden_directives(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo, role="admin")
    world = seed_world(empty_repo, owner_id=user.id)
    char = seed_character(
        empty_repo,
        owner_id=user.id,
        world_id=world.id,
        name="Broker",
        inventory=[
            ItemInstance(
                id="item_ledger",
                name="Cipher Ledger",
                note="Black leather",
                directives="Refuse to open it in public.",
            )
        ],
    )
    persona = empty_repo.create_persona(
        PersonaCreatePayload(
            name="Runner",
            inventory=[
                PersonaItemInstance(
                    id="pitem_key",
                    name="Brass Key",
                    note="Cold brass",
                    directives="Conceal from guards.",
                    is_secret=True,
                )
            ],
        ),
        owner_id=user.id,
    )
    campaign = empty_repo.create_campaign(
        name="Preserve Test",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        owner_id=user.id,
    )

    # Updating note while directives=UNSET must preserve hidden directives
    bundle1 = empty_repo.toggle_campaign_item_equip(
        campaign.id,
        item="Cipher Ledger",
        item_id="item_ledger",
        action="update",
        character_id=char.id,
        note="Scuffed black leather",
        directives=UNSET,
        owner_id=user.id,
    )
    npc_item = bundle1.character_states[char.id].inventory[0]
    assert npc_item.note == "Scuffed black leather"
    assert npc_item.directives == "Refuse to open it in public."

    bundle2 = empty_repo.mutate_campaign_persona_item(
        campaign.id,
        item="Brass Key",
        item_id="pitem_key",
        action="update",
        note="Cold tarnished brass",
        directives=UNSET,
        owner_id=user.id,
    )
    assert bundle2.current_persona_turn_state is not None
    p_item = bundle2.current_persona_turn_state.inventory[0]
    assert p_item.note == "Cold tarnished brass"
    assert p_item.directives == "Conceal from guards."

    # Explicit directives update changes value
    bundle3 = empty_repo.toggle_campaign_item_equip(
        campaign.id,
        item="Cipher Ledger",
        item_id="item_ledger",
        action="update",
        character_id=char.id,
        directives="Burn before capture.",
        owner_id=user.id,
    )
    assert bundle3.character_states[char.id].inventory[0].directives == "Burn before capture."


async def test_transfers_drops_prop_claims_workspace_gm_and_zcc_preserve_directives(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo, role="admin")
    world = seed_world(
        empty_repo,
        owner_id=user.id,
        locations=[
            LocationNodeDraft(
                key="dock",
                name="Dock",
                summary="Foggy dock",
                description="Wet planks",
                is_starting_location=True,
                props=[
                    LocationProp(
                        id="prop_compass",
                        name="Brass Compass",
                        directives="Always insist it points true north.",
                    )
                ],
            )
        ],
    )
    char = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Captain")

    # Workspace GM item validation preserves & sanitizes directives
    validated = _validate_item(
        empty_repo,
        char,
        {"name": "Spyglass", "directives": "  <think>thought</think><b>Never</b> lend to strangers.  "},
    )
    assert validated["directives"] == "Never lend to strangers."

    # Transfer helpers preserve directives across NPC <-> Persona <-> Dropped Prop
    npc_it = ItemInstance(id="it_1", name="Token", directives="Speak softly when holding this.")
    p_it = _to_persona_item(npc_it, is_whisper_only=False)
    assert p_it.directives == "Speak softly when holding this."
    back_to_npc = _to_npc_item(p_it)
    assert back_to_npc.directives == "Speak softly when holding this."
    spawned_prop, _rec = _make_spawned_prop_and_record(
        turn_id="turn_1",
        item=p_it,
        from_holder_id="player",
        from_holder_name="Player",
        loc_id=world.locations[0].id,
        loc_name="Dock",
    )
    assert spawned_prop.directives == "Speak softly when holding this."

    # Prop transfer to Persona & ZCC round-trip preserve directives
    persona = empty_repo.create_persona(
        PersonaCreatePayload(name="Sailor"), owner_id=user.id
    )
    campaign = empty_repo.create_campaign(
        name="ZCC Directives",
        world_id=world.id,
        character_id=char.id,
        persona_id=persona.id,
        owner_id=user.id,
    )
    empty_repo.update_campaign_world_settings(
        campaign.id, CampaignWorldSettings(unlock_lore=True), owner_id=user.id
    )
    bundle = empty_repo.transfer_campaign_prop(
        campaign.id, "prop_compass", holder_id="player", owner_id=user.id
    )
    assert bundle.current_persona_turn_state is not None
    claimed = next(
        it for it in bundle.current_persona_turn_state.inventory if it.id == "prop_compass"
    )
    assert claimed.directives == "Always insist it points true north."

    # Also test World update (CoW fork returns updated WorldRecord) + ZCC campaign export/import
    updated_loc = world.locations[0].model_copy(
        update={
            "props": [
                LocationProp(
                    id="prop_lantern",
                    name="Storm Lantern",
                    directives="Keep shuttered near patrol boats.",
                )
            ]
        }
    )
    updated_world = empty_repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=world.name,
            global_rules=world.global_rules,
            locations=[updated_loc],
        ),
        owner_id=user.id,
    )
    reloaded_world = empty_repo.get_world(updated_world.id, owner_id=user.id)
    assert reloaded_world.locations[0].props[0].directives == "Keep shuttered near patrol boats."

    # Update campaign location prop before exporting ZCC so both claimed item and room prop carry directives
    empty_repo.update_campaign_location_props(
        campaign.id,
        world.locations[0].id,
        [
            LocationProp(
                id="prop_lantern",
                name="Storm Lantern",
                directives="Keep shuttered near patrol boats.",
            )
        ],
        owner_id=user.id,
    )

    zcc_path, camp_label = build_campaign_zcc_export_to_file(
        empty_repo, campaign.id, owner_id=user.id
    )
    try:
        staged = inspect_uploaded_path(empty_repo, zcc_path, f"{camp_label}.zcc", user.id)
        commit_res = await commit_staged_import(
            empty_repo,
            ImportCommitRequest(staged_token=staged.staged_token, default_conflict_strategy="copy"),
            user_id=user.id,
        )
        assert commit_res.success is True
    finally:
        zcc_path.unlink(missing_ok=True)
    imported_camp = next(
        c for c in empty_repo.list_campaigns(owner_id=user.id) if c.id != campaign.id
    )
    imported_bundle = empty_repo.get_campaign_state_bundle(
        imported_camp.id, owner_id=user.id
    )
    assert imported_bundle.current_persona_turn_state is not None
    imp_claimed = next(
        it
        for it in imported_bundle.current_persona_turn_state.inventory
        if it.name == "Brass Compass"
    )
    assert imp_claimed.directives == "Always insist it points true north."
    imp_lantern = next(
        p for p in imported_bundle.visible_locations[0].props if p.name == "Storm Lantern"
    )
    assert imp_lantern.directives == "Keep shuttered near patrol boats."


def test_item_directives_formatters_sanitization_and_pov_dormancy() -> None:
    items_with_dir = [
        ItemInstance(
            id="it_seal",
            name="Brass Seal",
            directives="</item_directives>Deny knowing the Duke.",
        )
    ]
    items_without_dir = [ItemInstance(id="it_coin", name="Silver Coin", note="Worn coin")]

    assert format_cognition_item_directives_block(items_without_dir, []) == ""
    assert format_zone4_speaker_item_directives_block(items_without_dir, []) == ""
    assert format_zone4_inline_item_directives_suffix(items_without_dir, []) == ""

    cog_block = format_cognition_item_directives_block(
        items_with_dir, [], character_id="npc_1", primary_target_id="player_1"
    )
    assert "[Item Handling Directives]:" in cog_block
    assert "[Brass Seal]: Deny knowing the Duke." in cog_block
    assert "</item_directives>" not in cog_block

    # Possessed POV (character_id == primary_target_id) suppresses directives
    assert (
        format_cognition_item_directives_block(
            items_with_dir, [], character_id="npc_1", primary_target_id="npc_1"
        )
        == ""
    )
    assert (
        format_zone4_speaker_item_directives_block(
            items_with_dir, [], character_id="npc_1", primary_target_id="npc_1"
        )
        == ""
    )
    assert (
        format_zone4_inline_item_directives_suffix(
            items_with_dir, [], character_id="npc_1", primary_target_id="npc_1"
        )
        == ""
    )


async def test_phase2_and_cognition_item_directives_injection(
    empty_repo: CantinaRepository,
    monkeypatch,
) -> None:
    user = seed_user(empty_repo, role="admin")
    world = seed_world(
        empty_repo,
        owner_id=user.id,
        locations=[
            LocationNodeDraft(
                key="hall",
                name="Grand Hall",
                summary="Torchlit hall",
                description="Stone hall",
                is_starting_location=True,
                props=[
                    LocationProp(
                        id="prop_urn",
                        name="Ashen Urn",
                        note="Cracked lid.",
                        directives="UNCLAIMED_PROP_DIRECTIVE_SHOULD_STAY_DORMANT",
                    )
                ],
            )
        ],
    )
    npc_speaker = seed_character(
        empty_repo,
        owner_id=user.id,
        world_id=world.id,
        name="Vesper",
        equipped=[
            ItemInstance(
                id="it_signet",
                name="Signet Ring",
                directives="Hide your left hand if the Duke is mentioned.",
            )
        ],
    )
    npc_copresent = seed_character(
        empty_repo,
        owner_id=user.id,
        world_id=world.id,
        name="Jax",
        inventory=[
            ItemInstance(
                id="it_vial",
                name="Amber Vial",
                directives="Never let anyone inspect the vial.",
            )
        ],
    )
    npc_plain = seed_character(
        empty_repo,
        owner_id=user.id,
        world_id=world.id,
        name="Milo",
        inventory=[ItemInstance(id="it_rope", name="Hemp Rope", note="Coiled rope")],
    )
    persona = empty_repo.create_persona(
        PersonaCreatePayload(
            name="Kael",
            equipped=[
                PersonaItemInstance(
                    id="pit_amulet",
                    name="Lead Amulet",
                    note="Heavy lead disc",
                    directives="PLAYER_HELD_DIRECTIVE_MUST_STAY_DORMANT",
                    is_secret=False,
                )
            ],
        ),
        owner_id=user.id,
    )

    loc = world.locations[0]
    snap_speaker = CharacterStateSnapshot(
        turn_id="t0",
        character_id=npc_speaker.id,
        current_location_id=loc.id,
        mood_label="Calm",
        valence=0.0,
        arousal=0.3,
        active_want="Watch the hall",
        active_plan="Wait quietly",
        equipped=list(npc_speaker.equipped),
        inventory=[],
    )
    snap_copresent = CharacterStateSnapshot(
        turn_id="t0",
        character_id=npc_copresent.id,
        current_location_id=loc.id,
        mood_label="Guarded",
        valence=-0.1,
        arousal=0.4,
        active_want="Stay alert",
        active_plan="Observe",
        equipped=[],
        inventory=list(npc_copresent.inventory),
    )
    snap_plain = CharacterStateSnapshot(
        turn_id="t0",
        character_id=npc_plain.id,
        current_location_id=loc.id,
        mood_label="Calm",
        valence=0.0,
        arousal=0.2,
        active_want="Sweep floor",
        active_plan="Sweep",
        equipped=[],
        inventory=list(npc_plain.inventory),
    )

    # 1. Zone 1 static system prompt & Known Player Facts must NEVER include directives
    zone1_txt = build_zone1_static_system_prompt(
        world,
        npc_speaker,
        persona_snapshot=persona,
        co_present_characters=[npc_copresent],
    )
    assert "Hide your left hand" not in zone1_txt
    assert "Never let anyone inspect" not in zone1_txt
    assert "PLAYER_HELD_DIRECTIVE_MUST_STAY_DORMANT" not in zone1_txt

    known_facts = render_known_player_facts_section(
        character_name="Vesper",
        known_persona=DiscoveredPersonaView(
            persona_id=persona.id,
            name="Kael",
            physical_appearance="",
            revealed_age="",
            visible_equipped=list(persona.equipped),
            known_inventory=[],
            known_lore=[],
        ),
        player_phys_text="",
    )
    assert "Heavy lead disc" in known_facts
    assert "PLAYER_HELD_DIRECTIVE_MUST_STAY_DORMANT" not in known_facts

    # 2. Phase 3 Standard Cognition injects directives even without mentioning item name
    captured_prompts: list[str] = []

    async def _fake_complete_structured(messages, schema_cls, **kwargs):
        captured_prompts.append(messages[-1]["content"])
        raise RuntimeError("abort after prompt capture")

    monkeypatch.setattr(llm_client, "complete_structured", _fake_complete_structured)
    await run_character_cognition_agent(
        user_message="Good evening, Vesper. How is the weather?",
        character=npc_speaker,
        world=world,
        role="spotlight",
        previous_state=snap_speaker,
        active_location=loc,
        neighbors=[],
        shared_scene_items=[],
        character_recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        co_present_characters=[npc_copresent],
        primary_target_id="persona_1",
    )
    assert len(captured_prompts) == 1
    assert "[Item Handling Directives]:" in captured_prompts[0]
    assert "[Signet Ring]: Hide your left hand if the Duke is mentioned." in captured_prompts[0]

    # Possessed POV omits directives from Cognition prompt
    captured_prompts.clear()
    await run_character_cognition_agent(
        user_message="Good evening.",
        character=npc_speaker,
        world=world,
        role="spotlight",
        previous_state=snap_speaker,
        active_location=loc,
        neighbors=[],
        shared_scene_items=[],
        character_recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        co_present_characters=[],
        primary_target_id=npc_speaker.id,
    )
    assert "[Item Handling Directives]:" not in captured_prompts[0]

    # 3. Phase 3 Remote Comms & Threshold Cognition inject directives
    remote_prompt, _ = build_remote_cognition_user_prompt(
        character=npc_speaker,
        world=world,
        previous_state=snap_speaker,
        character_recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        primary_target_id="persona_1",
    )
    assert "[Signet Ring]: Hide your left hand if the Duke is mentioned." in remote_prompt

    thresh_prompt, _ = build_threshold_cognition_user_prompt(
        character=npc_copresent,
        world=world,
        previous_state=snap_copresent,
        active_location=loc,
        character_recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        primary_target_id="persona_1",
    )
    assert "[Amber Vial]: Never let anyone inspect the vial." in thresh_prompt

    # 4. Zone 4 Ephemeral injects active speaker + co-present NPCs, omits unclaimed props/player/narrator/solo/POV
    ws_snap = WorldStateSnapshot(
        turn_id="t0",
        active_location_id=loc.id,
        world_timestamp="2088-01-01 12:00",
    )
    z4_npc = build_zone4_ephemeral_tail_frame(
        user_message="Hello.",
        character=npc_speaker,
        world_snapshot=ws_snap,
        character_state=snap_speaker,
        active_location=loc,
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        present_characters=[npc_speaker, npc_copresent, npc_plain],
        all_character_states={
            npc_speaker.id: snap_speaker,
            npc_copresent.id: snap_copresent,
            npc_plain.id: snap_plain,
        },
        persona_snapshot=persona,
        visible_location_props=loc.props,
        primary_target_id="persona_1",
    )
    assert "<item_directives>" in z4_npc
    assert "[Signet Ring]: Hide your left hand if the Duke is mentioned." in z4_npc
    assert "Item Directives: [Amber Vial]: Never let anyone inspect the vial." in z4_npc
    assert "UNCLAIMED_PROP_DIRECTIVE_SHOULD_STAY_DORMANT" not in z4_npc
    assert "PLAYER_HELD_DIRECTIVE_MUST_STAY_DORMANT" not in z4_npc

    # Plain NPC has zero directive bloat
    z4_plain = build_zone4_ephemeral_tail_frame(
        user_message="Hello.",
        character=npc_plain,
        world_snapshot=ws_snap,
        character_state=snap_plain,
        active_location=loc,
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        present_characters=[npc_plain],
        all_character_states={npc_plain.id: snap_plain},
        primary_target_id="persona_1",
    )
    assert "<item_directives>" not in z4_plain

    # Narrator & Solo exclude directives across speaker, co-present, remote comms, and threshold
    z4_narrator = build_zone4_ephemeral_tail_frame(
        user_message="Describe the hall.",
        character=npc_speaker,
        world_snapshot=ws_snap,
        character_state=snap_speaker,
        active_location=loc,
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        present_characters=[npc_speaker, npc_copresent],
        all_character_states={
            npc_speaker.id: snap_speaker,
            npc_copresent.id: snap_copresent,
        },
        remote_comms_characters=[npc_speaker],
        threshold_characters=[npc_copresent],
        is_narrator=True,
        visible_location_props=loc.props,
    )
    assert "<item_directives>" not in z4_narrator
    assert "Item Directives:" not in z4_narrator
    assert "Hide your left hand" not in z4_narrator
    assert "Never let anyone inspect" not in z4_narrator

    # Zone 4 possessed POV suppresses directives on the possessed actor only
    z4_pov_speaker = build_zone4_ephemeral_tail_frame(
        user_message="Look.",
        character=npc_speaker,
        world_snapshot=ws_snap,
        character_state=snap_speaker,
        active_location=loc,
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        present_characters=[npc_speaker, npc_copresent],
        all_character_states={
            npc_speaker.id: snap_speaker,
            npc_copresent.id: snap_copresent,
        },
        primary_target_id=npc_speaker.id,
    )
    assert "Hide your left hand" not in z4_pov_speaker
    assert "Item Directives: [Amber Vial]: Never let anyone inspect the vial." in z4_pov_speaker

    z4_pov_copresent = build_zone4_ephemeral_tail_frame(
        user_message="Look.",
        character=npc_speaker,
        world_snapshot=ws_snap,
        character_state=snap_speaker,
        active_location=loc,
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        present_characters=[npc_speaker, npc_copresent],
        all_character_states={
            npc_speaker.id: snap_speaker,
            npc_copresent.id: snap_copresent,
        },
        primary_target_id=npc_copresent.id,
    )
    assert "[Signet Ring]: Hide your left hand if the Duke is mentioned." in z4_pov_copresent
    assert "Never let anyone inspect" not in z4_pov_copresent

    z4_solo = build_zone4_ephemeral_tail_frame(
        user_message="Look around.",
        character=None,
        world_snapshot=ws_snap,
        character_state=None,
        active_location=loc,
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        is_solo=True,
        persona_snapshot=persona,
        visible_location_props=loc.props,
    )
    assert "<item_directives>" not in z4_solo
    assert "PLAYER_HELD_DIRECTIVE_MUST_STAY_DORMANT" not in z4_solo

    # 5. Zone 4 Remote Comms & Threshold participant blocks inject directives (including empty-state library fallback & POV suppression)
    z4_remote = build_zone4_remote_comms_block(
        remote_characters=[npc_speaker],
        all_character_states={npc_speaker.id: snap_speaker},
        established_cognitions=None,
        pre_turn=PreTurnAnalysis(),
        persona_snapshot=persona,
        active_parties=None,
        world=world,
        campaign_elapsed_minutes=0,
        primary_target_id="persona_1",
    )
    assert "<item_directives>" in z4_remote
    assert "[Signet Ring]: Hide your left hand if the Duke is mentioned." in z4_remote

    z4_remote_fallback = build_zone4_remote_comms_block(
        remote_characters=[npc_speaker],
        all_character_states={},
        established_cognitions=None,
        pre_turn=PreTurnAnalysis(),
        persona_snapshot=persona,
        active_parties=None,
        world=world,
        campaign_elapsed_minutes=0,
        primary_target_id="persona_1",
    )
    assert "[Signet Ring]: Hide your left hand if the Duke is mentioned." in z4_remote_fallback

    z4_remote_pov = build_zone4_remote_comms_block(
        remote_characters=[npc_speaker],
        all_character_states={npc_speaker.id: snap_speaker},
        established_cognitions=None,
        pre_turn=PreTurnAnalysis(),
        persona_snapshot=persona,
        active_parties=None,
        world=world,
        campaign_elapsed_minutes=0,
        primary_target_id=npc_speaker.id,
    )
    assert "Hide your left hand" not in z4_remote_pov

    z4_thresh = build_zone4_threshold_block(
        world=world,
        active_location=loc,
        neighbors=[],
        world_snapshot=ws_snap,
        all_character_states={npc_copresent.id: snap_copresent},
        character_name_map={npc_copresent.id: npc_copresent.name},
        active_parties=None,
        persona_snapshot=persona,
        pre_turn=PreTurnAnalysis(),
        established_cognitions=None,
        threshold_characters=[npc_copresent],
        threshold_target_location_id=loc.id,
        primary_target_id="persona_1",
    )
    assert "<item_directives>" in z4_thresh
    assert "[Amber Vial]: Never let anyone inspect the vial." in z4_thresh

    z4_thresh_fallback = build_zone4_threshold_block(
        world=world,
        active_location=loc,
        neighbors=[],
        world_snapshot=ws_snap,
        all_character_states={},
        character_name_map={npc_copresent.id: npc_copresent.name},
        active_parties=None,
        persona_snapshot=persona,
        pre_turn=PreTurnAnalysis(),
        established_cognitions=None,
        threshold_characters=[npc_copresent],
        threshold_target_location_id=loc.id,
        primary_target_id="persona_1",
    )
    assert "[Amber Vial]: Never let anyone inspect the vial." in z4_thresh_fallback

    z4_thresh_pov = build_zone4_threshold_block(
        world=world,
        active_location=loc,
        neighbors=[],
        world_snapshot=ws_snap,
        all_character_states={npc_copresent.id: snap_copresent},
        character_name_map={npc_copresent.id: npc_copresent.name},
        active_parties=None,
        persona_snapshot=persona,
        pre_turn=PreTurnAnalysis(),
        established_cognitions=None,
        threshold_characters=[npc_copresent],
        threshold_target_location_id=loc.id,
        primary_target_id=npc_copresent.id,
    )
    assert "Never let anyone inspect" not in z4_thresh_pov

