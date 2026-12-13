"""Phase D unit & integration tests for bundled wake-up gate, dormant fast-path, and met tracking."""

from __future__ import annotations

from collections.abc import AsyncIterator
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.auth import get_current_user
from app.db.repository import CantinaRepository
from app.engine.bundled_activation import (
    evaluate_bundled_character_activations,
    filter_eligible_mention_characters,
    is_bundled_character_promoted,
)
from app.engine.context.assembler import assemble_four_zone_messages
from app.engine.mentions import decompose_user_message
from app.engine.phase1_pre.analysis import run_phase1_pre_analysis
from app.main import app
from app.schemas.appointments import AppointmentAttendee, AppointmentEntry
from app.schemas.character import (
    BaselinePsyche,
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
    WorldCastCreatePayload,
)
from app.schemas.party import MovementPlan, PartyRecord, USER_PARTY_MEMBER_ID
from app.schemas.turn import (
    MechanicsTrigger,
    PreTurnAnalysis,
    PreTurnLLMOutput,
    TurnNodeRecord,
    TurnSubmitRequest,
    WorldPostTurnDelta,
    WorldStateSnapshot,
)
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft
from tests.factories import (
    seed_campaign,
    seed_character,
    seed_user,
    seed_world,
)


def _make_char(
    id: str,
    name: str,
    tagline: str = "Local",
    *,
    character_scope: str = "library",
    world_id: str | None = None,
    address_aliases: list[str] | None = None,
    core_persona: str = "Grounded persona.",
) -> CharacterRecord:
    return CharacterRecord(
        id=id,
        name=name,
        tagline=tagline,
        core_persona=core_persona,
        baseline_psyche=BaselinePsyche(
            mood_label="Calm",
            valence=0.1,
            arousal=0.3,
            core_drive="Stay steady",
            core_fear="Losing control",
            default_want="Observe",
            default_plan="Respond naturally",
        ),
        character_scope=character_scope,  # type: ignore[arg-type]
        world_id=world_id,
        address_aliases=address_aliases or [],
        created_at="2026-01-01T00:00:00Z",
    )


def _setup(tmp_path: Path, monkeypatch: Any) -> tuple[CantinaRepository, TestClient]:
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    repo = CantinaRepository(str(tmp_path / "phase_d.db"), media_dir=str(media_dir))
    repo.init_db()
    monkeypatch.setattr("app.dependencies.get_repo", lambda: repo)
    monkeypatch.setattr("app.routers.campaigns.get_repo", lambda: repo)
    client = TestClient(app)
    return repo, client


