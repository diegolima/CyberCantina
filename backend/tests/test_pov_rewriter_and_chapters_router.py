"""Engine and REST/SSE tests for Increment #4: POV Turn Replay Rewriter & Multi-POV Chapters."""

from __future__ import annotations

from collections.abc import AsyncIterator
import json
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app import main as main_module
from app.auth import get_current_user
from app.config import ModelProfile, settings
from app.db.repository import CantinaRepository
from app.engine.chapter_novelizer import (
    _pov_directive,
    build_chapter_transcript_blocks,
    stream_chapter_novelization,
)
from app.engine.llm_client import ContentFilterBlockedError
from app.engine.pov_rewriter import (
    rewrite_turn_for_pov,
    sanitize_turn_for_pov_rewriter,
)
from app.providers.resolver import ProviderUnavailableError
from app.routers import campaigns as campaigns_facade
from app.schemas.character import BaselinePsyche, CharacterStateSnapshot, CognitionBlock
from app.schemas.persona import PersonaAutonomousProfile, PersonaCreatePayload
from app.schemas.turn import (
    CharacterWhisper,
    DiceRollResult,
    PreTurnAnalysis,
    TurnNodeRecord,
    WorldStateSnapshot,
)
from tests.factories import seed_character, seed_linear_world, seed_user


def _parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for raw_block in text.strip().split("\n\n"):
        if not raw_block.strip():
            continue
        ev_name = "message"
        data_parts: list[str] = []
        for line in raw_block.splitlines():
            if line.startswith("event:"):
                ev_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_parts.append(line.split(":", 1)[1].strip())
        if data_parts:
            events.append((ev_name, json.loads("".join(data_parts))))
    return events


def _authed_client(
    repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch, user_id: str
) -> TestClient:
    user = repo.get_user_by_id(user_id)
    assert user is not None
    monkeypatch.setattr("app.routers.campaigns.get_repo", lambda: repo)
    main_module.app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(main_module.app)


def _snap(
    turn_id: str,
    character_id: str,
    location_id: str,
    *,
    actor_disclosures: dict[str, list[str]] | None = None,
) -> CharacterStateSnapshot:
    return CharacterStateSnapshot(
        turn_id=turn_id,
        character_id=character_id,
        current_location_id=location_id,
        mood_label="Calm",
        active_want="Observe",
        active_plan="Hold position",
        actor_disclosures=actor_disclosures or {},
    )


def _auto_profile() -> PersonaAutonomousProfile:
    return PersonaAutonomousProfile(
        baseline_psyche=BaselinePsyche(
            mood_label="Focused",
            core_drive="Expose the smugglers",
            core_fear="Losing the trail",
            default_want="Track every dock manifest",
            default_plan="Stay near the freight lift",
        ),
        core_persona="Sharp investigator who weighs evidence.",
        communication_style=["Crisp questions", "Dry understatement"],
    )


def _seed_two_char_campaign(repo: CantinaRepository) -> dict[str, Any]:
    u = seed_user(repo, username="pov4_user", display_name="POV4 U")
    world, locs = seed_linear_world(repo, owner_id=u.id)
    dock, alley, vault = locs[0], locs[1], locs[2]
    persona = repo.create_persona(
        PersonaCreatePayload(
            name="Deckard Zero",
            tagline="Courier",
            persona_bio="Works the harbor decks.",
            autonomous_profile=_auto_profile(),
        ),
        owner_id=u.id,
    )
    kira = seed_character(repo, owner_id=u.id, world_id=world.id, name="Kira")
    renn = seed_character(repo, owner_id=u.id, world_id=world.id, name="Renn")
    camp = repo.create_campaign(
        name="Harbor Relay",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, renn.id],
        persona_id=persona.id,
        opening_prose="*Harbor sirens hum over Dock Zero.*",
        owner_id=u.id,
    )
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
    persona_char_id = bundle.campaign.persona_character_id
    assert persona_char_id is not None
    t0 = bundle.active_branch_turns[-1]
    return {
        "user": u,
        "world": world,
        "dock": dock,
        "alley": alley,
        "vault": vault,
        "persona_char_id": persona_char_id,
        "kira": kira,
        "renn": renn,
        "campaign": bundle.campaign,
        "t0": t0,
    }


