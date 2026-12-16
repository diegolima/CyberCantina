"""Engine and REST router tests for Increment #3: Live Viewpoint Switching & Handover."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
import pytest

from app import main as main_module
from app.auth import get_current_user
from app.db.repository import CantinaRepository
from app.engine.char_agent.prompt_helpers import finalize_character_agent_delta
from app.engine.clerk.actor_disclosures import snapshot_preservation_fields
from app.engine.gm_talk import _compute_branch_visibility
from app.engine.gm_talk.context_builder import _build_gm_world_scene_and_party_blocks
from app.engine.llm_client import llm_client
from app.engine.movement import advance_all_offscreen_movements_with_appointments
from app.engine.parties.intent_signals import resolve_character_travel_intent_enum
from app.engine.pov_handover import (
    _format_witnessed_turn_for_actor,
    _HandoverSynthesisLLMOutput,
)
from app.schemas.character import (
    BaselinePsyche,
    CharacterStateSnapshot,
    CharacterWizardDraft,
    CognitionBlock,
    VoiceAnchor,
)
from app.schemas.party import MovementPlan, RouteStop
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn import (
    CampaignWorldSettings,
    CharacterAgentDelta,
    PreTurnAnalysis,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft
from app.wizards.persona_profile_wizard import _AutonomousProfileLLMOutput
from tests.factories import seed_user, seed_world


def _authed_client(
    repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch, user_id: str
) -> TestClient:
    user = repo.get_user_by_id(user_id)
    assert user is not None
    monkeypatch.setattr("app.routers.campaigns.get_repo", lambda: repo)
    monkeypatch.setattr("app.routers.personas.get_repo", lambda: repo)
    main_module.app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(main_module.app)


def _seed_npc(repo: CantinaRepository, owner_id: str, world_id: str, name: str) -> Any:
    return repo.create_character_from_draft(
        CharacterWizardDraft(
            name=name,
            tagline="Seasoned operative",
            physical_appearance="Lean silhouette.",
            core_persona="Pragmatic and sharp.",
            initial_message=f"*{name} nods.*",
            voice_anchors=[VoiceAnchor(context="Neutral", snippet='"Stay sharp."')],
            baseline_psyche=BaselinePsyche(
                mood_label="Alert",
                valence=0.05,
                arousal=0.35,
                core_drive="Survive",
                core_fear="Exposure",
                default_want="Watch the door",
                default_plan="Stay observant",
            ),
        ),
        world_id=world_id,
        owner_id=owner_id,
    )


def test_pov_candidates_handover_cache_refine_and_switch(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Candidates, cached synthesis, stateless refine, inline Persona setup, and atomic POV switch work end-to-end."""
    u = seed_user(empty_repo, username="pov_u", display_name="POV U")
    world = seed_world(
        empty_repo,
        owner_id=u.id,
        locations=[
            LocationNodeDraft(key="bar", name="Neon Cantina", summary="Bar", description="Bar.", is_starting_location=True),
            LocationNodeDraft(key="dock", name="Cargo Dock", summary="Dock", description="Dock."),
            LocationNodeDraft(key="vault", name="Hidden Vault", summary="Vault", description="Vault."),
        ],
        edges=[
            LocationEdgeDraft(from_key="bar", to_key="dock", direction_label="East", reverse_direction_label="West"),
            LocationEdgeDraft(from_key="dock", to_key="vault", direction_label="Hatch", reverse_direction_label="Ladder", is_secret=True),
        ],
    )
    by_name = {loc.name: loc for loc in world.locations}
    bar, dock, vault = by_name["Neon Cantina"], by_name["Cargo Dock"], by_name["Hidden Vault"]

    kira = _seed_npc(empty_repo, u.id, world.id, "Kira")
    vex_distant = _seed_npc(empty_repo, u.id, world.id, "Vex Distant")
    retired_npc = _seed_npc(empty_repo, u.id, world.id, "Retired NPC")
    unmet_secret = _seed_npc(empty_repo, u.id, world.id, "Secret Operative")
    persona = empty_repo.create_persona(
        PersonaCreatePayload(name="Renn Player", persona_bio="Ex-courier with sharp eyes."),
        owner_id=u.id,
    )
    camp = empty_repo.create_campaign(
        name="Ensemble Switch",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, vex_distant.id, retired_npc.id, unmet_secret.id],
        character_locations={
            kira.id: bar.id,
            vex_distant.id: dock.id,
            retired_npc.id: bar.id,
            unmet_secret.id: vault.id,
        },
        persona_id=persona.id,
        owner_id=u.id,
    )
    empty_repo.retire_campaign_character(camp.id, retired_npc.id, owner_id=u.id)
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
    assert b0 is not None and b0.campaign.persona_character_id
    persona_char_id = b0.campaign.persona_character_id
    t0 = b0.active_branch_turns[-1]

    # Seed Vex in-transit mid-leg + NPC party; save Turn 1 witnessed by Persona + Kira (NOT unmet_secret)
    vex_plan = MovementPlan(
        mode="manual",
        target_location_ids=[bar.id],
        route_stops=[RouteStop(location_id=bar.id)],
        in_transit=True,
        in_transit_from_location_id=dock.id,
        in_transit_to_location_id=bar.id,
    )
    t1 = empty_repo.save_turn_node(
        turn_id="t_pov_sw_1",
        campaign_id=camp.id,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message="Kira, cover the hatch while we wait.",
        actor_id=kira.id,
        pov_actor_id=persona_char_id,
        raw_prose='*Kira checks her sidearm.* "Got your back, Renn."',
        cognition=CognitionBlock(feeling="Alert"),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "t_pov_sw_1"}),
        character_state=b0.character_states[kira.id].model_copy(update={"turn_id": "t_pov_sw_1"}),
        extra_character_states=[
            b0.character_states[persona_char_id].model_copy(update={"turn_id": "t_pov_sw_1"}),
            b0.character_states[vex_distant.id].model_copy(
                update={"turn_id": "t_pov_sw_1", "current_location_id": dock.id, "movement_plan": vex_plan}
            ),
            b0.character_states[unmet_secret.id].model_copy(
                update={"turn_id": "t_pov_sw_1", "current_location_id": vault.id}
            ),
        ],
        recalled_items=[],
    )

    client = _authed_client(empty_repo, monkeypatch, u.id)
    try:
        # 1. Candidates exclude retired NPC and detect missing outgoing Persona Autonomous Profile
        r_cand = client.get(f"/api/campaigns/{camp.id}/pov/candidates")
        assert r_cand.status_code == 200, r_cand.text
        c_body = r_cand.json()
        assert c_body["outgoing_is_persona"] is True
        assert c_body["outgoing_persona_has_minimum_profile"] is False
        cand_ids = {c["actor_id"] for c in c_body["candidates"]}
        assert {persona_char_id, kira.id, vex_distant.id} <= cand_ids
        assert retired_npc.id not in cand_ids
        vex_entry = next(c for c in c_body["candidates"] if c["actor_id"] == vex_distant.id)
        assert vex_entry["is_in_transit"] is True

        # Disable gm_tools to verify handover/refine endpoints stay completely decoupled from GM Talk
        empty_repo.update_campaign_world_settings(
            camp.id, CampaignWorldSettings(gm_tools_enabled=False), owner_id=u.id
        )

        # 2. Switch rejected (409) until outgoing Persona completes Autonomous Profile
        r_denied = client.post(
            f"/api/campaigns/{camp.id}/pov/switch",
            json={"target_actor_id": vex_distant.id, "skip_handover": True},
        )
        assert r_denied.status_code == 409

        # 3. Synthesize handover (cached on repeat) + spoiler-safe unmet NPC exclusion
        llm_calls: list[str] = []

        async def mock_structured(
            messages: list[dict[str, str]],
            response_model: type[Any],
            **kwargs: Any,
        ) -> Any:
            llm_calls.append(response_model.__name__)
            assert kwargs.get("required_properties") is not None
            user_txt = messages[-1]["content"]
            if response_model is _HandoverSynthesisLLMOutput:
                assert unmet_secret.id not in user_txt
                assert "Hidden Vault" not in user_txt
                return _HandoverSynthesisLLMOutput(
                    mood_label="Steady trust",
                    valence=0.25,
                    arousal=0.4,
                    active_want="Watch the Cantina back door with Kira.",
                    active_plan="Stay beside Kira near the bar.",
                    bonds=[
                        {
                            "target_actor_id": kira.id,
                            "warmth": 0.45,
                            "trust": 0.55,
                            "respect": 0.5,
                            "grievance": 0.0,
                            "obligation": 0.1,
                            "relationship_note": "Shared watch at Neon Cantina.",
                        },
                        {
                            "target_actor_id": unmet_secret.id,  # must be filtered out!
                            "warmth": 0.9,
                            "trust": 0.9,
                            "respect": 0.9,
                            "grievance": 0.0,
                            "obligation": 0.0,
                            "relationship_note": "Spoiler leak",
                        },
                    ],
                )
            if response_model is _AutonomousProfileLLMOutput:
                return _AutonomousProfileLLMOutput(
                    core_persona="Methodical ex-courier who keeps exits mapped.",
                    communication_style=["clipped cadence", "steady eye contact"],
                    personality_traits=["cautious", "observant"],
                    moral_code=["Protect partners in the field"],
                    quirks_flaws=["Drums two fingers on tables"],
                    mood_label="Calmly alert",
                    valence=0.1,
                    arousal=0.35,
                    core_drive="Survive without losing allies.",
                    core_fear="Walk into a trap.",
                    default_want="Hold the room.",
                    default_plan="Observe before acting.",
                )
            raise AssertionError(response_model)

        monkeypatch.setattr(llm_client, "complete_structured", mock_structured)

        r_syn1 = client.post(f"/api/campaigns/{camp.id}/pov/handover-synthesize", json={})
        assert r_syn1.status_code == 200, r_syn1.text
        syn1 = r_syn1.json()
        assert syn1["cached"] is False
        assert syn1["turn_id"] == t1.id
        bond_ids = {b["target_actor_id"] for b in syn1["draft"]["bonds"]}
        assert kira.id in bond_ids and unmet_secret.id not in bond_ids

        r_syn2 = client.post(f"/api/campaigns/{camp.id}/pov/handover-synthesize", json={})
        assert r_syn2.status_code == 200
        assert r_syn2.json()["cached"] is True
        assert llm_calls == ["_HandoverSynthesisLLMOutput"]

        # 4. Stateless refine handover + campaign Autonomous Profile draft & save (with save_to_master=True)
        r_ref = client.post(
            f"/api/campaigns/{camp.id}/pov/handover-refine",
            json={"draft": syn1["draft"], "director_note": "Make Renn distrustful right now."},
        )
        assert r_ref.status_code == 200, r_ref.text
        assert empty_repo.list_all_gm_messages(camp.id) == []

        r_ap_draft = client.post(
            f"/api/campaigns/{camp.id}/pov/persona-autonomous-profile/draft",
            json={"director_note": "Emphasize calm courier instincts."},
        )
        assert r_ap_draft.status_code == 200, r_ap_draft.text
        drafted_prof = r_ap_draft.json()["profile"]

        r_ap_save = client.put(
            f"/api/campaigns/{camp.id}/pov/persona-autonomous-profile",
            json={"autonomous_profile": drafted_prof, "save_to_master": True},
        )
        assert r_ap_save.status_code == 200, r_ap_save.text
        master_after = empty_repo.get_persona(persona.id, owner_id=u.id)
        assert master_after is not None and master_after.autonomous_profile is not None

        # 5. Switch POV -> Vex Distant (mid-transit, cautious outgoing stance, cut mode)
        draft_payload = dict(syn1["draft"])
        draft_payload["autonomy_stance"] = "cautious"
        r_switch = client.post(
            f"/api/campaigns/{camp.id}/pov/switch",
            json={
                "target_actor_id": vex_distant.id,
                "handover_draft": draft_payload,
                "autonomy_stance": "cautious",
                "replay_mode": "cut",
            },
        )
        assert r_switch.status_code == 200, r_switch.text
        sw = r_switch.json()
        assert sw["campaign"]["active_pov_actor_id"] == vex_distant.id
        assert sw["campaign"]["pov_replay_mode"] == "cut"
        assert sw["campaign"]["pov_cut_anchor_turn_id"] == t1.id
        assert sw["active_location"]["id"] == dock.id
        assert sw["character_states"][vex_distant.id]["paused_transit_from_location_id"] == dock.id
        assert sw["character_states"][persona_char_id]["autonomy_stance"] == "cautious"
        assert sw["character_states"][persona_char_id]["handover_seeded_at_turn_id"] == t1.id
        assert sw["character_states"][persona_char_id]["active_want"] == syn1["draft"]["active_want"]

        # GM Talk immediately knows active_pov_actor_id is Vex Distant while Renn is AI-controlled
        b_sw = empty_repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
        assert b_sw is not None
        vis = _compute_branch_visibility(b_sw)
        _, _, gm_party_block = _build_gm_world_scene_and_party_blocks(world, b_sw, vis)
        assert "Active Controlled POV (Currently Played by User): Vex Distant" in gm_party_block
        assert "Campaign Persona (Currently AI-Controlled NPC): Renn Player" in gm_party_block

        # Switching POV -> next turn executes under Vex Distant POV and leaves Renn in cautious stance
        async def fake_stream_chat(*_a: Any, **_kw: Any) -> Any:
            yield "*Vex scans the quiet cargo bays alone.*"

        async def fake_turn_structured(
            _messages: list[dict[str, str]], response_model: type[Any], **_kw: Any
        ) -> Any:
            if response_model.__name__ in ("PreTurnLLMOutput", "PreTurnWithRoutingLLMOutput"):
                return response_model()
            if response_model.__name__ == "WorldPostTurnDelta":
                return response_model(elapsed_minutes=4, transition_type="stay")
            if response_model.__name__ == "CharacterAgentDelta":
                return response_model(mood_label="Steady")
            return response_model()

        monkeypatch.setattr(llm_client, "stream_chat", fake_stream_chat)
        monkeypatch.setattr(llm_client, "complete_structured", fake_turn_structured)
        monkeypatch.setattr("app.engine.phase3_actor.llm_client.stream_chat", fake_stream_chat)
        monkeypatch.setattr("app.engine.phase1_pre.llm_client.complete_structured", fake_turn_structured)
        monkeypatch.setattr("app.engine.phase5_clerk.llm_client.complete_structured", fake_turn_structured)

        r_t2 = client.post(
            f"/api/campaigns/{camp.id}/turns",
            json={"user_message": "Check the cargo manifest by the gantry."},
        )
        assert r_t2.status_code == 200, r_t2.text
        t2_bundle = r_t2.json()
        assert t2_bundle["active_branch_turns"][-1]["pov_actor_id"] == vex_distant.id
        assert t2_bundle["character_states"][persona_char_id]["autonomy_stance"] == "cautious"
    finally:
        main_module.app.dependency_overrides.clear()


