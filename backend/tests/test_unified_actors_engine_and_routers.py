"""Focused engine & router tests for Increment #1: Unified Actors & Per-Character Fog of War."""

from __future__ import annotations

from typing import Any

import pytest

from app.db.repository import CantinaRepository
from app.engine.affective import MechanicalTurnSignals, resolve_post_turn_care_state
from app.engine.clerk import pipeline as clerk_pipeline
from app.engine.clerk.actor_disclosures import apply_generalized_disclosures_and_gossip
from app.engine.clerk.episodic import compute_episodic_chunk_witnesses
from app.engine.context.lore_scope import did_character_witness_turn
from app.engine.gm_talk import _compute_branch_visibility
from app.engine.gm_tools import execute_gm_tool
from app.engine.llm_client import llm_client
from app.engine.parties import resolve_phase5_spatial_and_parties
from app.engine.phase1_pre.disclosures_and_dice import detect_persona_disclosures
from app.routers.campaign_routes.turn_exec.context_helpers import (
    compute_turn_setup_fow_state,
    resolve_pov_and_filter_participants,
)
from app.routers.campaign_routes.turn_exec.types import TurnExecutionContext
from app.schemas.actor_identity import (
    LEGACY_PLAYER_SENTINELS,
    is_controlled_actor,
    party_contains_controlled_actor,
)
from app.schemas.affective import AffectiveCareState, RelationalEdge
from app.schemas.character import (
    BaselinePsyche,
    CharacterDiscoveredState,
    CharacterWizardDraft,
    CognitionBlock,
    ItemInstance,
    MemoryShard,
    PersonaLoreEntry,
    VoiceAnchor,
)
from app.schemas.party import PartyActionSpec, PartyRecord, USER_PARTY_MEMBER_ID
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn import (
    CampaignWorldSettings,
    CharacterAgentDelta,
    PreTurnAnalysis,
    RelationalEventSpec,
    TurnSubmitRequest,
    WorldPostTurnDelta,
)
from app.schemas.world import (
    LocationEdgeDraft,
    LocationNodeDraft,
    LoreNode,
    WorldUpdatePayload,
)
from app.schemas.llm_tools import LlmToolCall
from tests.factories import seed_campaign, seed_character, seed_user, seed_world


def _npc_with_secret(
    repo: CantinaRepository,
    *,
    owner_id: str,
    world_id: str,
    name: str,
    secret_lore_id: str,
    secret_title: str,
    secret_kw: str,
    hidden_age: str = "37",
) -> Any:
    draft = CharacterWizardDraft(
        name=name,
        tagline="Operative",
        physical_appearance="Crisp coat.",
        core_persona="Sharp and observant.",
        initial_message=f"*{name} nods.*",
        age=hidden_age,
        age_is_secret=True,
        inventory=[
            ItemInstance(
                id=f"item_{secret_lore_id}",
                name="Ceramic Knife",
                is_secret=True,
                trigger_keywords=["ceramic knife"],
            )
        ],
        memory_shards=[
            MemoryShard(
                id=f"shard_{secret_lore_id}",
                title="Private Trauma",
                content="Vault code 9912",
                keywords=["9912"],
            )
        ],
        lore_entries=[
            PersonaLoreEntry(
                id=secret_lore_id,
                title=secret_title,
                content=f"{name} secretly worked for {secret_title}.",
                is_secret=True,
                trigger_keywords=[secret_kw],
            )
        ],
        voice_anchors=[VoiceAnchor(context="Neutral", snippet='"Keep it brief."')],
        baseline_psyche=BaselinePsyche(
            mood_label="Calmly alert",
            valence=0.05,
            arousal=0.35,
            core_drive="Protect old debts",
            core_fear="Betrayal",
            default_want="Assess",
            default_plan="Watch",
        ),
    )
    return repo.create_character_from_draft(draft, world_id=world_id, owner_id=owner_id)


