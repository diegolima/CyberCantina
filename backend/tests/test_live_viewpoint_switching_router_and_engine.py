"""Engine and REST router tests for Increment #3: Live Viewpoint Switching & Handover."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
import pytest

from app import main as main_module
from app.auth import get_current_user
from app.config import settings
from app.db.repository import CantinaRepository
from app.engine.char_agent.prompt_helpers import finalize_character_agent_delta
from app.engine.clerk.actor_disclosures import snapshot_preservation_fields
from app.engine.gm_talk import _compute_branch_visibility, build_gm_context_and_messages
from app.engine.gm_talk.context_builder import _build_gm_world_scene_and_party_blocks
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.engine.movement import advance_all_offscreen_movements_with_appointments
from app.engine.parties import resolve_phase5_spatial_and_parties
from app.engine.parties.intent_signals import resolve_character_travel_intent_enum
from app.engine.parties.route_departure import is_route_departure_suppressed
from app.engine.pov_handover import (
    _format_witnessed_turn_for_actor,
    _HandoverSynthesisLLMOutput,
)
from app.schemas.character import (
    BaselinePsyche,
    CharacterStateSnapshot,
    CharacterWizardDraft,
    CognitionBlock,
    ItemInstance,
    MemoryShard,
    PersonaLoreEntry,
    VoiceAnchor,
    WorldCastCreatePayload,
)
from app.schemas.party import MovementPlan, PartyRecord, RouteStop
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn import (
    CampaignWorldSettings,
    CharacterAgentDelta,
    CharacterWhisper,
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
    dormant_wb = empty_repo.create_world_bundled_character(
        world.id,
        WorldCastCreatePayload(
            name="Dormant Cast",
            tagline="Hidden patron",
            core_persona="Unmet background cast.",
            initial_message="*Dormant.*",
            default_starting_location_id=dock.id,
            voice_anchors=[VoiceAnchor(context="Neutral", snippet='"Hmm."')],
            baseline_psyche=BaselinePsyche(
                mood_label="Calm",
                core_drive="Stay hidden",
                core_fear="Notice",
                default_want="Wait",
                default_plan="Stay at dock",
            ),
        ),
        owner_id=u.id,
    )
    persona = empty_repo.create_persona(
        PersonaCreatePayload(name="Renn Player", persona_bio="Ex-courier with sharp eyes."),
        owner_id=u.id,
    )
    camp = empty_repo.create_campaign(
        name="Ensemble Switch",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, vex_distant.id, retired_npc.id, unmet_secret.id, dormant_wb.id],
        character_locations={
            kira.id: bar.id,
            vex_distant.id: dock.id,
            retired_npc.id: bar.id,
            unmet_secret.id: vault.id,
            dormant_wb.id: dock.id,
        },
        persona_id=persona.id,
        owner_id=u.id,
    )
    empty_repo.retire_campaign_character(camp.id, retired_npc.id, owner_id=u.id)
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
    assert b0 is not None and b0.campaign.persona_character_id
    persona_char_id = b0.campaign.persona_character_id
    t0 = b0.active_branch_turns[-1]

    # Seed t0_5 authored by Kira with a private whisper to Vex Distant -> must be redacted when Renn synthesizes handover!
    t0_5 = empty_repo.save_turn_node(
        turn_id="t_pov_sw_05",
        campaign_id=camp.id,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message='Check the bar.\n@Vex Distant: "OTHER_POV_PRIVATE_WHISPER_TOKEN"',
        actor_id=persona_char_id,
        pov_actor_id=kira.id,
        raw_prose="*Renn watches the bar entrance.*",
        cognition=CognitionBlock(feeling="Alert"),
        pre_turn=PreTurnAnalysis(present_character_ids=[persona_char_id, kira.id]),
        whispers=[
            CharacterWhisper(
                character_id=vex_distant.id,
                character_name="Vex Distant",
                raw_lines=['@Vex Distant: "OTHER_POV_PRIVATE_WHISPER_TOKEN"'],
            )
        ],
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "t_pov_sw_05"}),
        character_state=b0.character_states[persona_char_id].model_copy(update={"turn_id": "t_pov_sw_05"}),
        extra_character_states=[
            b0.character_states[kira.id].model_copy(update={"turn_id": "t_pov_sw_05"}),
            b0.character_states[vex_distant.id].model_copy(
                update={"turn_id": "t_pov_sw_05", "current_location_id": dock.id}
            ),
            b0.character_states[unmet_secret.id].model_copy(
                update={"turn_id": "t_pov_sw_05", "current_location_id": vault.id}
            ),
        ],
        recalled_items=[],
    )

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
        parent_turn_id=t0_5.id,
        depth_index=2,
        user_message="Kira, cover the hatch while we wait.",
        actor_id=kira.id,
        pov_actor_id=persona_char_id,
        raw_prose='*Kira checks her sidearm.* "Got your back, Renn."',
        cognition=CognitionBlock(feeling="Alert"),
        cognitions={
            kira.id: CognitionBlock(feeling="Alert", want="KIRA_FOREIGN_COG_TOKEN"),
            unmet_secret.id: CognitionBlock(feeling="Hidden", want="UNMET_FOREIGN_COG_TOKEN"),
        },
        pre_turn=PreTurnAnalysis(present_character_ids=[persona_char_id, kira.id]),
        world_snapshot=t0_5.world_snapshot.model_copy(update={"turn_id": "t_pov_sw_1"}),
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
        # 1. Candidates exclude retired NPC and dormant unactivated world_bundled NPC, and detect missing outgoing Persona Autonomous Profile
        r_cand = client.get(f"/api/campaigns/{camp.id}/pov/candidates")
        assert r_cand.status_code == 200, r_cand.text
        c_body = r_cand.json()
        assert c_body["outgoing_is_persona"] is True
        assert c_body["outgoing_persona_has_minimum_profile"] is False
        cand_ids = {c["actor_id"] for c in c_body["candidates"]}
        assert {persona_char_id, kira.id, vex_distant.id} <= cand_ids
        assert retired_npc.id not in cand_ids
        assert dormant_wb.id not in cand_ids
        vex_entry = next(c for c in c_body["candidates"] if c["actor_id"] == vex_distant.id)
        assert vex_entry["is_in_transit"] is True

        # Disable gm_tools to verify handover/refine endpoints stay completely decoupled from GM Talk
        empty_repo.update_campaign_world_settings(
            camp.id, CampaignWorldSettings(gm_tools_enabled=False), owner_id=u.id
        )

        # 2. Switch rejected (409) with exact curated detail until outgoing Persona completes Autonomous Profile
        r_denied = client.post(
            f"/api/campaigns/{camp.id}/pov/switch",
            json={"target_actor_id": vex_distant.id, "skip_handover": True},
        )
        assert r_denied.status_code == 409
        assert r_denied.json()["detail"] == (
            "Complete this Persona's Autonomous Profile (CARE mood baseline, Core Demeanor, and "
            "at least one Communication Style) before handing control over to AI."
        )

        # 3. Synthesize handover (cached on repeat, stores model_name) + spoiler-safe unmet NPC/whisper/cognition exclusion
        monkeypatch.setattr(settings.clerk_profile, "model", "clerk-test-model")
        llm_calls: list[str] = []

        async def mock_structured(
            messages: list[dict[str, str]],
            response_model: type[Any],
            **kwargs: Any,
        ) -> Any:
            llm_calls.append(response_model.__name__)
            assert set(kwargs.get("required_properties") or []) == set(response_model.model_fields.keys())
            user_txt = messages[-1]["content"]
            assert unmet_secret.id not in user_txt
            assert "Hidden Vault" not in user_txt
            assert "OTHER_POV_PRIVATE_WHISPER_TOKEN" not in user_txt
            assert "KIRA_FOREIGN_COG_TOKEN" not in user_txt
            assert "UNMET_FOREIGN_COG_TOKEN" not in user_txt
            if response_model is _HandoverSynthesisLLMOutput:
                if f"Outgoing Character: {vex_distant.name}" in user_txt:
                    assert "Got your back, Renn." not in user_txt
                    assert "Kira, cover the hatch" not in user_txt
                    return _HandoverSynthesisLLMOutput(
                        mood_label="Alert",
                        valence=0.05,
                        arousal=0.35,
                        active_want=vex_distant.baseline_psyche.default_want,
                        active_plan=vex_distant.baseline_psyche.default_plan,
                        bonds=[],
                    )
                if "Director Note:" in user_txt:
                    assert "Make Renn distrustful right now." in user_txt
                    return _HandoverSynthesisLLMOutput(
                        mood_label="Wary & Guarded",
                        valence=-0.2,
                        arousal=0.55,
                        active_want="Keep distance from everyone.",
                        active_plan="Watch both exits without trusting Kira.",
                        bonds=[
                            {
                                "target_actor_id": kira.id,
                                "warmth": 0.1,
                                "trust": -0.2,
                                "respect": 0.4,
                                "grievance": 0.2,
                                "obligation": 0.0,
                                "relationship_note": "Refined: skeptical of Kira's motives.",
                            }
                        ],
                    )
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
                assert "Emphasize calm courier instincts." in user_txt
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
        cached_entry = empty_repo.get_pov_handover_cache(camp.id, t1.id, persona_char_id)
        assert cached_entry is not None and cached_entry.model_name == "clerk-test-model"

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
        ref_draft = r_ref.json()["draft"]
        assert ref_draft["mood_label"] == "Wary & Guarded"
        assert ref_draft["active_want"] == "Keep distance from everyone."
        assert ref_draft["bonds"][0]["trust"] == pytest.approx(-0.2)
        assert empty_repo.list_all_gm_messages(camp.id) == []

        r_ap_draft = client.post(
            f"/api/campaigns/{camp.id}/pov/persona-autonomous-profile/draft",
            json={"director_note": "Emphasize calm courier instincts."},
        )
        assert r_ap_draft.status_code == 200, r_ap_draft.text
        drafted_prof = r_ap_draft.json()["profile"]
        assert drafted_prof["core_persona"] == "Methodical ex-courier who keeps exits mapped."
        assert drafted_prof["communication_style"] == ["clipped cadence", "steady eye contact"]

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

        # Switching POV leaves historical t1 world_snapshot.active_location_id untouched (bar.id, not dock.id),
        # so vex_distant's handover-synthesize and replay/stream do NOT leak bar's unwitnessed t1 prose!
        assert empty_repo.get_turn_node(t1.id).world_snapshot.active_location_id == bar.id
        r_vex_syn = client.post(f"/api/campaigns/{camp.id}/pov/handover-synthesize", json={})
        assert r_vex_syn.status_code == 200
        assert r_vex_syn.json()["draft"]["active_want"] == vex_distant.baseline_psyche.default_want
        assert [t.id for t in empty_repo.list_uncached_pov_replay_turns(camp.id, owner_id=u.id)] == []

        # GM Talk immediately knows active_pov_actor_id is Vex Distant while Renn is AI-controlled
        b_sw = empty_repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
        assert b_sw is not None
        vis = _compute_branch_visibility(b_sw)
        _, _, gm_party_block = _build_gm_world_scene_and_party_blocks(world, b_sw, vis)
        assert "Active Controlled POV (Currently Played by User): Vex Distant" in gm_party_block
        assert "Campaign Persona (Currently AI-Controlled NPC): Renn Player" in gm_party_block

        # Switching POV -> next turn executes under Vex Distant POV, skips CARE/CharacterAgent for Vex Distant,
        # and leaves Renn in cautious stance
        vex_st_before = b_sw.character_states[vex_distant.id]
        invoked_char_agents: list[str] = []
        from app.engine.character_agent import run_character_post_turn_agent as _orig_char_agent

        async def spy_char_agent(*args: Any, **kwargs: Any) -> Any:
            ch = kwargs.get("character") or (args[0] if args else None)
            if ch is not None:
                invoked_char_agents.append(ch.id)
            return await _orig_char_agent(*args, **kwargs)

        async def fake_stream_chat(*_a: Any, **_kw: Any) -> Any:
            yield "*Vex scans the quiet cargo bays alone.*"

        async def fake_turn_structured(
            _messages: list[dict[str, str]], response_model: type[Any], **kwargs: Any
        ) -> Any:
            if response_model.__name__ in (
                "PreTurnLLMOutput",
                "PreTurnWithRoutingLLMOutput",
                "WorldPostTurnDelta",
                "CharacterAgentDelta",
            ):
                assert set(kwargs.get("required_properties") or []) == set(response_model.model_fields.keys())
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
        monkeypatch.setattr("app.engine.phase5_clerk.run_character_post_turn_agent", spy_char_agent)

        r_t2 = client.post(
            f"/api/campaigns/{camp.id}/turns",
            json={"user_message": "Check the cargo manifest by the gantry."},
        )
        assert r_t2.status_code == 200, r_t2.text
        t2_bundle = r_t2.json()
        assert t2_bundle["active_branch_turns"][-1]["pov_actor_id"] == vex_distant.id
        assert vex_distant.id not in invoked_char_agents
        vex_st_after = t2_bundle["character_states"][vex_distant.id]
        assert vex_st_after["mood_label"] == vex_st_before.mood_label
        assert vex_st_after["valence"] == pytest.approx(vex_st_before.valence)
        assert vex_st_after["arousal"] == pytest.approx(vex_st_before.arousal)
        assert vex_st_after["care_state"] == (
            vex_st_before.care_state.model_dump(mode="json") if vex_st_before.care_state else None
        )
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


@pytest.mark.asyncio
async def test_gm_talk_player_mode_isolation_and_pov_error_leaks_after_switch(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Player-Mode GM Talk hides unwitnessed turns, whispers, memory_shards, and secret items after switch; POV endpoints curate errors without leaking traces."""
    from app.schemas.gm import GmMentionRef
    from app.schemas.persona import PersonaAutonomousProfile
    from app.schemas.pov import PovHandoverDraft

    u = seed_user(empty_repo, username="gm_pov_iso_u", display_name="GM Iso")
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

    kira = empty_repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Kira",
            tagline="Operative",
            physical_appearance="Lean silhouette.",
            core_persona="Pragmatic and sharp.",
            initial_message="*Kira nods.*",
            age="41",
            age_is_secret=True,
            inventory=[
                ItemInstance(id="it_pub", name="Dock Pass", is_secret=False),
                ItemInstance(id="it_sec", name="Concealed Cyanide Vial", is_secret=True),
            ],
            memory_shards=[
                MemoryShard(id="ms_kira", title="Blackout", content="KIRA_SHARD_SECRET", keywords=["blackout"])
            ],
            lore_entries=[
                PersonaLoreEntry(
                    id="lore_kira_sec",
                    title="Double Agent",
                    content="KIRA_LORE_SECRET",
                    is_secret=True,
                    trigger_keywords=["double agent"],
                )
            ],
            voice_anchors=[VoiceAnchor(context="Neutral", snippet='"Stay sharp."')],
            baseline_psyche=BaselinePsyche(
                mood_label="Alert",
                core_drive="Survive",
                core_fear="Exposure",
                default_want="Watch",
                default_plan="Observe",
            ),
        ),
        world_id=world.id,
        owner_id=u.id,
    )
    vex = _seed_npc(empty_repo, u.id, world.id, "Vex")
    persona = empty_repo.create_persona(
        PersonaCreatePayload(
            name="Renn Player",
            persona_bio="Ex-courier.",
            autonomous_profile=PersonaAutonomousProfile(
                baseline_psyche=BaselinePsyche(
                    mood_label="Focused",
                    core_drive="Survive",
                    core_fear="Exposure",
                    default_want="Watch",
                    default_plan="Wait",
                ),
                core_persona="Methodical ex-courier.",
                communication_style=["Crisp"],
            ),
        ),
        owner_id=u.id,
    )
    camp = empty_repo.create_campaign(
        name="GM Isolation Run",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, vex.id],
        character_locations={kira.id: bar.id, vex.id: dock.id},
        persona_id=persona.id,
        owner_id=u.id,
    )
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
    assert b0 is not None and b0.campaign.persona_character_id
    p_id = b0.campaign.persona_character_id
    t0 = b0.active_branch_turns[-1]

    # Turn 1: Unwitnessed by Vex (at dock) while Renn & Kira talk at bar
    t1_unwit = empty_repo.save_turn_node(
        turn_id="gm_iso_t1",
        campaign_id=camp.id,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message="UNWITNESSED_BAR_USER_SECRET",
        actor_id=kira.id,
        pov_actor_id=p_id,
        raw_prose="UNWITNESSED_BAR_PROSE_SECRET",
        cognition=CognitionBlock(feeling="Alert", want="KIRA_PRIVATE_WANT_SECRET"),
        pre_turn=PreTurnAnalysis(present_character_ids=[p_id, kira.id]),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "gm_iso_t1", "active_location_id": bar.id}),
        character_state=b0.character_states[kira.id].model_copy(update={"turn_id": "gm_iso_t1"}),
        extra_character_states=[
            b0.character_states[p_id].model_copy(update={"turn_id": "gm_iso_t1"}),
            b0.character_states[vex.id].model_copy(update={"turn_id": "gm_iso_t1", "current_location_id": dock.id}),
        ],
        recalled_items=[],
    )
    # Turn 2: Witnessed by Vex at dock, but contains private whisper to Kira only
    empty_repo.save_turn_node(
        turn_id="gm_iso_t2",
        campaign_id=camp.id,
        parent_turn_id=t1_unwit.id,
        depth_index=2,
        user_message='Everyone look east.\n@Kira: "KIRA_ONLY_WHISPER_SECRET"',
        actor_id=kira.id,
        pov_actor_id=p_id,
        raw_prose="*Kira glances at the dock crane.*",
        cognition=CognitionBlock(feeling="Guarded", want="KIRA_TURN2_COGNITION_SECRET"),
        pre_turn=PreTurnAnalysis(present_character_ids=[p_id, kira.id, vex.id]),
        whispers=[
            CharacterWhisper(character_id=kira.id, character_name="Kira", raw_lines=['@Kira: "KIRA_ONLY_WHISPER_SECRET"'])
        ],
        world_snapshot=t1_unwit.world_snapshot.model_copy(update={"turn_id": "gm_iso_t2", "active_location_id": dock.id}),
        character_state=b0.character_states[kira.id].model_copy(update={"turn_id": "gm_iso_t2", "current_location_id": dock.id}),
        extra_character_states=[
            b0.character_states[p_id].model_copy(update={"turn_id": "gm_iso_t2", "current_location_id": dock.id}),
            b0.character_states[vex.id].model_copy(update={"turn_id": "gm_iso_t2", "current_location_id": dock.id}),
        ],
        recalled_items=[],
    )

    empty_repo.switch_campaign_pov(camp.id, vex.id, skip_handover=True, owner_id=u.id)

    prep = await build_gm_context_and_messages(
        empty_repo,
        campaign_id=camp.id,
        owner_id=u.id,
        user_message="Check Kira, Renn Player, and Hidden Vault.",
        mentions=[
            GmMentionRef(kind="character", id=kira.id, label="Kira"),
            GmMentionRef(kind="character", id=p_id, label="Renn Player"),
            GmMentionRef(kind="location", id=vault.id, label="Hidden Vault"),
        ],
        working_memory_turns=10,
        context_size=8192,
        gm_max_tokens=1024,
        resolved_prompts={},
        gm_tools_enabled=False,
    )
    sys_prompt = prep.messages[0]["content"]
    assert prep.unlock_lore is False
    assert "Dock Pass" in sys_prompt
    assert "Campaign Persona (Currently AI-Controlled NPC): Renn Player" in sys_prompt
    assert "UNWITNESSED_BAR_USER_SECRET" not in sys_prompt
    assert "UNWITNESSED_BAR_PROSE_SECRET" not in sys_prompt
    assert "KIRA_ONLY_WHISPER_SECRET" not in sys_prompt
    assert "KIRA_SHARD_SECRET" not in sys_prompt
    assert "KIRA_LORE_SECRET" not in sys_prompt
    assert "KIRA_PRIVATE_WANT_SECRET" not in sys_prompt
    assert "KIRA_TURN2_COGNITION_SECRET" not in sys_prompt
    assert "Concealed Cyanide Vial" not in sys_prompt
    assert "Hidden Vault" not in sys_prompt

    # D6: allow_offline_fallback=False leak tests across handover-synthesize, handover-refine, and profile draft
    monkeypatch.setattr(settings, "allow_offline_fallback", False)
    client = _authed_client(empty_repo, monkeypatch, u.id)
    try:
        async def fail_content_filter(*_a: Any, **_kw: Any) -> Any:
            raise ContentFilterBlockedError("INTERNAL_SAFETY_TRACE_LEAK")

        async def fail_runtime(*_a: Any, **_kw: Any) -> Any:
            raise RuntimeError("INTERNAL_RUNTIME_TRACE_LEAK")

        draft_sample = PovHandoverDraft(mood_label="Focused", active_want="Wait", active_plan="Watch")

        for exc_fn, expected_status, expected_details in (
            (
                fail_content_filter,
                422,
                {
                    "syn": "Handover synthesis was blocked by provider content filtering.",
                    "ref": "Handover refinement was blocked by provider content filtering.",
                    "prof": "Autonomous profile generation was blocked by provider content filtering.",
                },
            ),
            (
                fail_runtime,
                502,
                {
                    "syn": "Failed to synthesize handover state. Check your model provider or use Skip / Keep Baseline.",
                    "ref": "Failed to refine handover draft. Check your model provider and try again.",
                    "prof": "Failed to draft autonomous profile. Check your model provider and try again.",
                },
            ),
        ):
            monkeypatch.setattr(llm_client, "complete_structured", exc_fn)
            r_s = client.post(f"/api/campaigns/{camp.id}/pov/handover-synthesize", json={"force_refresh": True})
            assert r_s.status_code == expected_status
            assert r_s.json()["detail"] == expected_details["syn"]
            assert "INTERNAL_" not in r_s.text

            r_r = client.post(
                f"/api/campaigns/{camp.id}/pov/handover-refine",
                json={"draft": draft_sample.model_dump(), "director_note": "More cautious"},
            )
            assert r_r.status_code == expected_status
            assert r_r.json()["detail"] == expected_details["ref"]
            assert "INTERNAL_" not in r_r.text

            r_p = client.post(
                f"/api/campaigns/{camp.id}/pov/persona-autonomous-profile/draft",
                json={"director_note": "Sharper"},
            )
            assert r_p.status_code == expected_status
            assert r_p.json()["detail"] == expected_details["prof"]
            assert "INTERNAL_" not in r_p.text
    finally:
        main_module.app.dependency_overrides.clear()


