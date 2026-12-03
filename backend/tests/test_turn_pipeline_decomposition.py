"""Unit and contract tests for Stage 1 & Stage 2 turn pipeline decomposition."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.config import settings
from app.db.repository import CantinaRepository
from app.engine import phase5_clerk
from app.engine.character_agent import run_character_post_turn_agent
from app.engine.clerk import pipeline as clerk_pipeline
from app.engine.clerk.context import (
    resolve_character_agent_fn,
    resolve_clerk_llm_client,
    resolve_routine_extractor_fn,
    should_fast_path_passive_bystander,
)
from app.engine.clerk.objectives import resolve_post_turn_arc_objective
from app.engine.llm_client import llm_client
from app.engine.mentions import DecomposedUserMessage
from app.engine.routine_extractor import extract_party_routine_from_turn
from app.routers import campaigns as campaigns_facade
from app.routers.campaign_routes import turn_streaming
from app.routers.campaign_routes.turn_exec.context_setup import prepare_turn_context
from app.routers.campaign_routes.turn_exec.types import (
    TurnExecutionContext,
    assert_parent_turn_finalized,
    format_sse_error_event,
    parse_search_slash_command,
    resolve_turn_attr,
)
from app.schemas.character import CharacterObjective, CognitionBlock
from app.schemas.party import PartyActionSpec
from app.schemas.turn import (
    CharacterAgentDelta,
    CharacterChoiceOption,
    CharacterChoiceSet,
    Phase4ProgressEvent,
    Phase5ProgressEvent,
    PreTurnAnalysis,
    TurnSubmitRequest,
)
from tests.factories import seed_minimal_scenario


def test_resolve_turn_attr_precedence_across_facades(monkeypatch) -> None:
    """Verify resolve_turn_attr prefers turn_streaming, then campaigns, else default."""
    orig = campaigns_facade.resolve_effective_models
    assert turn_streaming.resolve_effective_models is orig
    assert resolve_turn_attr("resolve_effective_models", orig) is orig

    camp_sentinel = object()
    ts_sentinel = object()

    monkeypatch.setattr(campaigns_facade, "resolve_effective_models", camp_sentinel)
    assert resolve_turn_attr("resolve_effective_models", orig) is camp_sentinel

    monkeypatch.setattr(turn_streaming, "resolve_effective_models", ts_sentinel)
    assert resolve_turn_attr("resolve_effective_models", orig) is ts_sentinel


def test_clerk_monkeypatch_resolvers_honor_facades(monkeypatch) -> None:
    """Verify _resolve_routine_extractor_fn and _resolve_character_agent_fn honor facade patches."""
    assert resolve_routine_extractor_fn() is extract_party_routine_from_turn
    assert resolve_character_agent_fn() is run_character_post_turn_agent

    fake_extractor = object()
    fake_agent = object()

    monkeypatch.setattr(phase5_clerk, "extract_party_routine_from_turn", fake_extractor, raising=False)
    assert resolve_routine_extractor_fn() is fake_extractor

    # clerk.pipeline takes priority over phase5_clerk when patched
    pipeline_extractor = object()
    monkeypatch.setattr(clerk_pipeline, "extract_party_routine_from_turn", pipeline_extractor)
    assert resolve_routine_extractor_fn() is pipeline_extractor

    monkeypatch.setattr(phase5_clerk, "run_character_post_turn_agent", fake_agent)
    assert resolve_character_agent_fn() is fake_agent


async def test_prepare_turn_context_yields_choices_adjusted_before_party_validation(
    empty_repo: CantinaRepository,
    monkeypatch,
) -> None:
    """Verify choices_adjusted emits before /party command validation can fail with 422."""
    scenario = seed_minimal_scenario(empty_repo)
    monkeypatch.setattr(turn_streaming, "get_repo", lambda: empty_repo)

    ctx = TurnExecutionContext(
        campaign_id=scenario.campaign.id,
        req=TurnSubmitRequest(
            user_message="/party kick nonexistent-member",
            party_action=PartyActionSpec(
                kind="kick", target_character_ids=["nonexistent-member"]
            ),
            character_choices={
                "char_not_in_room": CharacterChoiceSet(
                    options=[CharacterChoiceOption(label="Stay silent")]
                )
            },
        ),
        owner_id=scenario.user.id,
    )

    emitted: list[dict] = []
    gen = prepare_turn_context(ctx)
    with pytest.raises(HTTPException) as exc_info:
        async for packet in gen:
            emitted.append(packet)

    assert exc_info.value.status_code == 422
    assert emitted == [
        {
            "event": "choices_adjusted",
            "data": {"dropped_character_ids": ["char_not_in_room"]},
        }
    ]


def test_facade_reexport_parity() -> None:
    """Verify expected public and test-monkeypatchable symbols exist across facades."""
    clerk_expected = [
        "_arc_objective_content_tokens",
        "_is_character_objective_disrupted",
        "_resolve_character_agent_fn",
        "_resolve_routine_extractor_fn",
        "extract_party_routine_from_turn",
        "resolve_post_turn_arc_objective",
        "run_character_post_turn_agent",
        "run_phase5_post_turn_clerk",
        "should_fast_path_passive_bystander",
        "summarize_turn_chunk_structured",
    ]
    for sym in clerk_expected:
        assert hasattr(clerk_pipeline, sym), f"Missing {sym} on clerk.pipeline"

    for sym in (
        "resolve_post_turn_arc_objective",
        "run_character_post_turn_agent",
        "run_phase5_post_turn_clerk",
        "should_fast_path_passive_bystander",
        "summarize_turn_chunk_structured",
    ):
        assert getattr(phase5_clerk, sym) is getattr(clerk_pipeline, sym)

    turn_expected_on_both = [
        "_Phase4QueueItem",
        "_Phase5QueueItem",
        "_PhaseQueueItem",
        "_RELAY_ERROR_MESSAGES",
        "_StreamDoneSentinel",
        "_StreamErrorItem",
        "_StreamPacketItem",
        "_execute_turn_stream_events",
        "_execute_turn_stream_events_unlocked",
        "get_repo",
        "retry_turn_phase5",
        "run_phase1_pre_analysis",
        "run_phase3_multi_cognition",
        "run_phase5_post_turn_clerk",
        "stream_campaign_turn",
        "stream_phase4_prose",
        "submit_campaign_turn_sync",
    ]
    for sym in turn_expected_on_both:
        assert hasattr(turn_streaming, sym), f"Missing {sym} on turn_streaming"
        assert getattr(campaigns_facade, sym) is getattr(turn_streaming, sym)

    for sym in (
        "_assert_parent_turn_finalized",
        "_parse_search_slash_command",
        "assemble_four_zone_messages",
        "resolve_actor_context_ceiling",
        "resolve_effective_models",
        "resolve_rule_profiles",
    ):
        assert hasattr(turn_streaming, sym), f"Missing {sym} on turn_streaming"


def test_decomposed_helper_invariants(empty_repo: CantinaRepository) -> None:
    """Verify objective anti-churn, bystander fast-path, search slash parsing, and phase5 gate."""
    scenario = seed_minimal_scenario(empty_repo)
    bundle = empty_repo.get_campaign_state_bundle(
        scenario.campaign.id, owner_id=scenario.user.id
    )
    turn = bundle.active_branch_turns[-1]

    # 1. Objective anti-churn: cannot overwrite an existing objective via 'set' without disruption
    prev_obj = CharacterObjective(
        summary="Deliver encrypted ledger to Vesper dockmaster",
        deadline_cue="midnight",
        set_at_turn_depth=1,
    )
    set_delta = CharacterAgentDelta(
        mood_label="Focused",
        objective_action="set",
        objective_summary="Forget the ledger and gamble instead",
    )
    next_obj, transition, cleaned = resolve_post_turn_arc_objective(
        prev_obj,
        set_delta,
        turn_depth=2,
        disruption_triggered=False,
    )
    assert next_obj == prev_obj
    assert transition is None
    assert cleaned.objective_action == "keep"

    # Unrelated refine without disruption is also rejected
    refine_delta = CharacterAgentDelta(
        mood_label="Calm",
        objective_action="refine",
        objective_summary="Buy fresh noodles at market stall",
    )
    next_obj2, trans2, cleaned2 = resolve_post_turn_arc_objective(
        prev_obj,
        refine_delta,
        turn_depth=2,
        disruption_triggered=False,
    )
    assert next_obj2 == prev_obj
    assert trans2 is None
    assert cleaned2.objective_action == "keep"

    # Early abandon without failure/disruption (<3 turns old) is rejected
    abandon_delta = CharacterAgentDelta(mood_label="Bored", objective_action="abandon")
    next_obj3, trans3, cleaned3 = resolve_post_turn_arc_objective(
        prev_obj,
        abandon_delta,
        turn_depth=2,
        disruption_triggered=False,
    )
    assert next_obj3 == prev_obj
    assert trans3 is None
    assert cleaned3.objective_action == "keep"

    # 2. Bystander fast-path returns True for narrator turn and False if name mentioned
    narrator_turn = turn.model_copy(update={"actor_id": "__narrator__"})
    empty_decomposed = DecomposedUserMessage(
        raw_message="quiet rain outside",
        public_text="quiet rain outside",
    )
    assert should_fast_path_passive_bystander(
        scenario.character,
        completed_turn=narrator_turn,
        decomposed_message=empty_decomposed,
        has_mechanics_roll=False,
        player_moved_location=False,
    )
    actor_turn = turn.model_copy(update={"actor_id": "other_char_id", "raw_prose": "silence"})
    assert should_fast_path_passive_bystander(
        scenario.character,
        completed_turn=actor_turn,
        decomposed_message=empty_decomposed,
        has_mechanics_roll=False,
        player_moved_location=False,
    )

    # 3. Search slash command parsing & Phase 5 finality gate & sanitized SSE errors
    assert parse_search_slash_command("/search rusted locker") == (True, "rusted locker")
    assert parse_search_slash_command("/inspect\nmultiline") == (False, None)
    assert parse_search_slash_command("look around") == (False, None)

    pending_turn = SimpleNamespace(telemetry=SimpleNamespace(phase5_pending=True))
    with pytest.raises(HTTPException) as gate_exc:
        assert_parent_turn_finalized(pending_turn)
    assert gate_exc.value.status_code == 409

    err_frame = format_sse_error_event("camp_1", RuntimeError("secret_internal_trace"))
    assert err_frame is not None
    assert err_frame.startswith("event: error\n")
    payload = json.loads(err_frame.split("data: ", 1)[1].strip())
    assert payload == {"error": "An internal error occurred while streaming the turn."}
    assert "secret_internal_trace" not in err_frame
    assert format_sse_error_event("camp_1", GeneratorExit()) is None


async def test_stream_campaign_turn_closes_cleanly_on_generator_exit(
    empty_repo: CantinaRepository,
    monkeypatch,
) -> None:
    """Verify SSE generator exits cleanly on GeneratorExit without RuntimeError or error frames."""
    scenario = seed_minimal_scenario(empty_repo)
    monkeypatch.setattr(turn_streaming, "get_repo", lambda: empty_repo)

    async def _slow_stream(*_args, **_kwargs):
        yield {"event": "phase1_complete", "data": {"ok": True}}
        await asyncio.sleep(10)

    monkeypatch.setattr(turn_streaming, "_execute_turn_stream_events", _slow_stream)

    resp = await turn_streaming.stream_campaign_turn(
        scenario.campaign.id,
        TurnSubmitRequest(user_message="Hello"),
        current_user=scenario.user,
    )
    first_chunk = await resp.body_iterator.__anext__()
    assert "event: phase1_complete" in str(first_chunk)
    await resp.body_iterator.aclose()


async def test_submit_campaign_turn_sync_hides_raw_keyerror_detail(
    empty_repo: CantinaRepository,
    monkeypatch,
) -> None:
    """Verify sync POST /turns 404 hides raw KeyError details."""
    scenario = seed_minimal_scenario(empty_repo)
    monkeypatch.setattr(turn_streaming, "get_repo", lambda: empty_repo)

    async def _raise_key_error(*_args, **_kwargs):
        if False:
            yield {}
        raise KeyError("secret_internal_row_id_999")

    monkeypatch.setattr(turn_streaming, "_execute_turn_stream_events", _raise_key_error)

    with pytest.raises(HTTPException) as exc_info:
        await turn_streaming.submit_campaign_turn_sync(
            scenario.campaign.id,
            TurnSubmitRequest(user_message="Hello"),
            current_user=scenario.user,
        )
    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Campaign or required entity not found."
    assert "secret_internal_row_id_999" not in str(exc_info.value.detail)


async def test_clerk_stage0_sanitizes_agent_errors_and_resolves_llm_client(
    empty_repo: CantinaRepository,
    monkeypatch,
) -> None:
    """Verify resolve_clerk_llm_client honors facades and phase4_agent_error omits raw exceptions."""
    assert resolve_clerk_llm_client() is llm_client

    fake_p5_client = SimpleNamespace()
    monkeypatch.setattr(phase5_clerk, "llm_client", fake_p5_client)
    assert resolve_clerk_llm_client() is fake_p5_client

    class _FailingLLM:
        async def complete_structured(self, *_args, **_kwargs):
            raise RuntimeError("secret_world_clerk_sql_trace")

    failing_client = _FailingLLM()
    monkeypatch.setattr(clerk_pipeline, "llm_client", failing_client)
    assert resolve_clerk_llm_client() is failing_client

    scenario = seed_minimal_scenario(empty_repo)
    bundle = empty_repo.get_campaign_state_bundle(
        scenario.campaign.id, owner_id=scenario.user.id
    )
    turn = bundle.active_branch_turns[-1]
    events: list[Phase4ProgressEvent] = []

    async def _capture_progress(ev: Phase4ProgressEvent) -> None:
        events.append(ev)

    async def _failing_char_agent(**_kwargs):
        raise RuntimeError("secret_character_agent_trace")

    monkeypatch.setattr(settings, "allow_offline_fallback", False)
    monkeypatch.setattr(phase5_clerk, "run_character_post_turn_agent", _failing_char_agent)

    with pytest.raises(RuntimeError):
        await clerk_pipeline.run_phase5_post_turn_clerk(
            repo=empty_repo,
            campaign_id=scenario.campaign.id,
            world_id=scenario.world.id,
            character=scenario.character,
            completed_turn=turn,
            active_location=scenario.locations[0],
            neighbors=[],
            present_characters=[scenario.character],
            dispatch_mode="sequential",
            on_progress=_capture_progress,
        )

    assert any(
        e.event == "phase4_agent_error" and e.error == "World clerk update failed."
        for e in events
    )
    assert all("secret_" not in (e.error or "") for e in events if e.error)

    # Also verify character agent error sanitization when world clerk succeeds
    from app.schemas.turn import WorldPostTurnDelta

    class _OkWorldLLM:
        async def complete_structured(self, *_args, **_kwargs):
            return WorldPostTurnDelta(elapsed_minutes=1)

    events.clear()
    monkeypatch.setattr(clerk_pipeline, "llm_client", _OkWorldLLM())
    with pytest.raises(RuntimeError):
        await clerk_pipeline.run_phase5_post_turn_clerk(
            repo=empty_repo,
            campaign_id=scenario.campaign.id,
            world_id=scenario.world.id,
            character=scenario.character,
            completed_turn=turn,
            active_location=scenario.locations[0],
            neighbors=[],
            present_characters=[scenario.character],
            dispatch_mode="sequential",
            on_progress=_capture_progress,
        )

    assert any(
        e.event == "phase4_agent_error" and e.error == "Character state update failed."
        for e in events
    )
    assert all("secret_" not in (e.error or "") for e in events if e.error)


async def test_phase5_worker_remains_shielded_on_stream_close(
    empty_repo: CantinaRepository,
    monkeypatch,
) -> None:
    """Verify closing _execute_turn_stream_events mid-Phase-5 waits for the shielded worker."""
    scenario = seed_minimal_scenario(empty_repo)
    monkeypatch.setattr(turn_streaming, "get_repo", lambda: empty_repo)

    p5_started = asyncio.Event()
    p5_finished = asyncio.Event()
    p5_cancelled = False

    async def _fake_p1(**_kwargs):
        return PreTurnAnalysis(active_speaker_id=scenario.character.id)

    async def _fake_p3(**_kwargs):
        return {
            scenario.character.id: CognitionBlock(
                recall="",
                feeling="Alert",
                valence=0.0,
                arousal=0.2,
                want="Observe",
                plan="Watch",
            )
        }

    async def _fake_p4(**_kwargs):
        yield {"event": "prose_delta", "data": {"delta": "Quiet step."}}
        yield {
            "event": "actor_finished",
            "data": {
                "raw_prose": "Quiet step.",
                "cognition": CognitionBlock(
                    recall="",
                    feeling="Alert",
                    valence=0.0,
                    arousal=0.2,
                    want="Observe",
                    plan="Watch",
                ).model_dump(),
            },
        }

    async def _shielded_p5(**kwargs):
        nonlocal p5_cancelled
        on_progress = kwargs["on_progress"]
        await on_progress(
            Phase5ProgressEvent(
                event="phase5_start",
                turn_id=kwargs["completed_turn"].id,
                dispatch_mode="sequential",
                roster=[],
            )
        )
        p5_started.set()
        try:
            await asyncio.sleep(0.05)
            p5_finished.set()
            return kwargs["completed_turn"], []
        except asyncio.CancelledError:
            p5_cancelled = True
            raise

    monkeypatch.setattr(turn_streaming, "run_phase1_pre_analysis", _fake_p1)
    monkeypatch.setattr(turn_streaming, "run_phase3_multi_cognition", _fake_p3)
    monkeypatch.setattr(turn_streaming, "stream_phase4_prose", _fake_p4)
    monkeypatch.setattr(turn_streaming, "run_phase5_post_turn_clerk", _shielded_p5)

    gen = turn_streaming._execute_turn_stream_events(
        scenario.campaign.id,
        TurnSubmitRequest(user_message="Look around"),
        owner_id=scenario.user.id,
    )
    async for pkt in gen:
        if pkt["event"] == "phase5_start":
            break

    await asyncio.wait_for(p5_started.wait(), timeout=2.0)
    await gen.aclose()
    assert not p5_cancelled
    assert p5_finished.is_set()
