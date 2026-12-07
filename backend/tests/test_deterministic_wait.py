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

    class _DriftingClerkLLM:
        async def complete_structured(self, *_args, **_kwargs):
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

    # Simulate Phase 5 retry with a drifting Clerk LLM: pre_turn.locked_elapsed_minutes must hold.
    class _DriftingRetryClerkLLM:
        async def complete_structured(self, *_args, **_kwargs):
            return WorldPostTurnDelta(elapsed_minutes=5)

    monkeypatch.setattr(phase5_clerk, "llm_client", _DriftingRetryClerkLLM())
    empty_repo.restore_turn_canonical_states(
        turn_id=leaf.id,
        character_states=[leaf.character_state],
    )
    retried_bundle = await turn_streaming.retry_turn_phase5(
        scenario.campaign.id,
        leaf.id,
        current_user=scenario.user,
    )
    retried_leaf = retried_bundle.active_branch_turns[-1]
    assert retried_leaf.world_snapshot.world_timestamp == "2094-11-15 08:00"
    assert retried_leaf.world_snapshot.campaign_elapsed_minutes == 525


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