def test_cautious_autonomy_stance_enforcement_and_preservation(
    empty_repo: CantinaRepository,
) -> None:
    """cautious stance holds position in offscreen movement/intent/char_agent and survives snapshot rebuilds."""
    u = seed_user(empty_repo, username="caut_u", display_name="Caut U")
    world = seed_world(
        empty_repo,
        owner_id=u.id,
        locations=[
            LocationNodeDraft(key="bar", name="Bar", summary="Bar", description="Bar.", is_starting_location=True),
            LocationNodeDraft(key="dock", name="Dock", summary="Dock", description="Dock."),
        ],
        edges=[
            LocationEdgeDraft(from_key="bar", to_key="dock", direction_label="Out", reverse_direction_label="In")
        ],
    )
    by_name = {loc.name: loc for loc in world.locations}
    bar, dock = by_name["Bar"], by_name["Dock"]
    cautious_npc = _seed_npc(empty_repo, u.id, world.id, "Cautious NPC")
    other_npc = _seed_npc(empty_repo, u.id, world.id, "Other NPC")

    plan = MovementPlan(
        mode="manual",
        status="moving",
        target_location_ids=[dock.id],
        route_stops=[RouteStop(location_id=dock.id)],
    )
    caut_st = CharacterStateSnapshot(
        turn_id="t_caut",
        character_id=cautious_npc.id,
        current_location_id=bar.id,
        mood_label="Alert",
        active_want="Watch",
        active_plan="Wait",
        movement_plan=plan,
        autonomy_stance="cautious",
        handover_seeded_at_turn_id="t_0",
    )
    # 1. snapshot_preservation_fields retains autonomy_stance & handover_seeded_at_turn_id
    preserved = snapshot_preservation_fields(caut_st)
    assert preserved["autonomy_stance"] == "cautious"
    assert preserved["handover_seeded_at_turn_id"] == "t_0"

    # 2. Travel intent suppresses excused departure when cautious & player not moving
    intent = resolve_character_travel_intent_enum(
        cautious_npc.id,
        (),
        bar.id,
        player_moving=False,
        is_narrator=False,
        pre_turn=PreTurnAnalysis(),
        choice_resolution=None,
        character_state=caut_st,
        world_edges=world.edges,
        valid_location_ids={bar.id, dock.id},
    )
    assert intent is None

    # 3. Offscreen movement skips cautious unit so they hold position at Bar
    adv = advance_all_offscreen_movements_with_appointments(
        parties=(),
        character_states={cautious_npc.id: caut_st},
        character_names={cautious_npc.id: cautious_npc.name},
        edges=world.edges,
        locations=world.locations,
        start_player_location_id=bar.id,
        new_player_location_id=bar.id,
        elapsed_minutes=15.0,
        player_actor_id=other_npc.id,
    )
    assert adv.moved_char_locations.get(cautious_npc.id) is None

    # 4. Phase 5 Character Agent delta finalizer clamps move_to_neighbor -> stay_here when cautious
    delta = finalize_character_agent_delta(
        CharacterAgentDelta(
            mood_label="Calm",
            location_transition="move_to_neighbor",
            target_location_id=dock.id,
        ),
        character=cautious_npc,
        prev_state=caut_st,
        persona_name="Other NPC",
        all_participants=[cautious_npc, other_npc],
        primary_target_id=other_npc.id,
    )
    assert delta.location_transition == "stay_here"
    assert delta.target_location_id is None