def test_activation_gate_matching_length_gates_whispers_and_stickiness() -> None:
    lead = _make_char(
        "char_lead",
        "Kira",
        "Hunter",
        character_scope="library",
        address_aliases=["chief"],
    )
    mara = _make_char(
        "char_mara",
        "Mara",
        "Bartender",
        character_scope="world_bundled",
        world_id="world_1",
        address_aliases=["boss", "bartender", "tomas"],
    )
    all_chars = [lead, mara]

    # 1. Whisper to Kira mentioning "bartender" inside Kira's private whisper does NOT wake Mara.
    w_msg = decompose_user_message('@Kira: "hey bartender, watch out"', all_chars, {"char_lead", "char_mara"})
    res_whisper = evaluate_bundled_character_activations(
        present_characters=all_chars,
        decomposed_message=w_msg,
        parent_turn=None,
    )
    assert [c.id for c in res_whisper.awake_characters] == ["char_lead"]
    assert [c.id for c in res_whisper.dormant_bundled_characters] == ["char_mara"]

    # 2. Direct @Mara whisper wakes Mara.
    direct_msg = decompose_user_message('@Mara: "Pour another."', all_chars, {"char_lead", "char_mara"})
    res_direct = evaluate_bundled_character_activations(
        present_characters=all_chars,
        decomposed_message=direct_msg,
        parent_turn=None,
    )
    assert "char_mara" in [c.id for c in res_direct.awake_characters]
    assert res_direct.wake_reasons["char_mara"] == "mention"

    # 3. Length-gated fuzzy matching on <5 / 5..7 / >=8 chars and stopwords.
    # <5 chars ("boss"): typo "bose" must NOT fuzzy match.
    short_typo = decompose_user_message("Excuse me bose, got news?", all_chars, {"char_lead", "char_mara"})
    res_short = evaluate_bundled_character_activations(
        present_characters=all_chars,
        decomposed_message=short_typo,
        parent_turn=None,
    )
    assert [c.id for c in res_short.dormant_bundled_characters] == ["char_mara"]

    # Exact <5 alias ("boss") DOES match; stopwords never false-trigger.
    short_exact = decompose_user_message("Excuse me boss, got news?", all_chars, {"char_lead", "char_mara"})
    assert "char_mara" in evaluate_bundled_character_activations(
        present_characters=all_chars,
        decomposed_message=short_exact,
        parent_turn=None,
    ).wake_reasons

    # 5..7 chars ("tomas"): dist 1 ("tmoas") matches; dist 2 ("txmxs") does NOT match.
    t5_ok = decompose_user_message("Hello tmoas, how are things?", all_chars, {"char_lead", "char_mara"})
    assert evaluate_bundled_character_activations(
        present_characters=all_chars, decomposed_message=t5_ok, parent_turn=None
    ).wake_reasons.get("char_mara") == "fuzzy_alias"
    t5_far = decompose_user_message("Hello txmxs, how are things?", all_chars, {"char_lead", "char_mara"})
    assert "char_mara" not in evaluate_bundled_character_activations(
        present_characters=all_chars, decomposed_message=t5_far, parent_turn=None
    ).wake_reasons

    # >=8 chars ("bartender"): dist 2 ("bartndrr") matches; dist 3 ("brtxndrr") does NOT match.
    t8_ok = decompose_user_message("Ask the bartndrr for water.", all_chars, {"char_lead", "char_mara"})
    assert evaluate_bundled_character_activations(
        present_characters=all_chars, decomposed_message=t8_ok, parent_turn=None
    ).wake_reasons.get("char_mara") == "fuzzy_alias"
    t8_far = decompose_user_message("Ask the brtxndrr for water.", all_chars, {"char_lead", "char_mara"})
    assert "char_mara" not in evaluate_bundled_character_activations(
        present_characters=all_chars, decomposed_message=t8_far, parent_turn=None
    ).wake_reasons

    # 4. 1-turn stickiness when parent_turn had Mara active, cancelled on redirect to Kira.
    prev_turn = TurnNodeRecord(
        id="turn_prev",
        campaign_id="camp_1",
        depth_index=1,
        user_message="Hey Mara",
        actor_id="char_mara",
        raw_prose="Mara wipes a glass.",
        cognition=CognitionBlock(recall="...", feeling="calm", want="serve", plan="listen"),
        pre_turn=PreTurnAnalysis(active_speaker_id="char_mara", speaker_order=["char_mara"]),
        world_snapshot=WorldStateSnapshot(
            turn_id="turn_prev",
            world_timestamp="2026-01-01 10:00",
            active_location_id="loc_1",
        ),
        created_at="2026-01-01T10:00:00Z",
    )
    followup = decompose_user_message("Have you seen the courier tonight?", all_chars, {"char_lead", "char_mara"})
    res_sticky = evaluate_bundled_character_activations(
        present_characters=all_chars,
        decomposed_message=followup,
        parent_turn=prev_turn,
    )
    assert res_sticky.wake_reasons.get("char_mara") == "sticky_followup"

    redirect_pub = decompose_user_message("Kira, what do you make of that?", all_chars, {"char_lead", "char_mara"})
    res_redir = evaluate_bundled_character_activations(
        present_characters=all_chars,
        decomposed_message=redirect_pub,
        parent_turn=prev_turn,
    )
    assert [c.id for c in res_redir.dormant_bundled_characters] == ["char_mara"]

    # 5. Zero-library safety net wakes bundled character even without address match.
    solo_bundled_msg = decompose_user_message("I look around quietly.", [mara], {"char_mara"})
    res_safety = evaluate_bundled_character_activations(
        present_characters=[mara],
        decomposed_message=solo_bundled_msg,
        parent_turn=None,
    )
    assert res_safety.wake_reasons.get("char_mara") == "no_library_safety_net"


