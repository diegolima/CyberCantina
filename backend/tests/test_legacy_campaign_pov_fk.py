"""Regression tests for legacy pre-m0014 campaigns (NULL persona_character_id / active_pov_actor_id)."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
import pytest

from app import main as main_module
from app.auth import get_current_user
from app.db.repository import CantinaRepository
from app.engine.llm_client import llm_client
from app.schemas.character import (
    BaselinePsyche,
    CharacterWizardDraft,
    CognitionBlock,
    VoiceAnchor,
)
from app.schemas.persona import PersonaAutonomousProfile, PersonaCreatePayload, PersonaItemInstance
from app.schemas.spatial_links import MovementLinkOverride
from app.schemas.turn import PostTurnStateDelta, PreTurnAnalysis
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft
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


def _seed_legacy_campaign_state(
    empty_repo: CantinaRepository,
    *,
    username: str = "legacy_u",
    autonomous_profile: PersonaAutonomousProfile | None = None,
):
    u = seed_user(empty_repo, username=username, display_name="Legacy User")
    world = seed_world(
        empty_repo,
        owner_id=u.id,
        locations=[
            LocationNodeDraft(
                key="lobby",
                name="Campus Lobby",
                summary="Lobby",
                description="Lobby.",
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="office",
                name="Dean Office",
                summary="Office",
                description="Office.",
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="lobby",
                to_key="office",
                direction_label="North",
                reverse_direction_label="South",
                is_blocked=True,
            ),
        ],
    )
    by_name = {loc.name: loc for loc in world.locations}
    lobby, office = by_name["Campus Lobby"], by_name["Dean Office"]

    npc = empty_repo.create_character_from_draft(
        CharacterWizardDraft(
            name="Dr. Vance",
            tagline="Dean",
            physical_appearance="Tweed coat.",
            core_persona="Formal and observant.",
            initial_message="*Vance glances up.*",
            voice_anchors=[VoiceAnchor(context="Neutral", snippet='"State your business."')],
            baseline_psyche=BaselinePsyche(
                mood_label="Composed",
                valence=0.0,
                arousal=0.3,
                core_drive="Order",
                core_fear="Scandal",
                default_want="Finish paperwork",
                default_plan="Stay at desk",
            ),
        ),
        world_id=world.id,
        owner_id=u.id,
    )
    persona = empty_repo.create_persona(
        PersonaCreatePayload(
            name="Jake Legacy",
            persona_bio="Transfer student with a spare key.",
            equipped=[PersonaItemInstance(name="Denim Jacket", is_secret=False)],
            inventory=[PersonaItemInstance(name="Brass Key", is_secret=True)],
            autonomous_profile=autonomous_profile,
        ),
        owner_id=u.id,
    )
    camp = empty_repo.create_campaign(
        name="Legacy Journey",
        world_id=world.id,
        character_id=npc.id,
        character_ids=[npc.id],
        character_locations={npc.id: lobby.id},
        persona_id=persona.id,
        owner_id=u.id,
    )
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
    assert b0 is not None
    orig_persona_char_id = b0.campaign.persona_character_id
    assert orig_persona_char_id
    t0_id = b0.campaign.active_leaf_turn_id
    assert t0_id

    # Simulate a pre-m0014 database row: NULL persona_character_id, NULL active_pov_actor_id,
    # NULL turn_nodes.pov_actor_id, no campaign_persona row, and persona_turn_states bypasses.
    conn = empty_repo._connect()
    try:
        conn.execute(
            "UPDATE campaigns SET persona_character_id = NULL, active_pov_actor_id = NULL WHERE id = ?",
            (camp.id,),
        )
        conn.execute(
            "UPDATE turn_nodes SET pov_actor_id = NULL WHERE campaign_id = ?",
            (camp.id,),
        )
        conn.execute(
            "DELETE FROM character_states WHERE character_id = ?",
            (orig_persona_char_id,),
        )
        conn.execute(
            "DELETE FROM characters WHERE id = ?",
            (orig_persona_char_id,),
        )
        conn.execute(
            """
            INSERT OR REPLACE INTO persona_turn_states (
                turn_id, equipped_json, inventory_json, physical_stance, physical_context,
                player_bypass_blocked_links_json
            )
            VALUES (?, ?, ?, 'standing', 'holding key', ?)
            """,
            (
                t0_id,
                '[{"id":"item_jacket","name":"Denim Jacket","is_secret":false}]',
                '[{"id":"item_key","name":"Brass Key","is_secret":true}]',
                f'[{{"from_location_id":"{lobby.id}","to_location_id":"{office.id}","bidirectional":true}}]',
            ),
        )
        # Seed legacy "player" party & "user" relation sentinel to verify remapping on materialization
        conn.execute(
            "UPDATE world_state_snapshots SET parties_json = ? WHERE turn_id = ?",
            (
                f'[{{"id":"party_leg","name":"Legacy Party","member_ids":["player","{npc.id}"],"leader_id":"player","location_id":"{lobby.id}"}}]',
                t0_id,
            ),
        )
        conn.execute(
            """
            UPDATE character_states
            SET relationship_notes_json = '{"user": "Helpful student"}',
                affective_state_json = '{"relations": {"user": {"target_id": "user", "warmth": 0.3, "trust": 0.4, "respect": 0.2, "power": 0.0, "grievance": 0.0, "obligation": 0.0}}}'
            WHERE turn_id = ? AND character_id = ?
            """,
            (t0_id, npc.id),
        )
        conn.commit()
    finally:
        conn.close()

    return u, world, lobby, office, npc, persona, camp, t0_id


def test_legacy_campaign_turn_submission_retry_phase5_and_fk_guard(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Submitting turns, retrying Phase 5, and fast-traveling succeed on pre-m0014 campaigns."""
    u, _world, lobby, _office, npc, persona, camp, t0_id = _seed_legacy_campaign_state(empty_repo)

    async def fake_stream_chat(*_a: Any, **_kw: Any) -> Any:
        yield "*Dr. Vance adjusts his glasses.*"

    async def fake_structured(
        _messages: list[dict[str, str]], response_model: type[Any], **_kw: Any
    ) -> Any:
        if response_model.__name__ in ("PreTurnLLMOutput", "PreTurnWithRoutingLLMOutput"):
            return response_model()
        if response_model.__name__ == "WorldPostTurnDelta":
            return response_model(elapsed_minutes=3, transition_type="stay")
        if response_model.__name__ == "CharacterAgentDelta":
            return response_model(mood_label="Steady")
        return response_model()

    monkeypatch.setattr(llm_client, "stream_chat", fake_stream_chat)
    monkeypatch.setattr(llm_client, "complete_structured", fake_structured)
    monkeypatch.setattr("app.engine.phase3_actor.llm_client.stream_chat", fake_stream_chat)
    monkeypatch.setattr("app.engine.phase1_pre.llm_client.complete_structured", fake_structured)
    monkeypatch.setattr("app.engine.phase5_clerk.llm_client.complete_structured", fake_structured)

    client = _authed_client(empty_repo, monkeypatch, u.id)
    try:
        # 1. Submitting a new turn auto-materializes persona_character_id, remaps legacy sentinels, and backfills all turns
        res = client.post(
            f"/api/campaigns/{camp.id}/turns",
            json={"user_message": "Good morning, Dr. Vance."},
        )
        assert res.status_code == 200, res.text
        bundle = res.json()
        p_char_id = bundle["campaign"]["persona_character_id"]
        assert p_char_id and p_char_id.startswith("char_")
        assert bundle["campaign"]["active_pov_actor_id"] == p_char_id
        leaf_id = bundle["campaign"]["active_leaf_turn_id"]
        leaf_turn = next(t for t in bundle["active_branch_turns"] if t["id"] == leaf_id)
        assert leaf_turn["pov_actor_id"] == p_char_id
        t0_turn = next(t for t in bundle["active_branch_turns"] if t["id"] == t0_id)
        assert t0_turn["pov_actor_id"] == p_char_id
        assert p_char_id in t0_turn["character_states"]
        # Legacy "player" party & "user" relation sentinels were remapped to persona_character_id
        assert bundle["current_world_snapshot"]["parties"][0]["member_ids"] == [p_char_id, npc.id]
        assert bundle["current_world_snapshot"]["parties"][0]["leader_id"] == p_char_id
        npc_st = bundle["character_states"][npc.id]
        assert "user" not in npc_st["relationship_notes"]
        assert "user" not in npc_st["care_state"]["relations"]
        assert p_char_id in npc_st["care_state"]["relations"]
        assert bundle["current_persona_turn_state"]["physical_stance"] == "standing"
        assert len(bundle["current_persona_turn_state"]["player_bypass_blocked_links"]) == 1

        # Historical checkout to t0_id + switch to NPC + switch back succeeds cleanly
        assert client.put(
            f"/api/campaigns/{camp.id}/pov/persona-autonomous-profile",
            json={
                "autonomous_profile": PersonaAutonomousProfile(
                    baseline_psyche=BaselinePsyche(
                        mood_label="Curious",
                        core_drive="Uncover campus secrets",
                        core_fear="Expulsion",
                        default_want="Inspect files",
                        default_plan="Keep low profile",
                    ),
                    core_persona="Resourceful transfer student.",
                    communication_style=["Direct"],
                ).model_dump(),
                "save_to_master": False,
            },
        ).status_code == 200
        r_chk = client.post(f"/api/campaigns/{camp.id}/checkout", json={"turn_id": t0_id})
        assert r_chk.status_code == 200, r_chk.text
        assert client.post(
            f"/api/campaigns/{camp.id}/pov/switch",
            json={"target_actor_id": npc.id, "skip_handover": True},
        ).status_code == 200
        r_back = client.post(
            f"/api/campaigns/{camp.id}/pov/switch",
            json={"target_actor_id": p_char_id, "skip_handover": True},
        )
        assert r_back.status_code == 200, r_back.text
        assert r_back.json()["campaign"]["active_pov_actor_id"] == p_char_id
        client.post(f"/api/campaigns/{camp.id}/checkout", json={"turn_id": leaf_id})

        # 2. Retrying Phase 5 on that turn must also resolve participants without FK/persona_* issues
        r_retry = client.post(f"/api/campaigns/{camp.id}/turns/{leaf_id}/retry-phase5")
        assert r_retry.status_code == 200, r_retry.text

        # 3. Defense-in-depth: stray non-character pov_actor_id (like persona.id) coerces to None
        leaf_model = empty_repo.get_turn_node(leaf_id)
        stray_turn = empty_repo.save_turn_node(
            turn_id="turn_stray_guard",
            campaign_id=camp.id,
            parent_turn_id=leaf_id,
            depth_index=2,
            user_message="Checking stray guard.",
            actor_id=npc.id,
            pov_actor_id=persona.id,
            raw_prose="*Vance nods.*",
            cognition=CognitionBlock(feeling="Neutral"),
            pre_turn=PreTurnAnalysis(),
            world_snapshot=leaf_model.world_snapshot.model_copy(update={"turn_id": "turn_stray_guard"}),
            recalled_items=[],
        )
        assert stray_turn.pov_actor_id is None

        ft_turn = empty_repo.save_fast_travel_turn(
            turn_id="turn_stray_ft_guard",
            campaign_id=camp.id,
            parent_turn_id="turn_stray_guard",
            depth_index=3,
            user_message="/travel Campus Lobby",
            pre_turn=PreTurnAnalysis(),
            post_turn=PostTurnStateDelta(),
            world_snapshot=leaf_model.world_snapshot.model_copy(
                update={"turn_id": "turn_stray_ft_guard", "active_location_id": lobby.id}
            ),
            extra_character_states=[],
            pov_actor_id=persona.id,
        )
        assert ft_turn.pov_actor_id is None
        assert t0_id != leaf_id
    finally:
        main_module.app.dependency_overrides.clear()