def test_handover_witnessed_turn_formatting_redacts_other_character_whispers(
    empty_repo: CantinaRepository,
) -> None:
    u = seed_user(empty_repo, username="pov_whisper_user", display_name="Whisper U")
    world = seed_world(
        empty_repo,
        owner_id=u.id,
        name="Whisper World",
        locations=[
            LocationNodeDraft(
                key="bar",
                name="Bar",
                summary="Bar",
                description="Bar.",
                is_starting_location=True,
            )
        ],
        edges=[],
    )
    target = _seed_npc(empty_repo, u.id, world.id, "Kira")
    other = _seed_npc(empty_repo, u.id, world.id, "Renn")

    loc_id = world.locations[0].id
    turn_by_other_pov = TurnNodeRecord(
        id="t_w_1",
        campaign_id="camp_w",
        depth_index=3,
        actor_id=target.id,
        pov_actor_id="persona_actor",
        user_message=(
            'We should leave soon.\n'
            '@Renn: "The secret vault key is behind the vent."\n'
            '@Kira: "Watch the front door."'
        ),
        raw_prose="Everyone nodded quietly.",
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(present_character_ids=[target.id, other.id]),
        world_snapshot=WorldStateSnapshot(
            turn_id="t_w_1",
            world_timestamp="2026-01-01T12:00:00Z",
            active_location_id=loc_id,
        ),
        created_at="2026-01-01T12:00:00Z",
    )
    redacted = _format_witnessed_turn_for_actor(
        turn_by_other_pov,
        target.id,
        [target, other],
    )
    assert "We should leave soon." in redacted
    assert "Watch the front door." in redacted
    assert "secret vault key" not in redacted

    # Outgoing character authored this turn as active POV -> keeps own message intact
    turn_by_self_pov = turn_by_other_pov.model_copy(update={"pov_actor_id": target.id})
    self_view = _format_witnessed_turn_for_actor(
        turn_by_self_pov,
        target.id,
        [target, other],
    )
    assert "secret vault key" in self_view