def test_phase1_captures_raw_selection_and_excludes_dormant_padding(
    monkeypatch: Any,
) -> None:
    import asyncio
    from app.schemas.world import LocationNode

    lead = _make_char("char_lead", "Kira", "Detective", character_scope="library")
    mara = _make_char(
        "char_mara",
        "Mara",
        "Bartender",
        character_scope="world_bundled",
        world_id="world_1",
        address_aliases=["boss"],
    )
    loc = LocationNode(id="loc_1", world_id="world_1", name="Tavern", summary="Warm room", description="Oak bar.")

    captured_prompts: list[str] = []

    class _FakeLLM:
        async def complete_structured(self, messages: list[dict[str, str]], schema_cls: Any, **kwargs: Any) -> Any:
            captured_prompts.append(messages[-1]["content"])
            return PreTurnLLMOutput(
                active_speaker_id="char_lead",
                speaker_order=["char_lead"],
            )

    monkeypatch.setattr("app.engine.phase1_pre.llm_client", _FakeLLM())

    analysis = asyncio.run(
        run_phase1_pre_analysis(
            user_message="I inspect the barstools.",
            character=lead,
            active_location=loc,
            neighbors=[],
            known_entities=[],
            present_characters=[lead, mara],
            previous_speaker_id="char_lead",
        )
    )
    assert "Background Locals Present (Tavern" in captured_prompts[0]
    assert "[aliases: boss]" in captured_prompts[0]
    assert analysis.phase1_selected_bundled_ids == []
    # Fallback padding must NOT force unselected bundled Mara into speaker_order.
    assert analysis.speaker_order == ["char_lead"]

    # When LLM explicitly picks Mara in raw PreTurnLLMOutput, capture her ID before normalization.
    class _FakeSelectsMaraLLM:
        async def complete_structured(self, messages: list[dict[str, str]], schema_cls: Any, **kwargs: Any) -> Any:
            return PreTurnLLMOutput(
                active_speaker_id="char_lead",
                speaker_order=["char_lead", "char_mara"],
            )

    monkeypatch.setattr("app.engine.phase1_pre.llm_client", _FakeSelectsMaraLLM())
    selected_analysis = asyncio.run(
        run_phase1_pre_analysis(
            user_message="The noise startles everyone nearby.",
            character=lead,
            active_location=loc,
            neighbors=[],
            known_entities=[],
            present_characters=[lead, mara],
            previous_speaker_id="char_lead",
        )
    )
    assert selected_analysis.phase1_selected_bundled_ids == ["char_mara"]
    assert "char_mara" in selected_analysis.speaker_order


