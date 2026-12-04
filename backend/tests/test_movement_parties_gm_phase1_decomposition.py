"""Facade parity, monkeypatch-seam, import-cycle, and smoke unit tests for Increment #6 packages."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from app.config import ModelProfile
from app.db.repository import CantinaRepository
from app.engine import gm_talk, gm_tools, movement, parties, phase1_pre
from app.schemas.character import CharacterRecord
from app.schemas.gm import (
    GmMovementPlanProposalDraft,
    GmMovementProposal,
)
from app.schemas.llm_tools import LlmToolCall, LlmToolCompletionResult
from app.schemas.party import (
    USER_PARTY_MEMBER_ID,
    MovementPlan,
    PartyRecord,
    RoutineEntry,
    SECRET_ROUTINE_LOCATION_SENTINEL,
)
from app.schemas.turn import (
    CharacterCheckSpec,
    MechanicsTrigger,
    PreTurnAnalysis,
)
from app.schemas.world import LocationEdge, LocationNode, LoreNode
from tests.factories import seed_character, seed_user


def _loc(lid: str, name: str | None = None, *, is_start: bool = False) -> LocationNode:
    return LocationNode(
        id=lid,
        world_id="w1",
        name=name or lid,
        summary="Room",
        description="A room.",
        is_starting_location=is_start,
    )


def _edge(eid: str, u: str, v: str, *, distance_meters: int = 700, is_secret: bool = False) -> LocationEdge:
    return LocationEdge(
        id=eid,
        world_id="w1",
        from_location_id=u,
        to_location_id=v,
        direction_label=f"to {v}",
        compass_direction="E",
        distance_meters=distance_meters,
        is_secret=is_secret,
    )


# ---------------------------------------------------------------------------
# 1. Facade Re-Export Parity
# ---------------------------------------------------------------------------


def test_movement_facade_exports() -> None:
    expected = (
        "MAX_TICK_STEPS",
        "MIN_EFFECTIVE_LEG_MINUTES",
        "RoutineCueState",
        "UPCOMING_ROUTINE_WINDOW_MINUTES",
        "advance_all_offscreen_movements",
        "advance_movement_plan",
        "advance_routine_movement_plan",
        "build_movement_plan",
        "compute_edge_routing_weight",
        "compute_leg_duration_minutes",
        "compute_non_secret_reachable_location_ids",
        "compute_shortest_path",
        "evaluate_routine_schedule_state",
        "execute_excused_departure_step",
        "format_recent_arrivals_cue",
        "get_in_transit_character_ids",
        "is_edge_traversable",
        "is_world_clock_parseable",
        "mask_movement_events_for_player",
        "mask_movement_plan_for_player",
        "parse_routine_world_timestamp",
        "reroute_movement_plan_after_relocation",
    )
    for name in expected:
        assert hasattr(movement, name), f"app.engine.movement missing export {name}"


def test_parties_facade_exports() -> None:
    expected = (
        "EXCUSED_DEPARTURE_MIN_LATE_MINUTES",
        "apply_party_disband",
        "apply_party_invite_acceptances",
        "apply_party_kick",
        "apply_party_leave",
        "build_party_invite_roll_directives",
        "create_npc_only_party",
        "default_party_name",
        "elect_party_leader",
        "find_member_party",
        "get_co_located_player_party_npcs",
        "get_npc_only_parties",
        "get_player_party",
        "is_party_slash_command",
        "is_unit_eligible_for_excused_departure",
        "parse_party_slash_command",
        "reconcile_parties_strict_colocation",
        "render_cognition_party_context",
        "render_zone4_party_and_movement_blocks",
        "resolve_character_location_override",
        "resolve_character_travel_intent_enum",
        "resolve_location_override_movement",
        "resolve_phase5_spatial_and_parties",
        "synthesize_party_action_message",
        "validate_party_action",
    )
    for name in expected:
        assert hasattr(parties, name), f"app.engine.parties missing export {name}"


def test_gm_talk_facade_exports() -> None:
    expected = (
        "GmPreparedContext",
        "ReasoningTagStreamFilter",
        "_BranchVisibility",
        "_collapse_inline",
        "_compute_branch_visibility",
        "_container_breadcrumb",
        "_estimate_tokens",
        "_format_character_detail",
        "_format_turn_prose_snippet",
        "_is_lore_visible",
        "_serialize_pinned_mention",
        "_visible_location_exits_for_gm",
        "apply_non_tool_mechanics_fallback",
        "build_gm_context_and_messages",
        "build_offline_gm_reply",
        "is_offline_fallback_enabled",
        "logger",
        "search_gm_mentions",
        "strip_reasoning_blocks",
    )
    for name in expected:
        assert hasattr(gm_talk, name), f"app.engine.gm_talk missing export {name}"


def test_gm_tools_facade_exports() -> None:
    expected = (
        "GM_MECHANICS_TOOL_DEFINITION",
        "GM_TOOLS_MECHANICS_ADDENDUM",
        "GM_TOOLS_SYSTEM_ADDENDUM",
        "GM_TOOL_DEFINITIONS",
        "LlmToolCall",
        "MAX_GM_PROPOSALS_PER_TURN",
        "MAX_GM_TOOL_CALLS_PER_TURN",
        "MAX_GM_TOOL_ROUNDS",
        "describe_gm_tool_status",
        "execute_gm_tool",
        "llm_client",
        "logger",
        "mask_gm_movement_proposals_for_player",
        "run_gm_tool_loop",
    )
    for name in expected:
        assert hasattr(gm_tools, name), f"app.engine.gm_tools missing export {name}"


def test_phase1_pre_facade_exports() -> None:
    expected = (
        "PHASE1_KNOWN_ENTITIES_LIMIT",
        "_build_heuristic_llm_output",
        "build_tier_directives",
        "classify_outcome_tier",
        "detect_persona_disclosures",
        "detect_persona_disclosures_token_matching",
        "heuristic_pre_turn_analysis",
        "llm_client",
        "random",
        "resolve_character_dice_checks",
        "resolve_dice_check",
        "run_phase1_pre_analysis",
        "select_prioritized_known_entities",
        "select_speaker_order",
    )
    for name in expected:
        assert hasattr(phase1_pre, name), f"app.engine.phase1_pre missing export {name}"


# ---------------------------------------------------------------------------
# 2. Monkeypatch Seams & Import-Cycle Safety
# ---------------------------------------------------------------------------


def test_phase1_random_randint_monkeypatch_drives_dice(
    monkeypatch: pytest.MonkeyPatch, empty_repo: CantinaRepository
) -> None:
    monkeypatch.setattr("app.engine.phase1_pre.random.randint", lambda _a, _b: 20)
    trig = MechanicsTrigger(
        requires_roll=True,
        action_description="Pick the lock",
        skill_or_approach="Infiltration",
        difficulty_class=15,
        relevant_modifier=1,
    )
    roll = phase1_pre.resolve_dice_check(trig, character_id="c1", character_name="Nyx")
    assert roll.d20_raw == 20
    assert roll.outcome_tier == "Critical Success"

    user = seed_user(empty_repo)
    char = seed_character(empty_repo, owner_id=user.id, name="Nyx", character_id="c1")
    spec = CharacterCheckSpec(
        character_id="c1",
        requires_roll=True,
        action_description="Pick the lock",
        skill_or_approach="Infiltration",
        difficulty_class=15,
        relevant_modifier=0,
    )
    rolls = phase1_pre.resolve_character_dice_checks(
        [char],
        character_checks=[spec],
        fallback_trigger=trig,
        user_message="unlock the hatch",
        dice_mode="auto",
    )
    assert rolls["c1"].d20_raw == 20
    assert rolls["c1"].outcome_tier == "Critical Success"


@pytest.mark.asyncio
async def test_gm_tools_dynamic_facade_caps_and_llm_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.engine.gm_tools.MAX_GM_PROPOSALS_PER_TURN", 1)

    dummy_vis = SimpleNamespace(unlock_lore=True, valid_turn_ids=set())
    dummy_bundle = SimpleNamespace(
        world_lore_nodes=[
            LoreNode(
                id="l1",
                world_id="w1",
                title="Existing",
                category="history",
                content="Old lore",
                entity_tags=["history"],
            )
        ],
        campaign=SimpleNamespace(id="c1", world_id="w1"),
    )
    existing_prop = GmMovementProposal(
        id="m1",
        status="pending",
        draft=GmMovementPlanProposalDraft(
            unit_kind="character",
            unit_id="c1",
            unit_name="Nyx",
            action="clear",
            mode="manual",
        ),
        created_at="2026-01-01T00:00:00Z",
    )
    out, _srcs, prop = await gm_tools.execute_gm_tool(
        SimpleNamespace(),  # type: ignore[arg-type]
        bundle=dummy_bundle,  # type: ignore[arg-type]
        vis=dummy_vis,  # type: ignore[arg-type]
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc1",
            name="propose_world_lore_entry",
            arguments={
                "category": "location",
                "title": "New Spot",
                "entity_tags": ["a", "b", "c"],
                "content": "Details",
            },
        ),
        emitted_proposals=[existing_prop],
    )
    assert prop is None
    assert out["status"] == "limit_reached"

    class _FakeLlm:
        def __init__(self) -> None:
            self.calls = 0

        async def complete_with_tools(self, *_args: Any, **_kwargs: Any) -> LlmToolCompletionResult:
            self.calls += 1
            return LlmToolCompletionResult(
                content="",
                tool_calls=[LlmToolCall(id="tc_rules", name="lookup_game_rules", arguments={"query": ""})],
            )

    fake_llm = _FakeLlm()
    monkeypatch.setattr("app.engine.gm_tools.MAX_GM_TOOL_ROUNDS", 1)
    monkeypatch.setattr("app.engine.gm_tools.llm_client", fake_llm)

    prep = gm_talk.GmPreparedContext(
        messages=[
            {"role": "system", "content": "SYS"},
            {"role": "user", "content": "Explain rules"},
        ],
        unlock_lore=False,
    )
    fake_bundle = SimpleNamespace(
        campaign=SimpleNamespace(id="camp1", world_id="w1", world_settings=SimpleNamespace(unlock_lore=False)),
        active_branch_turns=[],
        current_world_snapshot=SimpleNamespace(
            revealed_lore_ids=[],
            revealed_edge_ids=[],
            visited_location_ids=[],
            visited_container_ids=[],
        ),
        visible_edges=[],
        visible_locations=[_loc("loc_1", is_start=True)],
        active_location=_loc("loc_1", is_start=True),
        containers=[],
        world_lore_nodes=[],
    )
    fake_repo = SimpleNamespace(get_base_world_lore_ids=lambda _wid: set())

    events = []
    async for ev in gm_tools.run_gm_tool_loop(
        fake_repo,  # type: ignore[arg-type]
        bundle=fake_bundle,  # type: ignore[arg-type]
        prep=prep,
        gm_profile=ModelProfile(provider="local", model="test"),
    ):
        events.append(ev)

    assert fake_llm.calls == 1
    assert events[-1][0] == "fallback_stream"


@pytest.mark.asyncio
async def test_gm_tools_loop_execute_gm_tool_monkeypatch_seam(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _FakeLlm:
        async def complete_with_tools(self, *_args: Any, **_kwargs: Any) -> LlmToolCompletionResult:
            return LlmToolCompletionResult(
                content="",
                tool_calls=[LlmToolCall(id="tc_1", name="search_world_codex", arguments={"query": "x"})],
            )

    intercepted: list[str] = []

    async def _fake_exec(*_args: Any, call: LlmToolCall, **_kwargs: Any) -> tuple[dict[str, Any], list[Any], None]:
        intercepted.append(call.name)
        return {"intercepted": True}, [], None

    monkeypatch.setattr("app.engine.gm_tools.MAX_GM_TOOL_ROUNDS", 1)
    monkeypatch.setattr("app.engine.gm_tools.llm_client", _FakeLlm())
    monkeypatch.setattr("app.engine.gm_tools.execute_gm_tool", _fake_exec)

    prep = gm_talk.GmPreparedContext(
        messages=[{"role": "system", "content": "SYS"}, {"role": "user", "content": "Hi"}],
        unlock_lore=False,
    )
    fake_bundle = SimpleNamespace(
        campaign=SimpleNamespace(id="camp1", world_id="w1", world_settings=SimpleNamespace(unlock_lore=False)),
        active_branch_turns=[],
        current_world_snapshot=SimpleNamespace(
            revealed_lore_ids=[],
            revealed_edge_ids=[],
            visited_location_ids=[],
            visited_container_ids=[],
        ),
        visible_edges=[],
        visible_locations=[_loc("loc_1", is_start=True)],
        active_location=_loc("loc_1", is_start=True),
        containers=[],
        world_lore_nodes=[],
    )
    fake_repo = SimpleNamespace(get_base_world_lore_ids=lambda _wid: set())

    async for _ev in gm_tools.run_gm_tool_loop(
        fake_repo,  # type: ignore[arg-type]
        bundle=fake_bundle,  # type: ignore[arg-type]
        prep=prep,
        gm_profile=ModelProfile(provider="local", model="test"),
    ):
        pass

    assert intercepted == ["search_world_codex"]


def test_resolve_location_override_movement_empty_routine_clear_parity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_routine = MovementPlan.model_construct(
        mode="routine",
        status="paused_on_scene",
        routine_entries=[],
        target_location_ids=[],
        target_index=0,
        loop=False,
        dwell_minutes=0,
        unit_speed_modifier=1.0,
        known_secret_links=[],
        bypass_blocked_links=[],
        waypoints=["loc_old"],
        leg_elapsed_minutes=0.0,
        dwell_remaining_minutes=0.0,
        in_transit=False,
    )
    unrelated_manual = MovementPlan(
        mode="manual",
        status="paused_on_scene",
        target_location_ids=["loc_a"],
    )
    valid_routine = MovementPlan(
        mode="routine",
        status="paused_on_scene",
        routine_entries=[RoutineEntry(target_time="11:00", location_id="loc_new", label="Shift")],
    )
    npc_party = PartyRecord(
        id="p_npc",
        name="Guards",
        member_ids=["c1", "c2"],
        leader_id="c1",
        location_id="loc_old",
        movement_plan=valid_routine,
    )
    updated_plans: dict[str, MovementPlan | None] = {}
    orig_reroute = parties.overrides.reroute_movement_plan_after_relocation

    def _reroute_returning_none_for_valid(plan: MovementPlan | None, *args: Any, **kwargs: Any) -> MovementPlan | None:
        if plan is valid_routine:
            return None
        return orig_reroute(plan, *args, **kwargs)

    monkeypatch.setattr(
        "app.engine.parties.overrides.reroute_movement_plan_after_relocation",
        _reroute_returning_none_for_valid,
    )

    reconciled, _end_locs, _moving = parties.resolve_location_override_movement(
        prior_parties=[npc_party],
        old_loc_id="loc_old",
        target_loc_id="loc_new",
        all_char_locations={"c1": "loc_old", "c2": "loc_old", "c_solo": "loc_old", "c_keep": "loc_new"},
        move_mode="alone",
        edges=[_edge("e1", "loc_old", "loc_new")],
        valid_location_ids={"loc_old", "loc_new"},
        prior_char_movement_plans={
            "c_solo": empty_routine,
            "c_keep": unrelated_manual,
        },
        updated_char_plans_out=updated_plans,
        world_timestamp="2026-01-01 10:00",
    )
    assert reconciled[0].movement_plan is None
    assert "c_solo" in updated_plans and updated_plans["c_solo"] is None
    assert "c_keep" not in updated_plans


def test_choices_and_phase1_pre_import_cleanly_in_both_orders() -> None:
    backend_root = Path(__file__).resolve().parents[1]
    for stmt in (
        "import app.engine.choices, app.engine.phase1_pre",
        "import app.engine.phase1_pre, app.engine.choices",
    ):
        proc = subprocess.run(
            [sys.executable, "-c", stmt],
            cwd=backend_root,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"Fresh import failed ({stmt}): {proc.stderr}"


# ---------------------------------------------------------------------------
# 3. Pure Unit Smoke / Parity Checks Across All 5 Decomposed Packages
# ---------------------------------------------------------------------------


def test_movement_routing_routine_and_masking_smoke() -> None:
    edges = [_edge("e1", "a", "b", distance_meters=140), _edge("e2", "b", "c", distance_meters=140, is_secret=True)]
    path_res = movement.compute_shortest_path("a", "b", edges)
    assert path_res is not None and path_res[0] == ["a", "b"]

    plan = movement.build_movement_plan(
        current_location_id="a",
        edges=edges,
        mode="routine",
        routine_entries=[RoutineEntry(target_time="10:00", location_id="b", label="Shift")],
        world_timestamp="2026-01-01 09:45",
        valid_location_ids={"a", "b", "c"},
    )
    cue = movement.evaluate_routine_schedule_state(
        plan,
        current_location_id="a",
        world_timestamp="2026-01-01 10:15",
        edges=edges,
        valid_location_ids={"a", "b", "c"},
    )
    assert cue.cue_kind == "overdue"
    masked = movement.mask_movement_plan_for_player(
        plan,
        edges=edges,
        revealed_edge_ids=set(),
        non_secret_reachable_ids={"a"},
    )
    assert masked is not None
    assert masked.routine_entries[0].location_id == SECRET_ROUTINE_LOCATION_SENTINEL


def test_parties_commands_colocation_and_prompts_smoke(empty_repo: CantinaRepository) -> None:
    user = seed_user(empty_repo)
    c1: CharacterRecord = seed_character(empty_repo, owner_id=user.id, name="Nyx", character_id="c1")
    c2: CharacterRecord = seed_character(empty_repo, owner_id=user.id, name="Kade", character_id="c2")
    spec, err = parties.parse_party_slash_command(
        "/party invite @Nyx",
        all_characters=[c1, c2],
        present_character_ids={"c1", "c2"},
        active_parties=[],
    )
    assert err is None and spec is not None and spec.target_character_ids == ["c1"]

    reconciled = parties.reconcile_parties_strict_colocation(
        [
            PartyRecord(
                id="p1",
                name="Your Party",
                member_ids=[USER_PARTY_MEMBER_ID, "c1", "c2"],
                leader_id=USER_PARTY_MEMBER_ID,
                location_id="loc1",
            )
        ],
        {USER_PARTY_MEMBER_ID: "loc1", "c1": "loc1", "c2": "loc2"},
        name_map={"c1": "Nyx", "c2": "Kade"},
    )
    assert len(reconciled) == 1
    assert reconciled[0].member_ids == [USER_PARTY_MEMBER_ID, "c1"]

    cognition_ctx = parties.render_cognition_party_context(
        character_id="c1",
        character_name="Nyx",
        active_parties=reconciled,
        active_location_id="loc1",
        pre_turn=PreTurnAnalysis(),
        character_name_map={"c1": "Nyx"},
    )
    assert "traveling in Player's party" in cognition_ctx

    zone4_ctx = parties.render_zone4_party_and_movement_blocks(
        active_parties=reconciled,
        active_location_id="loc1",
        active_location_name="Cantina",
        present_characters=[c1],
        pre_turn=PreTurnAnalysis(),
    )
    assert "<active_parties>" in zone4_ctx


@pytest.mark.asyncio
async def test_gm_talk_gm_tools_and_phase1_smoke() -> None:
    assert gm_talk.strip_reasoning_blocks("<think>hidden</think>Visible < 5") == "Visible < 5"
    flt = gm_talk.ReasoningTagStreamFilter()
    out = flt.feed("<thought>secret") + flt.feed("</thought>Hello") + flt.flush()
    assert out == "Hello"

    assert gm_tools.describe_gm_tool_status("get_campaign_turns", {"start_turn": 2, "end_turn": 4}) == "Checking Turns 2–4…"
    dummy_vis = SimpleNamespace(unlock_lore=False, valid_turn_ids=set())
    dummy_bundle = SimpleNamespace(world_lore_nodes=[])
    rules_out, rules_sources, _ = await gm_tools.execute_gm_tool(
        SimpleNamespace(),  # type: ignore[arg-type]
        bundle=dummy_bundle,  # type: ignore[arg-type]
        vis=dummy_vis,  # type: ignore[arg-type]
        base_world_ids=set(),
        call=LlmToolCall(id="r1", name="lookup_game_rules", arguments={"query": "d20"}),
        emitted_proposals=[],
    )
    assert rules_out.get("articles") and any(s.kind == "mechanic" for s in rules_sources)
    prop = GmMovementProposal(
        id="mp1",
        status="pending",
        draft=GmMovementPlanProposalDraft(
            unit_kind="character",
            unit_id="c1",
            unit_name="Nyx",
            action="set",
            mode="manual",
            target_location_ids=["secret_room"],
            rationale="Secret route",
        ),
        created_at="2026-01-01T00:00:00Z",
    )
    masked = gm_tools.mask_gm_movement_proposals_for_player(
        [prop],
        unlock_lore=False,
        edges=[],
        revealed_edge_ids=set(),
        revealed_edge_pairs=set(),
        non_secret_reachable_ids={"public_room"},
    )
    assert masked[0].has_hidden_secret_stops is True
    assert masked[0].draft.target_location_ids == []

    assert phase1_pre.classify_outcome_tier(1, 30, 5) == "Critical Failure"
    assert phase1_pre.classify_outcome_tier(20, 1, 30) == "Critical Success"
    prioritized = phase1_pre.select_prioritized_known_entities(
        user_message="Inspect the reactor",
        active_scene_entities=["Bar", "Reactor"],
        world_pool_entities=["Reactor", "Market"],
    )
    assert prioritized[0] == "Reactor"
    out_llm = phase1_pre._build_heuristic_llm_output(
        "help me pick the lock",
        _loc("l1", "Lobby"),
        [],
        ["Lobby"],
    )
    assert out_llm.mechanics_check.requires_roll is True