def _seed_two_room_world(repo: CantinaRepository, owner_id: str) -> Any:
    return seed_world(
        repo,
        owner_id=owner_id,
        locations=[
            LocationNodeDraft(key="hub", name="Hub", summary="Hub", description="Hub.", is_starting_location=True),
            LocationNodeDraft(key="dock", name="Dock", summary="Dock", description="Dock."),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hub", to_key="dock", direction_label="Out", reverse_direction_label="In"
            )
        ],
    )


def test_sentinel_retirement_parties_and_appointments(empty_repo: CantinaRepository) -> None:
    """Parties & GM appointment tools use real persona actor IDs while honoring legacy 'user'/'player' fallback."""
    uid = seed_user(empty_repo, username="sent_u", display_name="Sent U").id
    world = _seed_two_room_world(empty_repo, uid)
    start_loc = next(l for l in world.locations if l.is_starting_location)
    other_loc = next(l for l in world.locations if l.id != start_loc.id)
    kira = seed_character(empty_repo, owner_id=uid, world_id=world.id, name="Kira Voss")
    camp = seed_campaign(empty_repo, owner_id=uid, world_id=world.id, character_id=kira.id)
    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert bundle is not None and bundle.campaign.persona_character_id
    pid = bundle.campaign.persona_character_id

    # 1. Party invite uses real persona_character_id (never USER_PARTY_MEMBER_ID)
    updated_parties, _, _ = resolve_phase5_spatial_and_parties(
        prior_parties=[],
        start_location_id=start_loc.id,
        new_player_location_id=start_loc.id,
        all_character_locations={kira.id: start_loc.id, pid: start_loc.id},
        cognitions={
            kira.id: CognitionBlock(feeling="Friendly", party_invite_decision="accept")
        },
        char_deltas={},
        valid_neighbor_ids=set(),
        is_narrator_turn=False,
        party_action=PartyActionSpec(kind="invite", target_character_ids=[kira.id]),
        turn_id="t_party_1",
        name_map={kira.id: kira.name},
        player_actor_id=pid,
        persona_character_id=pid,
    )
    assert len(updated_parties) == 1
    members = updated_parties[0].member_ids
    assert pid in members and kira.id in members
    assert USER_PARTY_MEMBER_ID not in members

    # 2. Legacy party with USER_PARTY_MEMBER_ID still recognized & disbands cleanly via controlled-actor matching
    legacy_party = PartyRecord(
        id="party_legacy",
        name="Old Guard",
        member_ids=[USER_PARTY_MEMBER_ID, kira.id],
        location_id=start_loc.id,
    )
    assert party_contains_controlled_actor(legacy_party.member_ids, persona_character_id=pid)
    disbanded_parties, _, _ = resolve_phase5_spatial_and_parties(
        prior_parties=[legacy_party],
        start_location_id=start_loc.id,
        new_player_location_id=start_loc.id,
        all_character_locations={kira.id: start_loc.id, pid: start_loc.id},
        cognitions={
            kira.id: CognitionBlock(feeling="Friendly", party_invite_decision="accept")
        },
        char_deltas={},
        valid_neighbor_ids=set(),
        is_narrator_turn=False,
        party_action=PartyActionSpec(kind="disband"),
        turn_id="t_party_2",
        name_map={kira.id: kira.name},
        player_actor_id=pid,
        persona_character_id=pid,
    )
    assert disbanded_parties == []

    # 3. CARE post-turn keys by real pov_actor_id when upgrading relational events targeting "player"
    prior_care = AffectiveCareState(
        active_emotion="default",
        outward_demeanor="Guarded",
        relations={
            pid: RelationalEdge(target_id=pid, warmth=0.25, trust=0.2, episodic_note="Initial"),
        },
    )
    updated_care, _ = resolve_post_turn_care_state(
        prior_care,
        psyche=kira.baseline_psyche,
        delta=CharacterAgentDelta(
            mood_label="Warm",
            affect_tone="warm",
            affect_intensity="mild",
            relational_events=[
                RelationalEventSpec(target="player", warmth_shift="mild_pos", note="Helped out")
            ],
        ),
        cognition_impulse=None,
        signals=MechanicalTurnSignals(),
        turn_elapsed_minutes=5,
        target_elapsed_minutes=10,
        self_id=kira.id,
        self_name=kira.name,
        persona_name="Player",
        allowed_target_ids={pid},
        character_name_map={kira.id: kira.name},
        primary_target_id=pid,
    )
    assert pid in updated_care.relations
    assert updated_care.relations[pid].warmth > 0.25
    assert "user" not in updated_care.relations
    assert "player" not in updated_care.relations

    # 4. GM appointment proposal tool resolves "player" token into real character attendee
    import asyncio

    vis = _compute_branch_visibility(bundle)
    res_dict, _, prop = asyncio.run(
        execute_gm_tool(
            empty_repo,
            bundle=bundle,
            vis=vis,
            base_world_ids=set(),
            call=LlmToolCall(
                id="tc_appt",
                name="propose_movement_plan",
                arguments={
                    "unit_kind": "character",
                    "unit_id_or_name": "Kira Voss",
                    "action": "set",
                    "mode": "routine",
                    "appointments": [
                        {
                            "location_id": other_loc.name,
                            "scheduled_arrival_at": "2094-11-15 14:00",
                            "meeting_with": ["player"],
                        }
                    ],
                },
            ),
            emitted_proposals=[],
        )
    )
    assert res_dict["status"] == "proposal_ready"
    assert prop is not None and prop.draft is not None
    assert prop.draft.appointments[0].meeting_with[0].kind == "character"
    assert prop.draft.appointments[0].meeting_with[0].id == pid