def _append_turn(
    repo: CantinaRepository,
    *,
    campaign_id: str,
    parent_turn: TurnNodeRecord,
    actor_id: str,
    pov_actor_id: str,
    user_message: str,
    raw_prose: str,
    active_location_id: str,
    character_states: dict[str, CharacterStateSnapshot],
    pre_turn: PreTurnAnalysis | None = None,
    cognitions: dict[str, CognitionBlock] | None = None,
    whispers: list[CharacterWhisper] | None = None,
) -> TurnNodeRecord:
    next_id = f"t_{parent_turn.depth_index + 1}_{pov_actor_id[-4:]}"
    return repo.save_turn_node(
        turn_id=next_id,
        campaign_id=campaign_id,
        parent_turn_id=parent_turn.id,
        depth_index=parent_turn.depth_index + 1,
        user_message=user_message,
        actor_id=actor_id,
        pov_actor_id=pov_actor_id,
        raw_prose=raw_prose,
        cognition=CognitionBlock(feeling="Primary speaker beat."),
        cognitions=cognitions or {},
        pre_turn=pre_turn or PreTurnAnalysis(),
        whispers=whispers or [],
        world_snapshot=WorldStateSnapshot(
            turn_id=next_id,
            world_timestamp=f"2026-06-01T12:0{parent_turn.depth_index + 1}:00Z",
            active_location_id=active_location_id,
        ),
        character_state=character_states.get(actor_id),
        extra_character_states=[
            st for cid, st in character_states.items() if cid != actor_id
        ],
        recalled_items=[],
    )