def test_remote_comms_discovery_gating_and_zone4_isolation() -> None:
    lead = _make_char("char_lead", "Kira", "Detective", character_scope="library")
    offsite_unmet = _make_char(
        "char_cellar",
        "Cellar Keeper",
        "Archivist",
        character_scope="world_bundled",
        world_id="world_1",
    )
    dormant_local = _make_char(
        "char_mara",
        "Mara",
        "Bartender",
        core_persona="SECRET_PERSONA_TOKEN_NEVER_IN_ZONE1",
        character_scope="world_bundled",
        world_id="world_1",
    )

    # Off-site unmet bundled character excluded in Player Mode unless met, promoted, or GM Mode.
    eligible_player = filter_eligible_mention_characters(
        [lead, offsite_unmet],
        present_character_ids={"char_lead"},
        met_character_ids=[],
        parties=[],
        character_states={},
        unlock_lore=False,
    )
    assert [c.id for c in eligible_player] == ["char_lead"]

    # Promoted via active player appointment -> eligible even off-site.
    appt_plan = MovementPlan(
        mode="routine",
        appointments=[
            AppointmentEntry(
                id="appt_1",
                scheduled_arrival_at="2026-01-01 12:00",
                location_id="loc_1",
                status="pending",
                meeting_with=[AppointmentAttendee(kind="player", name="Player")],
            )
        ],
    )
    eligible_promoted = filter_eligible_mention_characters(
        [lead, offsite_unmet],
        present_character_ids={"char_lead"},
        met_character_ids=[],
        parties=[],
        character_states={
            "char_cellar": CharacterStateSnapshot(
                turn_id="t0",
                character_id="char_cellar",
                current_location_id="loc_2",
                mood_label="Calm",
                active_want="Archive texts",
                active_plan="Catalog cellar",
                movement_plan=appt_plan,
            )
        },
        unlock_lore=False,
    )
    assert [c.id for c in eligible_promoted] == ["char_lead", "char_cellar"]

    # Met -> eligible; GM Mode -> eligible.
    assert len(
        filter_eligible_mention_characters(
            [lead, offsite_unmet],
            present_character_ids={"char_lead"},
            met_character_ids=["char_cellar"],
            parties=[],
            character_states={},
            unlock_lore=False,
        )
    ) == 2
    assert len(
        filter_eligible_mention_characters(
            [lead, offsite_unmet],
            present_character_ids={"char_lead"},
            met_character_ids=[],
            parties=[],
            character_states={},
            unlock_lore=True,
        )
    ) == 2

    # Zone 1 + Zone 4 message isolation check: dormant_local never leaks full sheet into Zone 1.
    from app.schemas.world import LocationNode, WorldGlobalRules, WorldRecord

    world = WorldRecord(
        id="world_1",
        name="TestWorld",
        global_rules=WorldGlobalRules(setting_overview="Dockside tavern."),
        locations=[
            LocationNode(
                id="loc_1",
                world_id="world_1",
                name="Bar",
                summary="Bar",
                description="Smoky.",
                is_starting_location=True,
            )
        ],
        created_at="2026-01-01T00:00:00Z",
    )
    snap = WorldStateSnapshot(turn_id="t0", world_timestamp="2026-01-01 10:00", active_location_id="loc_1")
    turn0 = TurnNodeRecord(
        id="t0",
        campaign_id="camp_1",
        depth_index=0,
        user_message="[Start]",
        actor_id="char_lead",
        raw_prose="Started.",
        cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(active_speaker_id="char_lead", speaker_order=["char_lead"]),
        world_snapshot=snap,
        character_state=CharacterStateSnapshot(
            turn_id="t0",
            character_id="char_lead",
            current_location_id="loc_1",
            mood_label="Calm",
            active_want="Investigate",
            active_plan="Talk to Kira",
        ),
        created_at="2026-01-01T10:00:00Z",
    )
    msgs = assemble_four_zone_messages(
        world=world,
        character=lead,
        branch_turns=[turn0],
        episodic_chunks=[],
        active_location=world.locations[0],
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(active_speaker_id="char_lead", speaker_order=["char_lead"]),
        user_message="Kira, take a seat.",
        present_characters=[lead],
        dormant_bundled_characters=[dormant_local],
    )
    full_prompt = "\n".join(m["content"] for m in msgs)
    assert "SECRET_PERSONA_TOKEN_NEVER_IN_ZONE1" not in full_prompt
    assert "<background_locals_present>" in full_prompt
    assert "Mara — Bartender (passive ambiance unless directly addressed)" in full_prompt