def test_pov_witness_and_episodic_chunks(empty_repo: CantinaRepository) -> None:
    """turn.pov_actor_id is always recorded as witness and scopes episodic witness checks."""
    uid = seed_user(empty_repo, username="wit_u", display_name="Wit U").id
    world = _seed_two_room_world(empty_repo, uid)
    start_loc = next(l for l in world.locations if l.is_starting_location)
    other_loc = next(l for l in world.locations if l.id != start_loc.id)
    kira = seed_character(empty_repo, owner_id=uid, world_id=world.id, name="Kira")
    nyx = seed_character(empty_repo, owner_id=uid, world_id=world.id, name="Nyx")
    camp = empty_repo.create_campaign(
        name="Wit Camp",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, nyx.id],
        character_locations={kira.id: start_loc.id, nyx.id: other_loc.id},
        owner_id=uid,
    )
    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert bundle is not None and bundle.campaign.persona_character_id
    persona_id = bundle.campaign.persona_character_id
    t0 = bundle.active_branch_turns[-1]

    # Turn 1 from persona_id POV with Kira co-present and Nyx absent in other_loc
    t1 = empty_repo.save_turn_node(
        turn_id="t_pov_1",
        campaign_id=camp.id,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message="Quiet toast.",
        actor_id=kira.id,
        pov_actor_id=persona_id,
        raw_prose='*Kira raises a glass.*',
        cognition=CognitionBlock(feeling="Calm"),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "t_pov_1"}),
        character_state=bundle.character_states[kira.id].model_copy(update={"turn_id": "t_pov_1"}),
        extra_character_states=[
            bundle.character_states[nyx.id].model_copy(
                update={"turn_id": "t_pov_1", "current_location_id": other_loc.id}
            )
        ],
        recalled_items=[],
    )
    # Turn 2 after POV switch to Kira, while persona_id & Nyx are in other_loc
    t2 = empty_repo.save_turn_node(
        turn_id="t_pov_2",
        campaign_id=camp.id,
        parent_turn_id=t1.id,
        depth_index=2,
        user_message="Kira reflects alone.",
        actor_id="__solo__",
        pov_actor_id=kira.id,
        raw_prose="*Rain streaks the window.*",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t1.world_snapshot.model_copy(update={"turn_id": "t_pov_2", "active_location_id": start_loc.id}),
        character_state=bundle.character_states[kira.id].model_copy(update={"turn_id": "t_pov_2"}),
        extra_character_states=[
            bundle.character_states[persona_id].model_copy(
                update={"turn_id": "t_pov_2", "current_location_id": other_loc.id}
            ),
            bundle.character_states[nyx.id].model_copy(
                update={"turn_id": "t_pov_2", "current_location_id": other_loc.id}
            ),
        ],
        recalled_items=[],
    )

    assert did_character_witness_turn(t1, persona_id) is True
    assert did_character_witness_turn(t1, nyx.id) is False
    assert did_character_witness_turn(t2, kira.id) is True
    assert did_character_witness_turn(t2, persona_id) is False
    assert set(compute_episodic_chunk_witnesses([t1])) == {persona_id, kira.id}
    assert compute_episodic_chunk_witnesses([t2]) == [kira.id]