def test_legacy_campaign_lazy_materialization_on_pov_endpoints(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POV endpoints lazily materialize campaign_persona + leaf character_states on legacy campaigns."""
    u, _world, lobby, office, npc, _persona, camp, t0_id = _seed_legacy_campaign_state(empty_repo)
    client = _authed_client(empty_repo, monkeypatch, u.id)
    try:
        r_cand = client.get(f"/api/campaigns/{camp.id}/pov/candidates")
        assert r_cand.status_code == 200, r_cand.text
        cand_data = r_cand.json()
        p_char_id = cand_data["active_pov_actor_id"]
        assert p_char_id and p_char_id.startswith("char_")
        assert cand_data["outgoing_is_persona"] is True
        assert cand_data["outgoing_persona_has_minimum_profile"] is False
        assert {c["actor_id"] for c in cand_data["candidates"]} == {p_char_id, npc.id}

        # Leaf turn now has hydrated character_states for materialized persona_character_id
        bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
        assert bundle is not None
        assert bundle.campaign.persona_character_id == p_char_id
        p_state = bundle.character_states[p_char_id]
        assert p_state.current_location_id == lobby.id
        assert p_state.physical_stance == "standing"
        assert p_state.physical_context == "holding key"
        assert p_state.bypass_blocked_links == [
            MovementLinkOverride(from_location_id=lobby.id, to_location_id=office.id, bidirectional=True)
        ]

        # Completing autonomous profile & switching POV works cleanly on the legacy campaign
        profile = PersonaAutonomousProfile(
            baseline_psyche=BaselinePsyche(
                mood_label="Curious",
                core_drive="Uncover campus secrets",
                core_fear="Expulsion",
                default_want="Inspect the Dean's files",
                default_plan="Keep a low profile",
            ),
            core_persona="Resourceful transfer student.",
            communication_style=["Direct", "Polite"],
        )
        r_save = client.put(
            f"/api/campaigns/{camp.id}/pov/persona-autonomous-profile",
            json={"autonomous_profile": profile.model_dump(), "save_to_master": False},
        )
        assert r_save.status_code == 200, r_save.text

        r_switch = client.post(
            f"/api/campaigns/{camp.id}/pov/switch",
            json={"target_actor_id": npc.id, "skip_handover": True, "replay_mode": "cut"},
        )
        assert r_switch.status_code == 200, r_switch.text
        assert r_switch.json()["campaign"]["active_pov_actor_id"] == npc.id
        assert t0_id == bundle.campaign.active_leaf_turn_id
    finally:
        main_module.app.dependency_overrides.clear()


def test_legacy_campaign_direct_unmaterialized_pov_endpoints(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Direct calls to handover-synthesize, handover-refine, switch, and replay/stream work without calling /pov/candidates first."""
    from app.engine.pov_handover import _HandoverSynthesisLLMOutput
    from app.schemas.pov import PovHandoverDraft

    async def fake_structured(
        _messages: list[dict[str, str]],
        response_model: type[Any],
        **_kw: Any,
    ) -> Any:
        if response_model is _HandoverSynthesisLLMOutput:
            return _HandoverSynthesisLLMOutput(
                mood_label="Calmly focused",
                valence=0.1,
                arousal=0.3,
                active_want="Speak with Dr. Vance",
                active_plan="Present the transfer papers",
                bonds=[],
            )
        if response_model.__name__ == "_AutonomousProfileLLMOutput":
            return response_model(
                core_persona="Resourceful transfer student.",
                communication_style=["Direct"],
                personality_traits=["Observant"],
                moral_code=["Keep promises"],
                quirks_flaws=["Fidgets with brass key"],
                mood_label="Curious",
                valence=0.1,
                arousal=0.35,
                core_drive="Uncover campus secrets",
                core_fear="Expulsion",
                default_want="Inspect files",
                default_plan="Keep low profile",
            )
        return response_model(
            pov_prose="Dr. Vance adjusted his glasses as Jake waited.",
            pov_action_summary="Watched Jake enter the lobby.",
        )

    monkeypatch.setattr(llm_client, "complete_structured", fake_structured)
    monkeypatch.setattr("app.routers.campaigns.llm_client", llm_client)

    # 1. Direct POST /pov/handover-synthesize & POST /pov/handover-refine on unmaterialized legacy DB
    u1, _w1, _l1, _o1, npc1, _p1, camp1, _t0_1 = _seed_legacy_campaign_state(empty_repo)
    client1 = _authed_client(empty_repo, monkeypatch, u1.id)
    try:
        r_syn = client1.post(f"/api/campaigns/{camp1.id}/pov/handover-synthesize", json={})
        assert r_syn.status_code == 200, r_syn.text
        syn_data = r_syn.json()
        assert syn_data["outgoing_actor_id"].startswith("char_")

        r_ref = client1.post(
            f"/api/campaigns/{camp1.id}/pov/handover-refine",
            json={"draft": syn_data["draft"], "director_note": "Make Jake slightly nervous."},
        )
        assert r_ref.status_code == 200, r_ref.text
        assert PovHandoverDraft.model_validate(r_ref.json()["draft"]).active_want == "Speak with Dr. Vance"

        r_prof = client1.post(
            f"/api/campaigns/{camp1.id}/pov/persona-autonomous-profile/draft",
            json={"director_note": "Keep him curious."},
        )
        assert r_prof.status_code == 200, r_prof.text
        assert r_prof.json()["profile"]["core_persona"] == "Resourceful transfer student."
    finally:
        main_module.app.dependency_overrides.clear()

    # 2. Direct POST /pov/switch (skip_handover=True) and POST /pov/replay/stream on unmaterialized legacy DB
    u2, _w2, _l2, _o2, npc2, _p2, camp2, _t0_2 = _seed_legacy_campaign_state(
        empty_repo,
        username="legacy_u2",
        autonomous_profile=PersonaAutonomousProfile(
            baseline_psyche=BaselinePsyche(
                mood_label="Curious",
                core_drive="Uncover campus secrets",
                core_fear="Expulsion",
                default_want="Inspect files",
                default_plan="Keep low profile",
            ),
            core_persona="Resourceful transfer student.",
            communication_style=["Direct"],
        ),
    )
    client2 = _authed_client(empty_repo, monkeypatch, u2.id)
    try:
        r_sw = client2.post(
            f"/api/campaigns/{camp2.id}/pov/switch",
            json={"target_actor_id": npc2.id, "skip_handover": True},
        )
        assert r_sw.status_code == 200, r_sw.text
        assert r_sw.json()["campaign"]["active_pov_actor_id"] == npc2.id

        r_rep = client2.post(
            f"/api/campaigns/{camp2.id}/pov/replay/stream",
            json={"scope": "recent_window", "recent_limit": 5},
        )
        assert r_rep.status_code == 200, r_rep.text
        assert "event: complete" in r_rep.text
    finally:
        main_module.app.dependency_overrides.clear()