def test_soft_retired_npc_branch_scoped_eligibility_and_cautious_party_suppression(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Soft-retired NPC skips Phase 3 cognition & subsequent character_states until branch undo/checkout; cautious stance suppresses party departure/excuses."""
    u = seed_user(empty_repo, username="retire_scope_u", display_name="Retire Scope")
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
    bar = next(loc for loc in world.locations if loc.name == "Bar")
    dock = next(loc for loc in world.locations if loc.name == "Dock")
    kira = _seed_npc(empty_repo, u.id, world.id, "Kira")
    retired_npc = _seed_npc(empty_repo, u.id, world.id, "Sable")
    persona = empty_repo.create_persona(PersonaCreatePayload(name="Renn"), owner_id=u.id)
    camp = empty_repo.create_campaign(
        name="Retire Scope Run",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, retired_npc.id],
        persona_id=persona.id,
        owner_id=u.id,
    )
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
    assert b0 is not None
    t0 = b0.active_branch_turns[-1]

    # Save turn 1 and retire Sable at turn 1
    t1 = empty_repo.save_turn_node(
        turn_id="ret_t1",
        campaign_id=camp.id,
        parent_turn_id=t0.id,
        depth_index=1,
        user_message="Sable heads out permanently.",
        actor_id=kira.id,
        pov_actor_id=camp.persona_character_id,
        raw_prose="Sable vanishes down the gangway.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(present_character_ids=[kira.id, retired_npc.id]),
        world_snapshot=t0.world_snapshot.model_copy(update={"turn_id": "ret_t1"}),
        character_state=b0.character_states[kira.id].model_copy(update={"turn_id": "ret_t1"}),
        extra_character_states=[
            b0.character_states[retired_npc.id].model_copy(update={"turn_id": "ret_t1"}),
        ],
        recalled_items=[],
    )
    empty_repo.retire_campaign_character(camp.id, retired_npc.id, owner_id=u.id)

    cognition_targets: list[str] = []

    async def fake_cognition(context: Any, **_kw: Any) -> dict[str, CognitionBlock]:
        cognition_targets.extend(c.id for c in context.present_characters)
        return {c.id: CognitionBlock(feeling="Alert") for c in context.present_characters}

    async def fake_stream_chat(*_a: Any, **_kw: Any) -> Any:
        yield "*Kira watches the empty gangway.*"

    async def fake_structured(_m: list[dict[str, str]], response_model: type[Any], **_kw: Any) -> Any:
        if response_model.__name__ in ("PreTurnLLMOutput", "PreTurnWithRoutingLLMOutput"):
            return response_model(active_speaker_id=kira.id, speaker_order=[kira.id])
        if response_model.__name__ == "WorldPostTurnDelta":
            return response_model(elapsed_minutes=2, transition_type="stay")
        if response_model.__name__ == "CharacterAgentDelta":
            return response_model(mood_label="Steady")
        return response_model()

    monkeypatch.setattr("app.routers.campaigns.run_phase3_multi_cognition", fake_cognition)
    monkeypatch.setattr(llm_client, "stream_chat", fake_stream_chat)
    monkeypatch.setattr(llm_client, "complete_structured", fake_structured)
    monkeypatch.setattr("app.engine.phase3_actor.llm_client.stream_chat", fake_stream_chat)
    monkeypatch.setattr("app.engine.phase1_pre.llm_client.complete_structured", fake_structured)
    monkeypatch.setattr("app.engine.phase5_clerk.llm_client.complete_structured", fake_structured)

    client = _authed_client(empty_repo, monkeypatch, u.id)
    try:
        r_t2 = client.post(f"/api/campaigns/{camp.id}/turns", json={"user_message": "Who is still here?"})
        assert r_t2.status_code == 200, r_t2.text
        t2_data = r_t2.json()
        assert kira.id in cognition_targets
        assert retired_npc.id not in cognition_targets
        t2_turn = t2_data["active_branch_turns"][-1]
        assert t2_turn["actor_id"] != retired_npc.id
        assert retired_npc.id not in t2_turn["character_states"]

        # Undoing t2 and t1 (back to pre-retirement t0) clears retired_at_turn_id and restores Sable!
        assert client.delete(f"/api/campaigns/{camp.id}/turns/last").status_code == 200
        r_undo_retire = client.delete(f"/api/campaigns/{camp.id}/turns/last")
        assert r_undo_retire.status_code == 200
        restored = r_undo_retire.json()
        assert restored["campaign"]["active_leaf_turn_id"] == t0.id
        assert retired_npc.id in restored["campaign"]["participant_character_ids"]

        cognition_targets.clear()
        r_t1_again = client.post(f"/api/campaigns/{camp.id}/turns", json={"user_message": "Sable, stay with us."})
        assert r_t1_again.status_code == 200, r_t1_again.text
        assert {kira.id, retired_npc.id} <= set(cognition_targets)
    finally:
        main_module.app.dependency_overrides.clear()

    # Hold Position / Cautious suppresses armed route departure & excuses in parties/reconciliation
    assert is_route_departure_suppressed(kira.id, physical_stance="standing", autonomy_stance="cautious") is True
    armed_plan = MovementPlan(
        mode="manual",
        status="paused_on_scene",
        target_location_ids=[dock.id],
        route_stops=[RouteStop(location_id=dock.id, label="Dock")],
        depart_next_turn=True,
    )
    party = PartyRecord(
        id="p_caut",
        name="Watch",
        member_ids=[kira.id, retired_npc.id],
        leader_id=kira.id,
        location_id=bar.id,
        movement_plan=armed_plan,
    )
    updated_plans: dict[str, MovementPlan | None] = {}
    reconciled_parties, end_locs_out, _party_delta = resolve_phase5_spatial_and_parties(
        prior_parties=[party],
        start_location_id=bar.id,
        new_player_location_id=bar.id,
        all_character_locations={kira.id: bar.id, retired_npc.id: bar.id},
        cognitions={},
        char_deltas={
            kira.id: CharacterAgentDelta(mood_label="Alert", location_transition="stay_here"),
            retired_npc.id: CharacterAgentDelta(mood_label="Alert", location_transition="stay_here"),
        },
        valid_neighbor_ids={dock.id},
        is_narrator_turn=True,
        party_action=None,
        turn_id="t_c",
        name_map={kira.id: "Kira", retired_npc.id: "Sable"},
        prior_char_movement_plans={kira.id: armed_plan, retired_npc.id: None},
        updated_char_plans_out=updated_plans,
        edges=world.edges,
        valid_location_ids={bar.id, dock.id},
        player_actor_id=camp.persona_character_id,
        persona_character_id=camp.persona_character_id,
        prev_autonomy_stances={kira.id: "cautious", retired_npc.id: "cautious"},
    )
    assert end_locs_out[kira.id] == bar.id
    assert end_locs_out[retired_npc.id] == bar.id
    assert reconciled_parties[0].movement_plan is not None
    assert reconciled_parties[0].movement_plan.depart_next_turn is False

    # Non-narrator turn with travel_intent="leave_on_route" also suppresses excuses when cautious
    excused_out: set[str] = set()
    _parties2, end_locs2, _delta2 = resolve_phase5_spatial_and_parties(
        prior_parties=[party],
        start_location_id=bar.id,
        new_player_location_id=bar.id,
        all_character_locations={kira.id: bar.id, retired_npc.id: bar.id},
        cognitions={kira.id: CognitionBlock(feeling="Restless", travel_intent="leave_on_route")},
        char_deltas={
            kira.id: CharacterAgentDelta(mood_label="Alert", location_transition="stay_here"),
            retired_npc.id: CharacterAgentDelta(mood_label="Alert", location_transition="stay_here"),
        },
        valid_neighbor_ids={dock.id},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t_c2",
        name_map={kira.id: "Kira", retired_npc.id: "Sable"},
        prior_char_movement_plans={kira.id: armed_plan, retired_npc.id: None},
        updated_char_plans_out={},
        edges=world.edges,
        valid_location_ids={bar.id, dock.id},
        excused_departed_char_ids_out=excused_out,
        player_actor_id=camp.persona_character_id,
        persona_character_id=camp.persona_character_id,
        prev_autonomy_stances={kira.id: "cautious", retired_npc.id: "cautious"},
    )
    assert end_locs2[kira.id] == bar.id
    assert kira.id not in excused_out
