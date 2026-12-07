"""Unit and integration tests for deterministic /wait parsing, validation, and clock locking."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.db.repository import CantinaRepository
from app.engine import phase5_clerk
from app.engine.world_clock import (
    advance_world_timestamp,
    format_wait_duration_label,
    parse_wait_interval_minutes,
    resolve_target_timestamp_minutes,
)
from app.routers.campaign_routes import turn_streaming
from app.schemas.turn import TurnSubmitRequest, WorldPostTurnDelta
from app.schemas.world import LocationNodeDraft, WorldGlobalRules
from tests.factories import seed_minimal_scenario, seed_world

NOW = "2094-11-14 23:15"


def test_parse_wait_relative_compound_and_idiomatic_spans() -> None:
    assert parse_wait_interval_minutes("30m", NOW).minutes == 30
    assert parse_wait_interval_minutes("45 min", NOW).minutes == 45
    assert parse_wait_interval_minutes("1.5h", NOW).minutes == 90

    r_compound = parse_wait_interval_minutes("1h 30m", NOW)
    assert r_compound.kind == "relative"
    assert r_compound.minutes == 90
    assert r_compound.target_timestamp == "2094-11-15 00:45"

    assert parse_wait_interval_minutes("2h15m", NOW).minutes == 135
    assert parse_wait_interval_minutes("1d 4h", NOW).minutes == 1680
    assert parse_wait_interval_minutes("1w 2d 3h 15m", NOW).minutes == 10080 + 2880 + 180 + 15
    assert parse_wait_interval_minutes("wait for 1h and 30m", NOW).minutes == 90
    assert parse_wait_interval_minutes("for about three hours", NOW).minutes == 180
    assert parse_wait_interval_minutes("a couple of hours", NOW).minutes == 120
    assert parse_wait_interval_minutes("half an hour", NOW).minutes == 30
    assert parse_wait_interval_minutes("quarter hour", NOW).minutes == 15
    assert parse_wait_interval_minutes("two days", NOW).minutes == 2880


def test_parse_wait_absolute_targets() -> None:
    r_24 = parse_wait_interval_minutes("until 05:30", NOW)
    assert r_24.kind == "absolute"
    assert r_24.minutes == 375
    assert r_24.target_timestamp == "2094-11-15 05:30"

    r_12 = parse_wait_interval_minutes("wait until 5pm", "2094-11-14 10:00")
    assert r_12.minutes == 420
    assert r_12.target_timestamp == "2094-11-14 17:00"

    r_named = parse_wait_interval_minutes("until dawn", NOW)
    assert r_named.target_timestamp == "2094-11-15 06:00"
    assert r_named.minutes == 405

    r_tmrw = parse_wait_interval_minutes("tomorrow 08:00", "2094-11-14 07:00")
    assert r_tmrw.target_timestamp == "2094-11-15 08:00"
    assert r_tmrw.minutes == 1500

    r_tmrw_same = parse_wait_interval_minutes("tomorrow 14:00", "2094-11-14 14:00")
    assert r_tmrw_same.minutes == 1440
    assert r_tmrw_same.target_timestamp == "2094-11-15 14:00"

    r_full = parse_wait_interval_minutes("until 2094-11-16 09:00", NOW)
    assert r_full.target_timestamp == "2094-11-16 09:00"
    assert r_full.minutes == 2025


def test_parse_wait_fallback_for_narrative_and_vague_cues() -> None:
    for cue in (
        "",
        "wait",
        "a few moments",
        "a few minutes",
        "several hours",
        "until Yulia arrives",
        "2h or until someone knocks",
        "20m after the 5pm bell",
        "45 minutes elapse while waiting for the contact",
        "until the 6pm shift ends",
    ):
        res = parse_wait_interval_minutes(cue, NOW)
        assert res.kind == "fallback", f"Expected fallback for {cue!r}, got {res}"
        assert res.minutes is None


def test_parse_wait_invalid_bounds_and_zero_delta() -> None:
    assert parse_wait_interval_minutes("0m", NOW).kind == "invalid"
    assert parse_wait_interval_minutes("-5m", NOW).kind == "invalid"
    assert parse_wait_interval_minutes("0 hours", NOW).kind == "invalid"
    assert parse_wait_interval_minutes("31 days", NOW).kind == "invalid"
    assert parse_wait_interval_minutes("50000m", NOW).kind == "invalid"

    same_clock = parse_wait_interval_minutes("until 14:00", "2094-11-14 14:00")
    assert same_clock.kind == "invalid"
    assert "tomorrow" in (same_clock.error_message or "").lower()

    past_ts = resolve_target_timestamp_minutes("2094-11-14 20:00", NOW)
    assert past_ts.kind == "invalid"


def test_custom_calendar_suffix_folding_and_duration_formatting() -> None:
    assert advance_world_timestamp("Cycle 42", 30) == "Cycle 42 (+30m)"
    assert advance_world_timestamp("Cycle 42 (+30m)", 15) == "Cycle 42 (+45m)"
    assert advance_world_timestamp("Cycle 42", 0) == "Cycle 42"
    assert parse_wait_interval_minutes("until morning", "Cycle 42").kind == "fallback"
    assert parse_wait_interval_minutes("2h", "Cycle 42").minutes == 120

    assert format_wait_duration_label(5) == "5m"
    assert format_wait_duration_label(60) == "1h"
    assert format_wait_duration_label(90) == "1h 30m"
    assert format_wait_duration_label(1500) == "1d 1h"


async def test_live_clerk_elapsed_and_timestamp_are_overridden_by_locked_wait(
    empty_repo: CantinaRepository,
    monkeypatch,
) -> None:
    scenario = seed_minimal_scenario(empty_repo)
    camp_id = scenario.campaign.id

    seen_world_prompts: list[str] = []

    class _DriftingClerkLLM:
        async def complete_structured(self, *args, **kwargs):
            schema_cls = kwargs.get("schema_cls") or (args[1] if len(args) > 1 else None)
            if schema_cls is WorldPostTurnDelta:
                msgs = kwargs.get("messages") or (args[0] if args else [])
                seen_world_prompts.extend(
                    str(m.get("content", "")) if isinstance(m, dict) else str(m)
                    for m in msgs
                )
            return WorldPostTurnDelta(
                elapsed_minutes=999,
                new_world_timestamp="2094-11-20 00:00",
                scene_flags_updated=["Quiet Hum"],
            )

    monkeypatch.setattr(phase5_clerk, "llm_client", _DriftingClerkLLM())

    bundle = await turn_streaming.submit_campaign_turn_sync(
        camp_id,
        TurnSubmitRequest(
            user_message="",
            narrative_mode="advance",
            narrator_directive="1h 30m",
        ),
        current_user=scenario.user,
    )
    leaf = bundle.active_branch_turns[-1]
    assert leaf.pre_turn.locked_elapsed_minutes == 90
    assert leaf.world_snapshot.world_timestamp == "2094-11-15 00:45"
    assert leaf.world_snapshot.campaign_elapsed_minutes == 90
    assert "Quiet Hum" in leaf.world_snapshot.scene_flags
    assert leaf.user_message == "[Advance the story: wait for 1h 30m]"
    assert any(
        "Locked Elapsed Time (deterministic /wait): 90 minutes" in p
        for p in seen_world_prompts
    )


async def test_narrative_wait_falls_back_to_clerk_decision(
    empty_repo: CantinaRepository,
    monkeypatch,
) -> None:
    scenario = seed_minimal_scenario(empty_repo)

    class _EstimatingClerkLLM:
        async def complete_structured(self, *_args, **_kwargs):
            return WorldPostTurnDelta(elapsed_minutes=22)

    monkeypatch.setattr(phase5_clerk, "llm_client", _EstimatingClerkLLM())

    bundle = await turn_streaming.submit_campaign_turn_sync(
        scenario.campaign.id,
        TurnSubmitRequest(
            user_message="",
            narrative_mode="advance",
            narrator_directive="until Yulia arrives",
        ),
        current_user=scenario.user,
    )
    leaf = bundle.active_branch_turns[-1]
    assert leaf.pre_turn.locked_elapsed_minutes is None
    assert leaf.world_snapshot.campaign_elapsed_minutes == 22
    assert leaf.world_snapshot.world_timestamp == "2094-11-14 23:37"


async def test_phase4_receives_start_and_end_clock_and_retry_phase5_preserves_lock(
    empty_repo: CantinaRepository,
    monkeypatch,
) -> None:
    scenario = seed_minimal_scenario(empty_repo)
    captured_directives: list[str | None] = []
    orig_assemble = turn_streaming.assemble_four_zone_messages

    def _spy_assemble(**kwargs):
        captured_directives.append(kwargs.get("narrator_directive"))
        return orig_assemble(**kwargs)

    monkeypatch.setattr(turn_streaming, "assemble_four_zone_messages", _spy_assemble)

    bundle = await turn_streaming.submit_campaign_turn_sync(
        scenario.campaign.id,
        TurnSubmitRequest(
            user_message="",
            narrative_mode="advance",
            target_world_timestamp="2094-11-15 08:00",
        ),
        current_user=scenario.user,
    )
    assert captured_directives
    assert "2094-11-14 23:15 (Sunday, night)" in (captured_directives[0] or "")
    assert "2094-11-15 08:00 (Monday, morning)" in (captured_directives[0] or "")

    leaf = bundle.active_branch_turns[-1]
    assert leaf.pre_turn.locked_elapsed_minutes == 525
    assert leaf.user_message == "[Advance the story: wait until 08:00 (8h 45m)]"
    assert leaf.world_snapshot.world_timestamp == "2094-11-15 08:00"


async def test_phase5_retry_preserves_locked_wait_on_real_pending_failure(
    empty_repo: CantinaRepository,
    monkeypatch,
) -> None:
    from app.config import settings

    scenario = seed_minimal_scenario(empty_repo)
    bundle = empty_repo.get_campaign_state_bundle(
        scenario.campaign.id, owner_id=scenario.user.id
    )
    parent_id = bundle.active_branch_turns[-1].id

    class _FailingClerkLLM:
        async def complete_structured(self, *_args, **_kwargs):
            monkeypatch.setattr(settings, "allow_offline_fallback", False)
            raise RuntimeError("simulated clerk outage")

    monkeypatch.setattr(phase5_clerk, "llm_client", _FailingClerkLLM())

    req = TurnSubmitRequest(
        user_message="[Advance the story: wait until 08:00 (8h 45m)]",
        parent_turn_id=parent_id,
        narrative_mode="advance",
        target_world_timestamp="2094-11-15 08:00",
    )
    with pytest.raises(RuntimeError, match="simulated clerk outage"):
        await turn_streaming.submit_campaign_turn_sync(
            scenario.campaign.id, req, current_user=scenario.user
        )

    failed_bundle = empty_repo.get_campaign_state_bundle(
        scenario.campaign.id, owner_id=scenario.user.id
    )
    pending_leaf = failed_bundle.active_branch_turns[-1]
    assert pending_leaf.telemetry is not None
    assert pending_leaf.telemetry.phase5_pending is True
    assert pending_leaf.post_turn is None
    assert pending_leaf.pre_turn is not None
    assert pending_leaf.pre_turn.locked_elapsed_minutes == 525

    retry_world_calls = 0

    class _DriftingRetryClerkLLM:
        async def complete_structured(self, *args, **kwargs):
            nonlocal retry_world_calls
            schema_cls = kwargs.get("schema_cls") or (args[1] if len(args) > 1 else None)
            if schema_cls is WorldPostTurnDelta:
                retry_world_calls += 1
            return WorldPostTurnDelta(elapsed_minutes=5, new_world_timestamp="2094-11-15 00:00")

    monkeypatch.setattr(phase5_clerk, "llm_client", _DriftingRetryClerkLLM())
    retried_bundle = await turn_streaming.retry_turn_phase5(
        scenario.campaign.id,
        pending_leaf.id,
        current_user=scenario.user,
    )
    assert retry_world_calls == 1
    retried_leaf = retried_bundle.active_branch_turns[-1]
    assert retried_leaf.telemetry is not None
    assert retried_leaf.telemetry.phase5_pending is False
    assert retried_leaf.post_turn is not None
    assert retried_leaf.world_snapshot.world_timestamp == "2094-11-15 08:00"
    assert retried_leaf.world_snapshot.campaign_elapsed_minutes == 525


def test_parse_wait_interval_huge_number_does_not_overflow() -> None:
    res = parse_wait_interval_minutes("9" * 400 + "m", "2094-11-14 23:15")
    assert res is not None
    assert res.kind == "invalid"
    assert res.error_message is not None
    assert "30 days" in res.error_message


@pytest.mark.parametrize(
    ("setup_ts", "req_kwargs", "expected_fragment"),
    [
        (
            "2094-11-14 23:15",
            {
                "user_message": "I look around the room.",
                "narrative_mode": "standard",
                "target_world_timestamp": "2094-11-15 08:00",
            },
            "narrative_mode is 'advance'",
        ),
        (
            "2094-11-14 23:15",
            {
                "user_message": "[Advance the story: wait]",
                "narrative_mode": "advance",
                "duration_minutes": 30,
                "target_world_timestamp": "2094-11-15 08:00",
            },
            "Provide either",
        ),
        (
            "Cycle 42",
            {
                "user_message": "[Advance the story: wait]",
                "narrative_mode": "advance",
                "target_world_timestamp": "2094-11-15 08:00",
            },
            "YYYY-MM-DD HH:MM",
        ),
        (
            "2094-11-14 23:15",
            {
                "user_message": "[Advance the story: wait]",
                "narrative_mode": "advance",
                "target_world_timestamp": "2095-01-14 14:30",
            },
            "30 days",
        ),
    ],
)
async def test_target_world_timestamp_validation_errors(
    empty_repo: CantinaRepository,
    setup_ts: str,
    req_kwargs: dict,
    expected_fragment: str,
) -> None:
    from tests.factories import seed_character

    scenario = seed_minimal_scenario(empty_repo)
    camp_id = scenario.campaign.id
    if setup_ts != NOW:
        world = seed_world(
            empty_repo,
            owner_id=scenario.user.id,
            name="Clock Validation World",
            locations=[
                LocationNodeDraft(
                    key="hall",
                    name="Great Hall",
                    summary="Stone hall.",
                    description="Echoing hall.",
                    is_starting_location=True,
                    is_hub=True,
                )
            ],
            global_rules=WorldGlobalRules(
                genre="Sci-Fi",
                setting_overview="Clock test.",
                starting_timestamp=setup_ts,
            ),
        )
        char = seed_character(empty_repo, owner_id=scenario.user.id, world_id=world.id)
        camp = empty_repo.create_campaign(
            name="Validation Cal",
            world_id=world.id,
            character_id=char.id,
            owner_id=scenario.user.id,
        )
        camp_id = camp.id

    bundle = empty_repo.get_campaign_state_bundle(camp_id, owner_id=scenario.user.id)
    parent_id = bundle.active_branch_turns[-1].id

    req = TurnSubmitRequest(
        parent_turn_id=parent_id,
        **req_kwargs,
    )
    with pytest.raises(HTTPException) as exc_info:
        await turn_streaming.submit_campaign_turn_sync(
            camp_id, req, current_user=scenario.user
        )
    assert exc_info.value.status_code == 422
    assert expected_fragment in str(exc_info.value.detail)


def test_heuristic_world_post_turn_delta_honors_locked_elapsed_minutes() -> None:
    from app.engine.clerk.heuristics import heuristic_world_post_turn_delta
    from app.schemas.turn import PreTurnAnalysis
    from app.schemas.world import LocationNode

    loc = LocationNode(
        id="loc-1",
        name="Alley",
        summary="Narrow wet alley.",
        description="Wet concrete.",
    )
    pre_turn = PreTurnAnalysis(
        user_sentiment="objective",
        subtext_interpretation="Pass time",
        mentioned_entities=[],
        memory_search_queries=[],
        spatial_intent="stay",
        locked_elapsed_minutes=120,
    )
    delta = heuristic_world_post_turn_delta(
        user_message="[Advance the story: wait until later]",
        raw_prose="Two quiet hours drift by.",
        pre_turn=pre_turn,
        active_location=loc,
        neighbors=[],
        current_timestamp="2094-11-14 23:15",
    )
    assert delta.elapsed_minutes == 120
    assert delta.new_world_timestamp == "2094-11-15 01:15"


async def test_wait_validation_error_surfaces_in_sync_and_sse_endpoints(
    empty_repo: CantinaRepository,
) -> None:
    scenario = seed_minimal_scenario(empty_repo)

    with pytest.raises(HTTPException) as exc_info:
        await turn_streaming.submit_campaign_turn_sync(
            scenario.campaign.id,
            TurnSubmitRequest(
                user_message="",
                narrative_mode="advance",
                target_world_timestamp="2094-11-14 20:00",
            ),
            current_user=scenario.user,
        )
    assert exc_info.value.status_code == 422
    assert "later than the current world clock" in str(exc_info.value.detail)

    resp = await turn_streaming.stream_campaign_turn(
        scenario.campaign.id,
        TurnSubmitRequest(
            user_message="",
            narrative_mode="advance",
            narrator_directive="0m",
        ),
        current_user=scenario.user,
    )
    chunks = [chunk async for chunk in resp.body_iterator]
    joined = "".join(
        c.decode("utf-8") if isinstance(c, (bytes, bytearray)) else str(c) for c in chunks
    )
    assert "event: error" in joined
    assert "at least 1 minute" in joined
    # Ensure generic fallback didn't swallow the curated WaitValidationError message
    assert "Invalid turn or party command request" not in joined


async def test_custom_calendar_wait_locks_elapsed_without_stacking_suffix(
    empty_repo: CantinaRepository,
    monkeypatch,
) -> None:
    from tests.factories import seed_character

    scenario = seed_minimal_scenario(empty_repo)
    world = seed_world(
        empty_repo,
        owner_id=scenario.user.id,
        name="Custom Clock World",
        locations=[
            LocationNodeDraft(
                key="hall",
                name="Great Hall",
                summary="Stone hall.",
                description="Echoing hall.",
                is_starting_location=True,
                is_hub=True,
            )
        ],
        global_rules=WorldGlobalRules(
            genre="High Fantasy",
            setting_overview="An ancient realm.",
            starting_timestamp="Cycle 42",
        ),
    )
    char = seed_character(empty_repo, owner_id=scenario.user.id, world_id=world.id)
    camp = empty_repo.create_campaign(
        name="Custom Cal",
        world_id=world.id,
        character_id=char.id,
        owner_id=scenario.user.id,
    )

    class _NoTimestampClerkLLM:
        async def complete_structured(self, *_args, **_kwargs):
            return WorldPostTurnDelta(elapsed_minutes=3, new_world_timestamp=None)

    monkeypatch.setattr(phase5_clerk, "llm_client", _NoTimestampClerkLLM())

    b1 = await turn_streaming.submit_campaign_turn_sync(
        camp.id,
        TurnSubmitRequest(user_message="", narrative_mode="advance", narrator_directive="30m"),
        current_user=scenario.user,
    )
    assert b1.current_world_snapshot.campaign_elapsed_minutes == 30
    assert b1.current_world_snapshot.world_timestamp == "Cycle 42 (+30m)"

    b2 = await turn_streaming.submit_campaign_turn_sync(
        camp.id,
        TurnSubmitRequest(user_message="", narrative_mode="advance", narrator_directive="15m"),
        current_user=scenario.user,
    )
    assert b2.current_world_snapshot.campaign_elapsed_minutes == 45
    assert b2.current_world_snapshot.world_timestamp == "Cycle 42 (+45m)"