@pytest.mark.asyncio
async def test_per_character_fow_turn_updates_and_gm_scoping(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Clerk updates FoW strictly per witness/POV on travel & secret gossip; Player vs GM Mode scopes cleanly."""
    uid = seed_user(empty_repo, username="fow_u", display_name="FoW U").id
    world = seed_world(
        empty_repo,
        owner_id=uid,
        locations=[
            LocationNodeDraft(key="hub", name="Neon Atrium", summary="Hub", description="Hub.", is_starting_location=True),
            LocationNodeDraft(key="dock", name="Back Alley", summary="Dock", description="Dock."),
            LocationNodeDraft(key="vault", name="Cryo Vault", summary="Vault", description="Vault."),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hub", to_key="dock", direction_label="Out back", reverse_direction_label="Inside"
            ),
            LocationEdgeDraft(
                from_key="dock",
                to_key="vault",
                direction_label="Hidden Hatch",
                reverse_direction_label="Up ladder",
                is_secret=True,
            ),
        ],
    )
    by_name = {loc.name: loc for loc in world.locations}
    hub, dock, vault = by_name["Neon Atrium"], by_name["Back Alley"], by_name["Cryo Vault"]
    sec_edge = next(e for e in world.edges if e.is_secret and e.from_location_id == dock.id)

    vault_with_lore = vault.model_copy(
        update={
            "lore_nodes": [
                LoreNode(
                    id="lore_vault_sec",
                    world_id=world.id,
                    location_id=vault.id,
                    title="Project Chimera",
                    category="secret",
                    content="Cryo Vault houses Chimera.",
                    entity_tags=["Project Chimera"],
                )
            ]
        }
    )
    world = empty_repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=world.name,
            global_rules=world.global_rules,
            locations=[hub, dock, vault_with_lore],
            edges=world.edges,
        ),
        owner_id=uid,
    )
    by_name = {loc.name: loc for loc in world.locations}
    hub, dock, vault = by_name["Neon Atrium"], by_name["Back Alley"], by_name["Cryo Vault"]
    sec_edge = next(e for e in world.edges if e.is_secret and e.from_location_id == dock.id)
    vault_lore_id = vault.lore_nodes[0].id
    kira = seed_character(empty_repo, owner_id=uid, world_id=world.id, name="Kira")
    nyx = seed_character(empty_repo, owner_id=uid, world_id=world.id, name="Nyx")
    persona = empty_repo.create_persona(PersonaCreatePayload(name="Vex Player"), owner_id=uid)
    camp = empty_repo.create_campaign(
        name="FoW Camp",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, nyx.id],
        character_locations={kira.id: hub.id, nyx.id: vault.id},
        persona_id=persona.id,
        owner_id=uid,
    )
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert b0 is not None and b0.campaign.persona_character_id
    pid = b0.campaign.persona_character_id
    t0 = b0.active_branch_turns[-1]

    # Seed Kira's pre-existing private knowledge on t0 before Turn 1
    kira_disc = CharacterDiscoveredState(
        visited_location_ids=[hub.id, dock.id],
        revealed_edge_ids=[sec_edge.id],
        revealed_lore_ids=[vault_lore_id],
        met_character_ids=[pid],
    )
    kira_t0 = b0.character_states[kira.id].model_copy(update={"discovered_state": kira_disc})
    empty_repo.update_turn_post_clerk(
        turn_id=t0.id,
        post_turn=t0.post_turn or WorldPostTurnDelta(elapsed_minutes=0),
        updated_world_snapshot=t0.world_snapshot,
        updated_character_state=kira_t0,
        extra_character_states=[b0.character_states[nyx.id], b0.character_states[pid]],
        updated_persona_turn_state=b0.current_persona_turn_state,
    )
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert b0 is not None
    t0 = b0.active_branch_turns[-1]

    # Turn 1: Persona + Kira travel Hub -> Dock; Kira gossips sec_edge + vault_lore_id in dialogue
    kira_st = b0.character_states[kira.id].model_copy(
        update={"turn_id": "t_fow_1", "current_location_id": dock.id, "discovered_state": kira_disc}
    )
    nyx_st = b0.character_states[nyx.id].model_copy(update={"turn_id": "t_fow_1", "current_location_id": vault.id})
    t1 = empty_repo.save_turn_node(
        turn_id="t_fow_1",
        campaign_id=camp.id,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message="Let's head to Back Alley. Tell me what you know.",
        actor_id=kira.id,
        pov_actor_id=pid,
        raw_prose='*Kira glances at the floor.* "The hidden hatch to Cryo Vault ties to Project Chimera."',
        cognition=CognitionBlock(feeling="Guarded"),
        pre_turn=PreTurnAnalysis(spatial_intent="move_known", target_location_id=dock.id),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "t_fow_1", "active_location_id": dock.id}),
        character_state=kira_st,
        extra_character_states=[
            nyx_st,
            b0.character_states[pid].model_copy(update={"turn_id": "t_fow_1", "current_location_id": dock.id}),
        ],
        recalled_items=[],
    )

    async def mock_clerk(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=5, transition_type="travel", new_location_id=dock.id)
        if response_model is CharacterAgentDelta:
            return CharacterAgentDelta(mood_label="Alert")
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", mock_clerk)
    await clerk_pipeline.run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=kira,
        completed_turn=t1,
        active_location=hub,
        neighbors=[nb for nb in b0.neighbor_locations],
        present_characters=[kira],
        all_participants=[kira, nyx],
    )
    b1 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert b1 is not None
    pov_disc = b1.character_states[pid].discovered_state
    nyx_disc = b1.character_states[nyx.id].discovered_state
    assert dock.id in pov_disc.visited_location_ids
    assert sec_edge.id in pov_disc.revealed_edge_ids
    assert vault_lore_id in pov_disc.revealed_lore_ids
    assert kira.id in pov_disc.met_character_ids
    assert dock.id not in nyx_disc.visited_location_ids
    assert kira.id not in nyx_disc.met_character_ids

    # turn_exec helpers filter out campaign_persona & scope Player vs GM Mode FoW
    ctx = TurnExecutionContext(
        campaign_id=camp.id,
        req=TurnSubmitRequest(user_message="Check exits."),
        repo=empty_repo,
        campaign=b1.campaign,
        owner_id=uid,
        world=world,
        branch_turns=b1.active_branch_turns,
        parent_turn=b1.active_branch_turns[-1],
        valid_turn_ids={t.id for t in b1.active_branch_turns},
        primary_character=kira,
        persona_snapshot=b1.campaign.persona_snapshot,
        active_location=dock,
        location_changed=False,
    )
    p_char_id, pov_id, pov_rec, filtered = resolve_pov_and_filter_participants(ctx, [pid, kira.id, nyx.id])
    ctx.persona_character_id = p_char_id
    ctx.pov_actor_id = pov_id
    ctx.pov_actor_record = pov_rec
    assert p_char_id == pid and pov_id == pid and pov_rec is not None and pov_rec.id == pid
    assert all(c.character_scope != "campaign_persona" and not is_controlled_actor(c.id, p_char_id, pov_id) for c in filtered)
    rev_edges_p, vis_locs_p, met_chars_p = compute_turn_setup_fow_state(ctx)
    assert sec_edge.id in rev_edges_p
    assert dock.id in vis_locs_p
    assert kira.id in met_chars_p
    assert ctx.pov_discovered_state is not None
    assert vault_lore_id in ctx.pov_discovered_state.revealed_lore_ids

    # Switch POV to Nyx (never visited dock / sec_edge): Player Mode sees [] while GM Mode sees omniscient
    with empty_repo._connect() as conn:
        conn.execute(
            "UPDATE campaigns SET active_pov_actor_id = ? WHERE id = ?",
            (nyx.id, camp.id),
        )
        conn.commit()
    nyx_bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert nyx_bundle is not None
    vis_player = _compute_branch_visibility(nyx_bundle)
    assert vis_player.unlock_lore is False
    assert sec_edge.id not in vis_player.revealed_edge_ids
    assert dock.id not in vis_player.visited_location_ids
    # Former Persona becomes visible as an AI cast member when switched to Nyx, while Nyx is excluded as active POV
    assert pid in vis_player.visible_character_ids
    assert nyx.id not in vis_player.visible_character_ids

    empty_repo.update_campaign_world_settings(camp.id, CampaignWorldSettings(unlock_lore=True), owner_id=uid)
    gm_bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert gm_bundle is not None
    vis_gm = _compute_branch_visibility(gm_bundle)
    assert vis_gm.unlock_lore is True
    assert any(e.id == sec_edge.id for e in gm_bundle.visible_edges)
    assert dock.id in vis_gm.loc_by_id


def test_generalized_speaker_secret_disclosures_and_gossip(empty_repo: CantinaRepository) -> None:
    """Speaking NPC secret mentions disclose to co-present listeners & active POV and propagate via gossip."""
    uid = seed_user(empty_repo, username="gossip_u", display_name="Gossip U").id
    world = _seed_two_room_world(empty_repo, uid)
    start_loc = next(l for l in world.locations if l.is_starting_location)
    other_loc = next(l for l in world.locations if l.id != start_loc.id)

    kira = _npc_with_secret(
        empty_repo,
        owner_id=uid,
        world_id=world.id,
        name="Kira",
        secret_lore_id="lore_syn",
        secret_title="Syndicate Courier",
        secret_kw="syndicate courier",
    )
    mara = seed_character(empty_repo, owner_id=uid, world_id=world.id, name="Mara")
    zara = seed_character(empty_repo, owner_id=uid, world_id=world.id, name="Zara")
    persona = empty_repo.create_persona(PersonaCreatePayload(name="Renn"), owner_id=uid)
    camp = empty_repo.create_campaign(
        name="Gossip Camp",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, mara.id, zara.id],
        character_locations={kira.id: start_loc.id, mara.id: start_loc.id, zara.id: other_loc.id},
        persona_id=persona.id,
        owner_id=uid,
    )
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert b0 is not None and b0.campaign.persona_character_id
    pid = b0.campaign.persona_character_id

    # 1. Kira reveals her own secret lore_syn while Mara + POV Renn are in the room (Zara is absent)
    states1, _, gossip1 = apply_generalized_disclosures_and_gossip(
        turn_id="t_disc_1",
        raw_prose='*Kira lowers her voice.* "Back when I was a Syndicate Courier, nobody left alive."',
        present_characters=[kira, mara],
        all_participants=[kira, mara, zara],
        character_states=dict(b0.character_states),
        pov_actor_id=pid,
        persona_character_id=pid,
        persona_snapshot=b0.campaign.persona_snapshot,
        current_player_state=b0.current_persona_turn_state,
        player_revealed_keys=[],
        speaker_id=kira.id,
    )
    assert gossip1 == []
    assert "lore_syn" in states1[mara.id].actor_disclosures.get(kira.id, [])
    assert "lore_syn" in states1[pid].actor_disclosures.get(kira.id, [])
    assert "lore_syn" not in states1[zara.id].actor_disclosures.get(kira.id, [])
    assert states1[mara.id].actor_disclosure_provenance[kira.id]["lore_syn"]["learned_from"] == kira.id
    assert not any(k in LEGACY_PLAYER_SENTINELS for k in states1[mara.id].actor_disclosures)

    # 2. Mara later gossips Kira's secret to Zara (with Kira absent) -> PersonaGossipEvent + learned_from Mara
    states2, _, gossip2 = apply_generalized_disclosures_and_gossip(
        turn_id="t_disc_2",
        raw_prose='*Mara leans across the booth.* "Word is Kira ran as a Syndicate Courier in Sector 4."',
        present_characters=[mara, zara],
        all_participants=[kira, mara, zara],
        character_states=states1,
        pov_actor_id=pid,
        persona_character_id=pid,
        persona_snapshot=b0.campaign.persona_snapshot,
        current_player_state=b0.current_persona_turn_state,
        player_revealed_keys=[],
        speaker_id=mara.id,
    )
    assert "lore_syn" in states2[zara.id].actor_disclosures.get(kira.id, [])
    assert states2[zara.id].actor_disclosure_provenance[kira.id]["lore_syn"]["learned_from"] == mara.id
    assert len(gossip2) == 1
    assert gossip2[0].source_character_id == mara.id
    assert gossip2[0].recipient_character_id == zara.id
    assert gossip2[0].trait_key == "lore_syn"

    # 3. Active POV Kira discloses secret age + secret ItemInstance in user_message (memory_shards never unlocked)
    user_msg = 'I am 37 years old, carry a ceramic knife, and remember 9912.'
    revealed_keys = detect_persona_disclosures(
        user_message=user_msg,
        persona_snapshot=b0.campaign.persona_snapshot,
        already_unlocked_keys=set(),
        present_characters_count=1,
        mode="token_matching",
        subject_character=kira,
        subject_state=states2[kira.id],
    )
    assert set(revealed_keys) == {"age", "item_lore_syn"}
    assert "shard_lore_syn" not in revealed_keys

    states3, _, _ = apply_generalized_disclosures_and_gossip(
        turn_id="t_disc_3",
        raw_prose='*Kira taps the table.* "Remember 9912 if anything goes sideways."',
        present_characters=[mara],
        all_participants=[kira, mara, zara],
        character_states=states2,
        pov_actor_id=kira.id,
        persona_character_id=pid,
        persona_snapshot=b0.campaign.persona_snapshot,
        current_player_state=b0.current_persona_turn_state,
        player_revealed_keys=revealed_keys,
        speaker_id=kira.id,
    )
    mara_kira_disc = states3[mara.id].actor_disclosures.get(kira.id, [])
    assert {"age", "item_lore_syn"} <= set(mara_kira_disc)
    assert "shard_lore_syn" not in mara_kira_disc
    assert states3[mara.id].actor_disclosure_provenance[kira.id]["age"]["learned_from"] == kira.id
    assert states3[mara.id].actor_disclosure_provenance[kira.id]["item_lore_syn"]["learned_from"] == kira.id
    # Absent Zara did NOT receive Kira's direct POV disclosure
    assert "age" not in states3[zara.id].actor_disclosures.get(kira.id, [])
    assert "item_lore_syn" not in states3[zara.id].actor_disclosures.get(kira.id, [])