@pytest.mark.asyncio
async def test_pov_rewriter_sanitizes_whispers_cognitions_rolls_and_zero_cost_modes(
    empty_repo: CantinaRepository,
) -> None:
    """Pre-rewrite sanitization strips other whispers/cognitions/secret rolls; native & unwitnessed make zero LLM calls."""
    seeded = _seed_two_char_campaign(empty_repo)
    camp = seeded["campaign"]
    dock, vault = seeded["dock"], seeded["vault"]
    persona_id = seeded["persona_char_id"]
    kira, renn = seeded["kira"], seeded["renn"]
    t0 = seeded["t0"]

    t1 = _append_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t0,
        actor_id=kira.id,
        pov_actor_id=persona_id,
        user_message=(
            'Stay alert everyone.\n'
            '@Renn: "Hide the stolen ledger inside crate four."\n'
            '@Kira: "Watch the eastern ramp."'
        ),
        raw_prose="*Kira nodded toward the mist.* \"We move on my signal.\"",
        active_location_id=dock.id,
        pre_turn=PreTurnAnalysis(
            present_character_ids=[persona_id, kira.id, renn.id],
            character_rolls={
                kira.id: DiceRollResult(
                    character_id=kira.id,
                    action_description="Scan the eastern ramp",
                    skill_or_approach="Perception",
                    d20_raw=17,
                    modifier=2,
                    total=19,
                    difficulty_class=14,
                    outcome_tier="Clean Success",
                    narrative_directive="Spots motion.",
                ),
                renn.id: DiceRollResult(
                    character_id=renn.id,
                    is_choice_gate=True,
                    action_description="Palm secret detonator key",
                    skill_or_approach="Stealth",
                    d20_raw=19,
                    modifier=3,
                    total=22,
                    difficulty_class=18,
                    outcome_tier="Critical Success",
                    narrative_directive="SECRET_RENN_ROLL",
                ),
            },
        ),
        cognitions={
            kira.id: CognitionBlock(
                feeling="Vigilant over the fog-lit ramp.",
                recall="Shadow shifted behind crate four",
                want="Kira_PRIVATE_WANT: Do not trust Renn.",
                plan="Hold the east ramp",
            ),
            renn.id: CognitionBlock(
                feeling="Smug behind the manifest stack.",
                recall="Ledger is tucked away",
                want="RENN_SECRET_COG: Betray Deckard at midnight.",
                plan="Slip toward the vault",
            ),
        },
        whispers=[
            CharacterWhisper(character_id=kira.id, character_name="Kira", raw_lines=['@Kira: "Watch the eastern ramp."']),
            CharacterWhisper(character_id=renn.id, character_name="Renn", raw_lines=['@Renn: "Hide the stolen ledger inside crate four."']),
        ],
        character_states={
            persona_id: _snap("t_1", persona_id, dock.id),
            kira.id: _snap("t_1", kira.id, dock.id, actor_disclosures={persona_id: ["harbor_badge"]}),
            renn.id: _snap("t_1", renn.id, dock.id),
        },
    )

    # Unwitnessed turn: Kira moved offscreen to Vault while Deckard + Renn are at Dock
    t2_unwitnessed = _append_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t1,
        actor_id=renn.id,
        pov_actor_id=persona_id,
        user_message="Deckard hands Renn the vault cipher.",
        raw_prose="Renn pocketed the silver cipher key.",
        active_location_id=dock.id,
        pre_turn=PreTurnAnalysis(present_character_ids=[persona_id, renn.id]),
        character_states={
            persona_id: _snap("t_2", persona_id, dock.id),
            kira.id: _snap("t_2", kira.id, vault.id),
            renn.id: _snap("t_2", renn.id, dock.id),
        },
    )

    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=seeded["user"].id)

    packet = sanitize_turn_for_pov_rewriter(bundle, t1, viewer_actor_id=kira.id, ancestor_turns=[t0])
    assert "Watch the eastern ramp." in packet.visible_user_message
    assert "Stay alert everyone." in packet.visible_user_message
    assert "stolen ledger" not in packet.visible_user_message
    assert packet.viewer_cognition is not None
    assert "Kira_PRIVATE_WANT" in packet.viewer_cognition.want

    seen_prompts: list[str] = []

    class _RecordingLLM:
        async def complete_structured(
            self,
            messages: list[dict[str, str]],
            response_schema: type[Any],
            *,
            required_properties: list[str] | None = None,
            **kwargs: Any,
        ) -> Any:
            assert required_properties == ["pov_prose", "pov_action_summary"]
            seen_prompts.append("\n".join(m["content"] for m in messages))
            return response_schema.model_validate(
                {
                    "pov_prose": "<think>leaked trace</think><i>The eastern ramp</i> looked clear as Kira scanned the dock.",
                    "pov_action_summary": "<b>Kira</b> watched the eastern ramp.",
                }
            )

    res_witnessed = await rewrite_turn_for_pov(
        bundle, t1, viewer_actor_id=kira.id, ancestor_turns=[t0], llm=_RecordingLLM()  # type: ignore[arg-type]
    )
    assert res_witnessed.witness_mode == "witnessed"
    assert res_witnessed.pov_prose == "*The eastern ramp* looked clear as Kira scanned the dock."
    assert res_witnessed.pov_action_summary == "Kira watched the eastern ramp."
    assert "<think>" not in res_witnessed.pov_prose
    assert len(seen_prompts) == 1
    prompt_blob = seen_prompts[0]
    assert "RENN_SECRET_COG" not in prompt_blob
    assert "stolen ledger" not in prompt_blob
    assert "Palm secret detonator key" not in prompt_blob
    assert "d20" not in prompt_blob.lower()
    assert "Kira_PRIVATE_WANT" in prompt_blob
    assert "harbor_badge" in prompt_blob

    # Native (author == viewer) and Unwitnessed make ZERO LLM calls
    class _FailIfCalledLLM:
        async def complete_structured(self, *args: Any, **kwargs: Any) -> Any:
            raise AssertionError("LLM must not be called for native/unwitnessed turns")

    res_native = await rewrite_turn_for_pov(
        bundle, t1, viewer_actor_id=persona_id, ancestor_turns=[t0], llm=_FailIfCalledLLM()  # type: ignore[arg-type]
    )
    assert res_native.witness_mode == "native"
    assert res_native.pov_prose is None

    res_unwit = await rewrite_turn_for_pov(
        bundle, t2_unwitnessed, viewer_actor_id=kira.id, ancestor_turns=[t0, t1], llm=_FailIfCalledLLM()  # type: ignore[arg-type]
    )
    assert res_unwit.witness_mode == "unwitnessed"
    assert res_unwit.pov_prose is None

    # ContentFilterBlockedError must never be swallowed even when allow_offline_fallback=True
    class _ContentBlockedLLM:
        async def complete_structured(self, *args: Any, **kwargs: Any) -> Any:
            raise ContentFilterBlockedError("safety")

    with pytest.raises(ContentFilterBlockedError):
        await rewrite_turn_for_pov(
            bundle, t1, viewer_actor_id=kira.id, ancestor_turns=[t0], llm=_ContentBlockedLLM()  # type: ignore[arg-type]
        )

    # Generic provider error falls back deterministically when allow_offline_fallback=True without leaking whispers/secrets
    class _FailingLLM:
        async def complete_structured(self, *args: Any, **kwargs: Any) -> Any:
            raise ProviderUnavailableError("offline", code="offline")

    fb_res = await rewrite_turn_for_pov(
        bundle, t1, viewer_actor_id=kira.id, ancestor_turns=[t0], llm=_FailingLLM()  # type: ignore[arg-type]
    )
    assert fb_res.witness_mode == "witnessed"
    assert fb_res.pov_prose is not None
    assert "Watch the eastern ramp." in fb_res.pov_prose
    assert "stolen ledger" not in fb_res.pov_prose
    assert "RENN_SECRET_COG" not in fb_res.pov_prose


