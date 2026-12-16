"""Engine and REST router tests for Increment #2: Persona autonomous profile & Cast Character start."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
import pytest

from app import main as main_module
from app.auth import get_current_user
from app.db.repository import CantinaRepository
from app.engine.chapter_novelizer import _resolve_persona_label
from app.engine.context.assembler import assemble_four_zone_messages
from app.engine.gm_talk import _compute_branch_visibility
from app.engine.gm_talk.context_builder import _build_gm_world_scene_and_party_blocks
from app.engine.gm_talk.mentions import search_gm_mentions
from app.engine.gm_tools import execute_gm_tool
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.engine.phase1_pre.analysis import run_phase1_pre_analysis
from app.schemas.character import (
    BaselinePsyche,
    CharacterWizardDraft,
    ItemInstance,
    VoiceAnchor,
)
from app.schemas.llm_tools import LlmToolCall
from app.schemas.persona import (
    PersonaCreatePayload,
    default_persona_id_for_user,
    has_minimum_autonomous_profile,
)
from app.schemas.turn import (
    CharacterAgentDelta,
    PreTurnAnalysis,
    PreTurnLLMOutput,
    WorldPostTurnDelta,
)
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft
from app.wizards.persona_profile_wizard import _AutonomousProfileLLMOutput
from tests.factories import seed_user, seed_world


def _authed_client(
    repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch, user_id: str
) -> TestClient:
    user = repo.get_user_by_id(user_id)
    assert user is not None
    monkeypatch.setattr("app.routers.personas.get_repo", lambda: repo)
    monkeypatch.setattr("app.routers.campaigns.get_repo", lambda: repo)
    monkeypatch.setattr("app.routers.characters.get_repo", lambda: repo)
    main_module.app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(main_module.app)


def _seed_char_with_gear(
    repo: CantinaRepository, owner_id: str, world_id: str, name: str, *, scope: str = "library"
) -> Any:
    draft = CharacterWizardDraft(
        name=name,
        tagline="Scout & courier",
        physical_appearance="Lean build, ash coat.",
        core_persona="Alert, laconic, and fiercely loyal to old contracts.",
        initial_message=f"*{name} adjusts their coat.*",
        species="Human",
        pronouns="she/her",
        equipped=[ItemInstance(name="Thermal Greatcoat", is_secret=False)],
        inventory=[ItemInstance(name="Encrypted Cipher", is_secret=True)],
        voice_anchors=[VoiceAnchor(context="Neutral", snippet='"Keep it moving."')],
        baseline_psyche=BaselinePsyche(
            mood_label="Watchful",
            valence=0.05,
            arousal=0.35,
            core_drive="Survive the crossing",
            core_fear="Exposure",
            default_want="Scout ahead",
            default_plan="Watch the exits",
        ),
    )
    if scope == "world_bundled":
        from app.schemas.character import WorldCastCreatePayload

        return repo.create_world_bundled_character(
            world_id,
            WorldCastCreatePayload(**draft.model_dump()),
            owner_id=owner_id,
        )
    return repo.create_character_from_draft(draft, world_id=world_id, owner_id=owner_id)


def test_persona_autonomous_profile_crud_and_ai_draft(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """REST CRUD persists autonomous_profile and /draft-autonomous-profile uses constrained JSON + offline fallback."""
    u = seed_user(empty_repo, username="prof_u", display_name="Prof U")
    world = seed_world(
        empty_repo,
        owner_id=u.id,
        locations=[
            LocationNodeDraft(key="hall", name="Timber Hall", summary="Hall", description="Hall.", is_starting_location=True)
        ],
    )
    client = _authed_client(empty_repo, monkeypatch, u.id)
    try:
        captured_required: list[list[str] | None] = []

        async def mock_complete_structured(
            messages: list[dict[str, str]],
            response_model: type[Any],
            **kwargs: Any,
        ) -> Any:
            if response_model is _AutonomousProfileLLMOutput:
                captured_required.append(kwargs.get("required_properties"))
                return _AutonomousProfileLLMOutput(
                    core_persona="<think>internal</think><i>Calmly</i> speaks Age < 30 without flinching.",
                    communication_style=["measured cadence", "dry humor"],
                    personality_traits=["observant", "patient"],
                    moral_code=["Never break an oath"],
                    quirks_flaws=["Taps knuckle on wood when thinking"],
                    mood_label="Calmly alert",
                    valence=0.1,
                    arousal=0.35,
                    core_drive="Uncover the truth behind the guild split.",
                    core_fear="Failing a sworn companion.",
                    default_want="Sound out locals politely.",
                    default_plan="Listen before speaking.",
                )
            raise AssertionError(response_model)

        monkeypatch.setattr(llm_client, "complete_structured", mock_complete_structured)

        # 1. Draft for unsaved creator form
        r_draft = client.post(
            "/api/personas/draft-autonomous-profile",
            json={
                "name": "Rowan Ash",
                "tagline": "Traveling archivist",
                "persona_bio": "Collects lost treaties.",
                "tags": ["archivist", "diplomat"],
                "world_id": world.id,
            },
        )
        assert r_draft.status_code == 200, r_draft.text
        prof = r_draft.json()["profile"]
        assert captured_required and set(captured_required[0] or []) == set(_AutonomousProfileLLMOutput.model_fields.keys())
        assert "<think>" not in prof["core_persona"]
        assert prof["core_persona"] == "Calmly speaks Age < 30 without flinching."
        assert prof["communication_style"] == ["measured cadence", "dry humor"]

        # 2. Create persona with autonomous_profile, GET & PUT partial / null clear
        r_create = client.post(
            "/api/personas",
            json={
                "name": "Rowan Ash",
                "tagline": "Traveling archivist",
                "autonomous_profile": prof,
            },
        )
        assert r_create.status_code == 201, r_create.text
        p_id = r_create.json()["id"]
        assert r_create.json()["autonomous_profile"]["core_persona"] == prof["core_persona"]

        r_update_bio = client.put(f"/api/personas/{p_id}", json={"tagline": "Senior archivist"})
        assert r_update_bio.status_code == 200
        assert r_update_bio.json()["autonomous_profile"] is not None

        # 3. Draft by persona_id offline fallback
        async def fail_llm(*_a: Any, **_kw: Any) -> Any:
            raise RuntimeError("offline")

        monkeypatch.setattr(llm_client, "complete_structured", fail_llm)
        monkeypatch.setattr("app.wizards.persona_profile_wizard.settings.allow_offline_fallback", True)
        r_fb = client.post(
            "/api/personas/draft-autonomous-profile",
            json={"persona_id": p_id, "director_note": "Make more cautious"},
        )
        assert r_fb.status_code == 200
        from app.schemas.persona import PersonaAutonomousProfile

        parsed_fb = PersonaAutonomousProfile.model_validate(r_fb.json()["profile"])
        assert has_minimum_autonomous_profile(parsed_fb) is True

        # 4. Content filter -> curated 422, default persona -> 400, missing world -> 404
        async def blocked_llm(*_a: Any, **_kw: Any) -> Any:
            raise ContentFilterBlockedError("safety detail")

        monkeypatch.setattr(llm_client, "complete_structured", blocked_llm)
        r_blk = client.post("/api/personas/draft-autonomous-profile", json={"name": "Rowan"})
        assert r_blk.status_code == 422
        assert "safety detail" not in r_blk.text

        r_def = client.post(
            "/api/personas/draft-autonomous-profile",
            json={"persona_id": default_persona_id_for_user(u.id)},
        )
        assert r_def.status_code == 400

        r_missing_world = client.post(
            "/api/personas/draft-autonomous-profile",
            json={"name": "Rowan", "world_id": "world_missing"},
        )
        assert r_missing_world.status_code == 404

        r_clear = client.put(f"/api/personas/{p_id}", json={"autonomous_profile": None})
        assert r_clear.status_code == 200
        assert r_clear.json()["autonomous_profile"] is None
    finally:
        main_module.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_character_start_rest_and_full_turn_engine_without_persona(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Direct Cast Character start works across POST /api/campaigns, Phase 1-5, Zone 1/4, GM Talk & Novelizer."""
    u = seed_user(empty_repo, username="char_start_u", display_name="Char Start")
    world = seed_world(
        empty_repo,
        owner_id=u.id,
        locations=[
            LocationNodeDraft(key="gate", name="North Gate", summary="Gate", description="Gate.", is_starting_location=True),
            LocationNodeDraft(key="yard", name="Timber Yard", summary="Yard", description="Yard."),
        ],
        edges=[
            LocationEdgeDraft(from_key="gate", to_key="yard", direction_label="East", reverse_direction_label="West")
        ],
    )
    by_name = {loc.name: loc for loc in world.locations}
    gate, yard = by_name["North Gate"], by_name["Timber Yard"]

    lyra = _seed_char_with_gear(empty_repo, u.id, world.id, "Lyra", scope="library")
    companion = _seed_char_with_gear(empty_repo, u.id, world.id, "Corin", scope="world_bundled")
    persona = empty_repo.create_persona(PersonaCreatePayload(name="Unused Persona"), owner_id=u.id)

    client = _authed_client(empty_repo, monkeypatch, u.id)
    try:
        # Reject combining persona_id + initial_pov_character_id or putting POV char in NPC party
        r_both = client.post(
            "/api/campaigns",
            json={
                "name": "Bad Both",
                "world_id": world.id,
                "persona_id": persona.id,
                "initial_pov_character_id": lyra.id,
            },
        )
        assert r_both.status_code == 422

        r_npc_party = client.post(
            "/api/campaigns",
            json={
                "name": "Bad Party",
                "world_id": world.id,
                "initial_pov_character_id": lyra.id,
                "starting_npc_parties": [{"name": "Band", "member_ids": [lyra.id]}],
            },
        )
        assert r_npc_party.status_code == 422

        # Create campaign directly as Lyra starting at Yard while Corin is at Gate
        monkeypatch.setattr(
            "app.routers.campaigns.generate_clerk_starting_placement",
            lambda **_kw: " *Corin waits by the gate.*",
        )
        r_ok = client.post(
            "/api/campaigns",
            json={
                "name": "Lyra Solo Horizon",
                "world_id": world.id,
                "initial_pov_character_id": lyra.id,
                "character_locations": {lyra.id: yard.id, companion.id: gate.id},
                "include_world_cast": True,
            },
        )
        assert r_ok.status_code == 200, r_ok.text
        bundle_data = r_ok.json()
        camp_id = bundle_data["campaign"]["id"]
        assert bundle_data["campaign"]["persona_id"] is None
        assert bundle_data["campaign"]["persona_character_id"] is None
        assert bundle_data["campaign"]["persona_snapshot"] is None
        assert bundle_data["campaign"]["active_pov_actor_id"] == lyra.id
        assert bundle_data["active_location"]["id"] == yard.id
        assert bundle_data["active_branch_turns"][-1]["pov_actor_id"] == lyra.id

        # Also verify direct world-bundled start (initial_pov_character_id=companion.id)
        r_wb = client.post(
            "/api/campaigns",
            json={
                "name": "Corin Bundled Start",
                "world_id": world.id,
                "initial_pov_character_id": companion.id,
                "include_world_cast": True,
            },
        )
        assert r_wb.status_code == 200, r_wb.text
        assert r_wb.json()["campaign"]["active_pov_actor_id"] == companion.id
        assert r_wb.json()["campaign"]["persona_id"] is None

        # Verify Zone 1 & Zone 4 prompt assembly with persona_snapshot=None + pov_actor_record=Lyra
        bundle = empty_repo.get_campaign_state_bundle(camp_id, owner_id=u.id)
        assert bundle is not None
        msgs = assemble_four_zone_messages(
            world=world,
            character=None,
            branch_turns=bundle.active_branch_turns,
            episodic_chunks=[],
            active_location=yard,
            neighbors=bundle.neighbor_locations,
            recalled_items=[],
            pre_turn=PreTurnAnalysis(),
            user_message="Inspect the timber stacks.",
            present_characters=[],
            character_name_map={},
            is_solo=True,
            persona_snapshot=None,
            current_player_state=bundle.current_persona_turn_state,
            active_pov_actor_id=lyra.id,
            persona_character_id=None,
            pov_actor_record=lyra,
        )
        assert "=== PLAYER / PROTAGONIST ===\nName: Lyra" in msgs[0]["content"]
        assert '<player_visible_equipment player="Lyra">' in msgs[-1]["content"]
        assert "Thermal Greatcoat" in msgs[-1]["content"]

        # Verify Phase 1 search roll uses "Lyra" instead of "Protagonist"
        async def fake_p1(*_a: Any, **_kw: Any) -> PreTurnLLMOutput:
            return PreTurnLLMOutput(is_search_action=True)

        monkeypatch.setattr("app.engine.phase1_pre.llm_client.complete_structured", fake_p1)
        p1_res = await run_phase1_pre_analysis(
            user_message="/search timber",
            character=None,
            active_location=yard,
            neighbors=bundle.neighbor_locations,
            present_characters=[],
            known_entities=[yard.name],
            dice_mode="auto",
            persona_snapshot=None,
            subject_character=lyra,
            subject_state=bundle.character_states[lyra.id],
            is_search_action=True,
            search_focus="timber",
        )
        assert p1_res.resolved_roll is not None
        assert p1_res.resolved_roll.character_name == "Lyra"

        # Verify GM Talk, GM Tools, and Novelizer label Lyra cleanly when persona_snapshot=None
        vis = _compute_branch_visibility(bundle)
        _, _, gm_party_block = _build_gm_world_scene_and_party_blocks(world, bundle, vis)
        assert "Active Controlled POV (Cast Character): Lyra" in gm_party_block
        mentions = search_gm_mentions(empty_repo, camp_id, u.id, q="Lyra")
        assert any(m.id == lyra.id and m.badge == "Active POV" for m in mentions)
        tool_res, _, _ = await execute_gm_tool(
            empty_repo,
            bundle=bundle,
            vis=vis,
            base_world_ids=set(),
            call=LlmToolCall(
                id="tc_p",
                name="get_campaign_entity",
                arguments={"kind": "persona", "query": "player"},
            ),
            emitted_proposals=[],
        )
        assert tool_res["name"] == "Lyra"
        nov_name, nov_pronouns = _resolve_persona_label(bundle)
        assert nov_name == "Lyra" and nov_pronouns == "she/her"

        # End-to-end Turn 1 execution on persona_id=None campaign preserves Lyra's starting gear
        async def fake_stream_chat(*_a: Any, **_kw: Any) -> Any:
            yield "*Splinters crunch beneath Lyra's boots as she checks the stacks.*"

        async def fake_structured(messages: list[dict[str, str]], response_model: type[Any], **_kw: Any) -> Any:
            if response_model.__name__ in ("PreTurnLLMOutput", "PreTurnWithRoutingLLMOutput"):
                return response_model()
            if response_model is WorldPostTurnDelta:
                return WorldPostTurnDelta(elapsed_minutes=3, transition_type="stay")
            if response_model is CharacterAgentDelta:
                return CharacterAgentDelta(mood_label="Alert")
            return response_model()

        monkeypatch.setattr(llm_client, "stream_chat", fake_stream_chat)
        monkeypatch.setattr(llm_client, "complete_structured", fake_structured)
        monkeypatch.setattr("app.engine.phase3_actor.llm_client.stream_chat", fake_stream_chat)
        monkeypatch.setattr("app.engine.phase1_pre.llm_client.complete_structured", fake_structured)
        monkeypatch.setattr("app.engine.phase5_clerk.llm_client.complete_structured", fake_structured)

        r_turn = client.post(
            f"/api/campaigns/{camp_id}/turns",
            json={"user_message": "Check the crates along the east wall."},
        )
        assert r_turn.status_code == 200, r_turn.text
        after_bundle = r_turn.json()
        lyra_st = after_bundle["character_states"][lyra.id]
        assert [it["name"] for it in lyra_st["equipped"]] == ["Thermal Greatcoat"]
        assert [it["name"] for it in lyra_st["inventory"]] == ["Encrypted Cipher"]
    finally:
        main_module.app.dependency_overrides.clear()