def test_dormant_phase5_fast_path_and_met_tracking_on_turn_and_overrides(
    tmp_path: Path, monkeypatch: Any
) -> None:
    repo, client = _setup(tmp_path, monkeypatch)
    user = seed_user(repo, user_id="u_d1", username="runner")
    app.dependency_overrides[get_current_user] = lambda: user

    p3_present_ids: list[str] = []
    char_agent_calls: list[str] = []

    async def _fake_p1(**kwargs: Any) -> PreTurnAnalysis:
        target = next(
            (c for c in kwargs["present_characters"] if c.character_scope != "world_bundled"),
            kwargs["present_characters"][0],
        )
        return PreTurnAnalysis(
            active_speaker_id=target.id,
            speaker_order=[target.id],
            mechanics_check=MechanicsTrigger(requires_roll=False),
            phase1_selected_bundled_ids=[],
        )

    async def _fake_p3(**kwargs: Any) -> dict[str, CognitionBlock]:
        p3_present_ids.extend(c.id for c in kwargs["context"].present_characters)
        return {
            c.id: CognitionBlock(recall="x", feeling="calm", want="talk", plan="reply")
            for c in kwargs["context"].present_characters
        }

    async def _fake_stream_p4(*args: Any, **kwargs: Any) -> AsyncIterator[dict[str, Any]]:
        cog = CognitionBlock(recall="x", feeling="calm", want="talk", plan="reply")
        yield {"event": "token", "data": {"token": "Kira nods toward the quiet room."}}
        yield {
            "event": "actor_finished",
            "data": {"cognition": cog.model_dump(), "raw_prose": "Kira nods toward the quiet room."},
        }

    class _FakeClerkLLM:
        async def complete_structured(self, messages: list[dict[str, str]], schema_cls: Any, **kwargs: Any) -> Any:
            return WorldPostTurnDelta(
                elapsed_minutes=15,
                notable_event_summary="Quiet exchange.",
            )

    async def _fake_char_agent(**kwargs: Any) -> Any:
        char_agent_calls.append(kwargs["character"].id)
        from app.schemas.turn import CharacterAgentDelta

        return CharacterAgentDelta(mood_label="Focused")

    monkeypatch.setattr("app.routers.campaign_routes.turn_streaming.run_phase1_pre_analysis", _fake_p1)
    monkeypatch.setattr("app.routers.campaign_routes.turn_streaming.run_phase3_multi_cognition", _fake_p3)
    monkeypatch.setattr("app.routers.campaign_routes.turn_streaming.stream_phase4_prose", _fake_stream_p4)
    monkeypatch.setattr("app.engine.phase5_clerk.llm_client", _FakeClerkLLM())
    monkeypatch.setattr("app.engine.phase5_clerk.run_character_post_turn_agent", _fake_char_agent)

    try:
        world = seed_world(
            repo,
            owner_id=user.id,
            name="Harbor",
            locations=[
                LocationNodeDraft(id="l1", key="l1", name="Dock", summary="Dock", description="Pier.", is_starting_location=True),
                LocationNodeDraft(id="l2", key="l2", name="Office", summary="Office", description="Back office.", is_character_starting_location=True),
            ],
            edges=[
                LocationEdgeDraft(id="e1", from_key="l1", to_key="l2", direction_label="door", distance_meters=20.0),
                LocationEdgeDraft(id="e2", from_key="l2", to_key="l1", direction_label="out", distance_meters=20.0),
            ],
        )
        dock = next(l for l in world.locations if l.name == "Dock")
        office = next(l for l in world.locations if l.name == "Office")

        lead = seed_character(repo, owner_id=user.id, world_id=world.id, name="Kira")
        mara = repo.create_world_bundled_character(
            world.id,
            WorldCastCreatePayload(
                name="Mara",
                tagline="Dockmaster",
                core_persona="Logs ships.",
                default_starting_location_id=dock.id,
            ),
            owner_id=user.id,
        )
        clerk_npc = repo.create_world_bundled_character(
            world.id,
            WorldCastCreatePayload(
                name="Clerk",
                tagline="Bookkeeper",
                core_persona="Stays in the back office.",
                default_starting_location_id=office.id,
            ),
            owner_id=user.id,
        )

        camp = seed_campaign(
            repo,
            owner_id=user.id,
            world_id=world.id,
            character_id=lead.id,
            start_focus="character",
        )
        # Mara started co-located; Clerk started in Office -> met has [lead, mara].
        leaf0 = repo.get_turn_node(camp.active_leaf_turn_id or "")
        assert set(leaf0.world_snapshot.met_character_ids) == {lead.id, mara.id}

        # Run a turn addressing Kira only -> Mara stays dormant in Phase 3 & Phase 5!
        res = client.post(
            f"/api/campaigns/{camp.id}/turns",
            json=TurnSubmitRequest(user_message="Kira, check the manifest.").model_dump(),
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert p3_present_ids == [lead.id]
        # Character post-turn LLM called ONLY for Kira, NEVER for dormant Mara!
        assert char_agent_calls == [lead.id]
        # CARE deterministic decay still updated Mara's care_state timestamp (+15 min).
        mara_state = body["active_branch_turns"][-1]["character_states"][mara.id]
        assert mara_state["care_state"]["state_elapsed_minutes"] == 15

        # Manual character relocation moving off-site Clerk into Dock adds Clerk to met_character_ids!
        reloc = repo.override_character_location(
            camp.id, clerk_npc.id, dock.id, owner_id=user.id
        )
        leaf_after_char_override = reloc.active_branch_turns[-1]
        assert clerk_npc.id in leaf_after_char_override.world_snapshot.met_character_ids

        # Test manual player location override into Office updates met_character_ids as well.
        clerk_npc2 = repo.create_world_bundled_character(
            world.id,
            WorldCastCreatePayload(
                name="Archivist",
                tagline="Keeper",
                core_persona="Files ledgers.",
                default_starting_location_id=office.id,
            ),
            owner_id=user.id,
        )
        camp2 = seed_campaign(
            repo,
            owner_id=user.id,
            world_id=world.id,
            character_id=lead.id,
            start_focus="character",
        )
        assert clerk_npc2.id not in repo.get_turn_node(camp2.active_leaf_turn_id or "").world_snapshot.met_character_ids
        moved_bundle = repo.override_campaign_location(
            camp2.id, office.id, move_mode="alone", owner_id=user.id
        )
        assert clerk_npc2.id in moved_bundle.active_branch_turns[-1].world_snapshot.met_character_ids
        assert json.loads(json.dumps(moved_bundle.active_branch_turns[-1].world_snapshot.met_character_ids))

        # 0-lead campaign turn with inline override_location_id must not crash in context_setup!
        monkeypatch.setattr("app.routers.campaigns.get_repo", lambda: repo)
        zero_lead_camp = repo.create_campaign(
            name="Solo Override Run",
            world_id=world.id,
            character_ids=[],
            owner_id=user.id,
            skip_turn_0_cognition=True,
            include_world_cast=True,
        )
        override_res = client.post(
            f"/api/campaigns/{zero_lead_camp.id}/turns",
            json=TurnSubmitRequest(
                user_message="Walk into the back office.",
                override_location_id=office.id,
            ).model_dump(),
        )
        assert override_res.status_code == 200, override_res.text

        # Player party holding an active appointment naming a non-member bundled char promotes them.
        player_party = PartyRecord(
            id="p_player",
            name="Player Party",
            member_ids=[USER_PARTY_MEMBER_ID, lead.id],
            leader_id=USER_PARTY_MEMBER_ID,
            location_id=dock.id,
            movement_plan=MovementPlan(
                mode="manual",
                target_location_ids=[],
                appointments=[
                    AppointmentEntry(
                        id="appt_party_char",
                        scheduled_arrival_at="2026-01-01 21:00",
                        location_id=dock.id,
                        status="pending",
                        meeting_with=[AppointmentAttendee(kind="character", id=mara.id)],
                    )
                ],
            ),
        )
        assert is_bundled_character_promoted(mara.id, [player_party], {}) is True
        npc_only_party = PartyRecord(
            id="p_npc",
            name="Other NPCs",
            member_ids=[lead.id, clerk_npc.id],
            leader_id=lead.id,
            location_id=dock.id,
            movement_plan=player_party.movement_plan,
        )
        assert is_bundled_character_promoted(mara.id, [npc_only_party], {}) is False
    finally:
        app.dependency_overrides.clear()