def test_pov_replay_mode_sse_stream_partial_resume_and_backfill(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SSE replay streams recent witnessed turns, commits per turn for resume, and supports backfill + replay-mode toggle."""
    seeded = _seed_two_char_campaign(empty_repo)
    u, camp, dock, vault = seeded["user"], seeded["campaign"], seeded["dock"], seeded["vault"]
    persona_id, kira = seeded["persona_char_id"], seeded["kira"]

    turns = [seeded["t0"]]
    for idx in range(1, 5):
        # Turn 2 is offscreen/unwitnessed for Kira; Turns 1, 3, 4 are witnessed
        kira_loc = vault.id if idx == 2 else dock.id
        present = [persona_id] if idx == 2 else [persona_id, kira.id]
        t = _append_turn(
            empty_repo,
            campaign_id=camp.id,
            parent_turn=turns[-1],
            actor_id=kira.id if idx != 2 else "__narrator__",
            pov_actor_id=persona_id,
            user_message=f"Canonical turn {idx} action.",
            raw_prose=f"Canonical turn {idx} prose.",
            active_location_id=dock.id,
            pre_turn=PreTurnAnalysis(present_character_ids=present),
            character_states={
                persona_id: _snap(f"t_{idx}", persona_id, dock.id),
                kira.id: _snap(f"t_{idx}", kira.id, kira_loc),
            },
        )
        turns.append(t)

    # Switch active POV to Kira in Cut mode first
    empty_repo.switch_campaign_pov(camp.id, kira.id, skip_handover=True, replay_mode="cut", owner_id=u.id)

    client = _authed_client(empty_repo, monkeypatch, u.id)
    try:
        # 1. PATCH /pov/replay-mode updates mode -> 'replay' and returns CampaignStateBundle
        patch_res = client.patch(
            f"/api/campaigns/{camp.id}/pov/replay-mode",
            json={"replay_mode": "replay"},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["campaign"]["pov_replay_mode"] == "replay"
        assert patch_res.json()["pov_views_by_turn_id"] == {}

        # 2. Recent window limit=2 covers Turns 3 & 4 (skipping unwitnessed Turn 2 and older Turn 1).
        # Fail on 2nd call with allow_offline_fallback=False -> Turn 3 stays committed, Turn 4 errors cleanly!
        monkeypatch.setattr(settings, "allow_offline_fallback", False)
        call_count = {"n": 0}

        class _FailSecondLLM:
            async def complete_structured(self, messages: Any, schema: type[Any], **kwargs: Any) -> Any:
                call_count["n"] += 1
                if call_count["n"] == 2:
                    raise ProviderUnavailableError("INTERNAL_SECRET_TRACE_DO_NOT_LEAK", code="rate_limit")
                return schema.model_validate(
                    {
                        "pov_prose": f"Kira's POV rewrite #{call_count['n']}.",
                        "pov_action_summary": f"Kira witnessed step #{call_count['n']}.",
                    }
                )

        monkeypatch.setattr(campaigns_facade, "llm_client", _FailSecondLLM())
        r_fail = client.post(
            f"/api/campaigns/{camp.id}/pov/replay/stream",
            json={"scope": "recent_window", "recent_limit": 2},
        )
        assert r_fail.status_code == 200
        evs_fail = _parse_sse(r_fail.text)
        assert evs_fail[0][0] == "start"
        assert evs_fail[0][1]["total"] == 2
        assert evs_fail[1][0] == "turn_committed"
        assert evs_fail[1][1]["turn_id"] == turns[3].id
        assert evs_fail[-1][0] == "error"
        assert "INTERNAL_SECRET_TRACE" not in evs_fail[-1][1]["detail"]
        assert evs_fail[-1][1]["completed"] == 1

        # Verify Turn 3 is already hydrated on bundle while Turn 4 is still uncached
        views_after_partial = empty_repo.get_turn_pov_views(camp.id, kira.id, owner_id=u.id)
        assert turns[3].id in views_after_partial
        assert turns[4].id not in views_after_partial

        # 3. Resume recent_window -> Turn 3 is skipped, only Turn 4 is rewritten!
        resume_calls: list[str] = []

        class _SuccessLLM:
            async def complete_structured(self, messages: Any, schema: type[Any], **kwargs: Any) -> Any:
                resume_calls.append(messages[1]["content"])
                return schema.model_validate(
                    {
                        "pov_prose": "Kira's resumed POV prose.",
                        "pov_action_summary": "Kira completed the observation.",
                    }
                )

        monkeypatch.setattr(campaigns_facade, "llm_client", _SuccessLLM())
        r_resume = client.post(
            f"/api/campaigns/{camp.id}/pov/replay/stream",
            json={"scope": "recent_window", "recent_limit": 2},
        )
        assert r_resume.status_code == 200
        evs_resume = _parse_sse(r_resume.text)
        assert evs_resume[0][1]["turn_ids"] == [turns[4].id]
        assert evs_resume[1][0] == "turn_committed"
        assert evs_resume[-1][0] == "complete"
        assert len(resume_calls) == 1

        # 4. Backfill earlier turns -> rewrites ONLY Turn 1 (never Turn 2 unwitnessed, never already-cached 3/4)
        r_backfill = client.post(
            f"/api/campaigns/{camp.id}/pov/replay/stream",
            json={"scope": "earlier_backfill", "recent_limit": 2},
        )
        assert r_backfill.status_code == 200
        evs_backfill = _parse_sse(r_backfill.text)
        assert evs_backfill[0][1]["turn_ids"] == [turns[1].id]
        assert evs_backfill[-1][0] == "complete"

        # 5. Canonical turn_nodes.raw_prose & user_message stay strictly untouched
        fresh_bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=u.id)
        assert fresh_bundle.pov_views_by_turn_id[turns[3].id].pov_prose == "Kira's POV rewrite #1."
        assert fresh_bundle.active_branch_turns[3].raw_prose == "Canonical turn 3 prose."
        assert fresh_bundle.active_branch_turns[3].user_message == "Canonical turn 3 action."
    finally:
        main_module.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_chapter_novelizer_handles_multi_pov_shifts_and_switched_pov(
    empty_repo: CantinaRepository,
) -> None:
    """chapter_novelizer labels per-turn POV authors, emits Viewpoint Shift markers, and adapts directives."""
    seeded = _seed_two_char_campaign(empty_repo)
    camp, dock, vault = seeded["campaign"], seeded["dock"], seeded["vault"]
    persona_id, kira = seeded["persona_char_id"], seeded["kira"]
    t0 = seeded["t0"]

    t1 = _append_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t0,
        actor_id=kira.id,
        pov_actor_id=persona_id,
        user_message="Deckard checks the gate lock.",
        raw_prose="The brass latch clicked shut.",
        active_location_id=dock.id,
        character_states={
            persona_id: _snap("t_1", persona_id, dock.id),
            kira.id: _snap("t_1", kira.id, dock.id),
        },
    )
    t2 = _append_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t1,
        actor_id=seeded["renn"].id,
        pov_actor_id=kira.id,
        user_message="Kira confronts Renn by the vault hatch.",
        raw_prose="Renn froze with one hand on the wheel.",
        active_location_id=vault.id,
        character_states={
            persona_id: _snap("t_2", persona_id, dock.id),
            kira.id: _snap("t_2", kira.id, vault.id),
        },
    )
    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=seeded["user"].id)

    blocks = build_chapter_transcript_blocks([t0, t1, t2], bundle)
    joined = "\n\n".join(b.text for b in blocks)
    assert "[Active POV: Deckard Zero" in joined
    assert "[Viewpoint Shift -> Active POV: Kira" in joined
    assert "Deckard Zero: Deckard checks the gate lock." in joined
    assert "Kira: Kira confronts Renn by the vault hatch." in joined

    directive_multi = _pov_directive("third_person", bundle, turns=[t0, t1, t2])
    assert "multiple rotating viewpoints (Deckard Zero, Kira)" in directive_multi

    # Single-POV chapter after switching entirely to Kira -> directive follows Kira, not retired Persona
    directive_kira = _pov_directive("first_person", bundle, turns=[t2])
    assert "Kira" in directive_kira
    assert "Deckard Zero" not in directive_kira

    seen_system_prompts: list[str] = []

    class _ChapterLLM:
        async def stream_chat(self, messages: list[dict[str, str]], **kwargs: Any) -> AsyncIterator[str]:
            seen_system_prompts.append(messages[0]["content"])
            yield "Deckard secured the lock.\n\n* * *\n\nKira barred the hatch."

        async def complete_structured(self, messages: Any, schema: type[Any], **kwargs: Any) -> Any:
            return schema(title="Harbor Shift", summary="Deckard and Kira hold two fronts.")

    events: list[dict[str, Any]] = []
    async for ev in stream_chapter_novelization(
        [t0, t1, t2],
        bundle,
        world_name=seeded["world"].name,
        chapter_number=1,
        chapter_profile=ModelProfile(model="test-actor"),
        clerk_profile=ModelProfile(model="test-clerk"),
        chapter_max_tokens=1024,
        resolved_prompts={},
        pov_mode="third_person",
        llm=_ChapterLLM(),  # type: ignore[arg-type]
    ):
        events.append(ev)

    assert "Deckard Zero, Kira" in seen_system_prompts[0]
    assert any(ev.get("event") == "complete" and "Kira barred the hatch." in str(ev.get("novel_prose")) for ev in events)
