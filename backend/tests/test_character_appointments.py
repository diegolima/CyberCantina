"""Comprehensive test suite for Character & Party Appointments."""

from __future__ import annotations

from collections.abc import Callable
import time
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import ModelProfile, settings
from app.db.repository import CantinaRepository
from app.engine.appointment_extractor import (
    AppointmentExtractionOp,
    AppointmentExtractionResult,
    extract_and_apply_dialogue_appointments,
    should_run_appointment_extractor,
)
from app.engine.clerk.context import ClerkTurnContext
from app.engine.clerk.stage4_movement_gossip import advance_movements_routines_and_gossip
from app.engine.clerk.stage5_memories_events_indexing import (
    persist_and_index_turn_post_clerk,
)
from app.engine.gm_talk import _compute_branch_visibility
from app.engine.gm_tools import execute_gm_tool, mask_gm_movement_proposals_for_player
from app.engine.movement import (
    advance_all_offscreen_movements,
    advance_movement_plan,
    build_movement_plan,
    execute_excused_departure_step,
    has_spelled_clock_time,
    mask_movement_events_for_player,
    mask_movement_plan_for_player,
)
from app.engine.movement.appointments import (
    AppointmentUnitMeta,
    reconcile_held_plan_appointments,
)
from app.engine.parties import (
    is_unit_eligible_for_excused_departure,
    render_zone4_party_and_movement_blocks,
)
from app.schemas.character import (
    BaselinePsyche,
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
    MemoryShard,
)
from app.schemas.gm import GmMovementPlanProposalDraft, GmMovementProposal
from app.schemas.llm_tools import LlmToolCall
from app.schemas.party import (
    AppointmentEntry,
    MovementEvent,
    MovementPlan,
    PartyRecord,
    RouteStop,
    RoutineEntry,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    USER_PARTY_MEMBER_ID,
    _sort_and_validate_appointments,
    pause_plan_in_party,
)
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn import (
    PreTurnAnalysis,
    WorldPostTurnDelta,
    WorldStateSnapshot,
)
from app.schemas.world import (
    CANONICAL_WORLD_GLOBAL_RULE_KEYS,
    LocationEdge,
    LocationEdgeDraft,
    LocationNode,
    LocationNodeDraft,
    WorldGlobalRules,
)
from app.services.zcc.campaign_remap_core import _remap_movement_plan_dict
from app.services.zcc.campaign_remap_turns import _remap_gm_movement_proposals_json
from tests.factories import seed_character, seed_world


def _loc(lid: str, name: str | None = None, *, is_start: bool = False) -> LocationNode:
    return LocationNode(
        id=lid,
        world_id="w1",
        name=name or lid,
        summary="",
        description="",
        environmental_tags=[],
        is_starting_location=is_start,
        is_visited=True,
    )


def _edge(
    eid: str,
    src: str,
    dst: str,
    *,
    distance: float = 700.0,
    is_secret: bool = False,
    is_blocked: bool = False,
) -> LocationEdge:
    return LocationEdge(
        id=eid,
        world_id="w1",
        from_location_id=src,
        to_location_id=dst,
        direction_label="to",
        distance_meters=distance,
        is_secret=is_secret,
        is_blocked=is_blocked,
    )


def _snap(
    char_id: str,
    loc_id: str,
    plan: MovementPlan | None = None,
    *,
    turn_id: str = "t0",
) -> CharacterStateSnapshot:
    return CharacterStateSnapshot(
        character_id=char_id,
        turn_id=turn_id,
        current_location_id=loc_id,
        mood_label="calm",
        active_want="Wait",
        active_plan="Observe",
        movement_plan=plan,
    )


class _FakeLLM:
    def __init__(self, result: AppointmentExtractionResult | Exception) -> None:
        self._result = result
        self.calls = 0

    async def complete_structured(self, messages, schema_cls, *, profile=None, **kwargs):
        self.calls += 1
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


# ---------------------------------------------------------------------------
# 1. Schema Validation, Canonical Rules & Pause Preservation
# ---------------------------------------------------------------------------


def test_appointment_schema_validation_sorting_and_party_pause() -> None:
    assert "auto_extract_appointments" in CANONICAL_WORLD_GLOBAL_RULE_KEYS

    a2 = AppointmentEntry(
        id="appt_b",
        scheduled_arrival_at="2084-06-15T18:00",
        location_id="plaza",
        label="  Dinner  ",
        linger_minutes=90,
        grace_minutes=90,
    )
    a1 = AppointmentEntry(
        id="appt_a",
        scheduled_arrival_at="2084-06-15 11:30",
        location_id="cafe",
    )
    assert a2.scheduled_arrival_at == "2084-06-15 18:00"
    assert a2.label == "Dinner"
    assert a1.linger_minutes == 30
    assert a1.grace_minutes == 30

    sorted_entries = _sort_and_validate_appointments([a2, a1])
    assert [e.id for e in sorted_entries] == ["appt_a", "appt_b"]

    # Appointment-only plan is allowed with mode="routine"
    plan = MovementPlan(mode="routine", appointments=sorted_entries)
    assert plan.mode == "routine"
    assert len(plan.appointments) == 2

    # Duplicate timestamp rejected
    with pytest.raises(ValueError, match="Duplicate appointment"):
        _sort_and_validate_appointments(
            [a1, AppointmentEntry(id="appt_dup", scheduled_arrival_at="2084-06-15 11:30", location_id="plaza")]
        )

    # Duplicate ID rejected
    with pytest.raises(ValueError, match="Duplicate appointment id"):
        _sort_and_validate_appointments(
            [a1, AppointmentEntry(id="appt_a", scheduled_arrival_at="2084-06-15 12:30", location_id="plaza")]
        )

    # 24-entry cap
    many = [
        AppointmentEntry(
            id=f"appt_{i}",
            scheduled_arrival_at=f"2084-06-{(i // 2) + 1:02d} {10 + (i % 2) * 5:02d}:00",
            location_id="plaza",
        )
        for i in range(25)
    ]
    with pytest.raises(ValueError, match="24"):
        _sort_and_validate_appointments(many)

    # pause_plan_in_party preserves appointments & active_appointment_id
    active_plan = MovementPlan(
        mode="routine",
        appointments=[a1],
        active_appointment_id="appt_a",
        in_transit=True,
        waypoints=["hub", "cafe"],
    )
    paused = pause_plan_in_party(active_plan, "paused_in_player_party")
    assert paused is not None
    assert paused.status == "paused_in_player_party"
    assert paused.appointments == [a1]
    assert paused.active_appointment_id is None


# ---------------------------------------------------------------------------
# 2. Engine Precedence, Lookahead, Linger & Chronological Grace Expiry
# ---------------------------------------------------------------------------


def test_appointment_precedence_route_then_appointment_then_routine() -> None:
    locs = [_loc("hub", "Hub", is_start=True), _loc("plaza", "Plaza"), _loc("vault", "Vault"), _loc("other", "Lounge")]
    # 700m => 10 minutes walking per leg
    edges = [
        _edge("e1", "hub", "plaza", distance=700),
        _edge("e2", "plaza", "hub", distance=700),
        _edge("e3", "hub", "vault", distance=700),
        _edge("e4", "vault", "hub", distance=700),
    ]
    plan = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=0)],
        routine_entries=[RoutineEntry(target_time="14:00", location_id="hub", label="Shift")],
        appointments=[
            AppointmentEntry(
                id="appt_1",
                scheduled_arrival_at="2084-06-15 11:00",
                location_id="vault",
                linger_minutes=15,
                grace_minutes=15,
            )
        ],
        edges=edges,
        valid_location_ids={"hub", "plaza", "vault", "other"},
        player_location_id="other",
        world_timestamp="2084-06-15 10:40",
    )
    assert plan.mode == "manual"

    # Tick 1 (10:40 -> 10:50, 10m): finishes manual Route to Plaza AND hands over to Clock!
    _, next_plans, next_locs, evs = advance_all_offscreen_movements(
        parties=[],
        character_states={"c1": _snap("c1", "hub", plan)},
        character_names={"c1": "Mira"},
        edges=edges,
        locations=locs,
        start_player_location_id="other",
        new_player_location_id="other",
        elapsed_minutes=10,
        prev_world_timestamp="2084-06-15 10:40",
        new_world_timestamp="2084-06-15 10:50",
    )
    assert next_locs.get("c1") == "plaza"
    handed_plan = next_plans["c1"]
    assert handed_plan is not None
    assert handed_plan.mode == "routine"
    assert len(handed_plan.appointments) == 1

    # Tick 2 (10:50 -> 11:10, 20m): from Plaza -> Hub (10m) -> Vault (10m) = 20m, arrives at Vault by 11:10 (within grace 60m)
    _, next_plans2, next_locs2, _ = advance_all_offscreen_movements(
        parties=[],
        character_states={"c1": _snap("c1", "plaza", handed_plan)},
        character_names={"c1": "Mira"},
        edges=edges,
        locations=locs,
        start_player_location_id="other",
        new_player_location_id="other",
        elapsed_minutes=20,
        prev_world_timestamp="2084-06-15 10:50",
        new_world_timestamp="2084-06-15 11:10",
    )
    assert next_locs2.get("c1") == "vault"
    arrived_plan = next_plans2["c1"]
    assert arrived_plan is not None
    assert arrived_plan.appointments[0].arrived_at == "2084-06-15 11:10"

    # Tick 3 (11:10 -> 11:25, 15m): finishes 15m linger -> appointment removed & completed!
    _, next_plans3, _, evs3 = advance_all_offscreen_movements(
        parties=[],
        character_states={"c1": _snap("c1", "vault", arrived_plan)},
        character_names={"c1": "Mira"},
        edges=edges,
        locations=locs,
        start_player_location_id="other",
        new_player_location_id="other",
        elapsed_minutes=15,
        prev_world_timestamp="2084-06-15 11:10",
        new_world_timestamp="2084-06-15 11:25",
    )
    done_plan = next_plans3["c1"]
    assert done_plan is not None
    assert done_plan.appointments == []
    assert any(e.kind == "appointment_completed" and e.to_location_id == "vault" for e in evs3)


def test_routine_lookahead_conflict_suppression_with_unreachable_return() -> None:
    locs = [_loc("hub", "Hub", is_start=True), _loc("trap", "Trap Room"), _loc("plaza", "Plaza")]
    # One-way edge hub -> trap (cannot return from trap!) plus hub <-> plaza (10m)
    edges = [
        _edge("e_trap", "hub", "trap", distance=700),
        _edge("e_plaza", "hub", "plaza", distance=700),
        _edge("e_back", "plaza", "hub", distance=700),
    ]
    plan = build_movement_plan(
        mode="routine",
        current_location_id="hub",
        routine_entries=[
            RoutineEntry(target_time="09:00", location_id="trap", label="Risky Errand"),
        ],
        appointments=[
            AppointmentEntry(
                id="appt_plaza",
                scheduled_arrival_at="2084-06-15 10:00",
                location_id="plaza",
            )
        ],
        edges=edges,
        valid_location_ids={"hub", "trap", "plaza"},
        player_location_id="plaza",
        world_timestamp="2084-06-15 08:40",
    )
    # 08:40 -> 09:00: because 'trap' cannot reach 'plaza' cleanly after 09:00, the 09:00 routine is suppressed!
    _, plans1, locs1, _ = advance_all_offscreen_movements(
        parties=[],
        character_states={"c1": _snap("c1", "hub", plan)},
        character_names={"c1": "Mira"},
        edges=edges,
        locations=locs,
        start_player_location_id="plaza",
        new_player_location_id="plaza",
        elapsed_minutes=20,
        prev_world_timestamp="2084-06-15 08:40",
        new_world_timestamp="2084-06-15 09:00",
    )
    assert locs1.get("c1", "hub") == "hub"
    assert plans1["c1"] is not None
    assert plans1["c1"].in_transit is False


def test_appointment_grace_expiry_sleep_rollback_and_held_states() -> None:
    locs = [_loc("hub", "Hub", is_start=True), _loc("far", "Far Wing"), _loc("alley", "Alley")]
    # Long 120-min edge (8400m) + blocked 10-min alley
    edges = [
        _edge("e_far", "hub", "far", distance=8400),
        _edge("e_far_b", "far", "hub", distance=8400),
        _edge("e_alley", "hub", "alley", distance=700, is_blocked=True),
    ]

    # Case A: Multi-hour jump while overdue mid-transit keeps baseline Routine intact & expires missed appointment
    plan_a = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="18:00", location_id="hub", label="Home")],
        appointments=[
            AppointmentEntry(
                id="appt_mid",
                scheduled_arrival_at="2084-06-15 10:00",
                location_id="far",
                grace_minutes=30,
            )
        ],
        active_appointment_id="appt_mid",
        in_transit=True,
        waypoints=["hub", "far"],
        leg_elapsed_minutes=15.0,
        status="moving",
    )
    _, plans_a, _, evs_a = advance_all_offscreen_movements(
        parties=[],
        character_states={"c_a": _snap("c_a", "hub", plan_a)},
        character_names={"c_a": "Rook"},
        edges=edges,
        locations=locs,
        start_player_location_id="alley",
        new_player_location_id="alley",
        elapsed_minutes=120,
        prev_world_timestamp="2084-06-15 09:30",
        new_world_timestamp="2084-06-15 11:30",
    )
    assert plans_a["c_a"] is not None
    assert plans_a["c_a"].appointments == []
    assert plans_a["c_a"].in_transit is False
    assert any(e.kind == "appointment_missed" for e in evs_a)

    # Case B: Unreachable blocked destination expires after grace_minutes passes (sole appointment -> plan clears to None)
    # While adjacent single-hop locked door (hub -> alley) waits at threshold until linger_minutes (11:00)
    plan_b = MovementPlan(
        mode="routine",
        appointments=[
            AppointmentEntry(
                id="appt_blk",
                scheduled_arrival_at="2084-06-15 10:00",
                location_id="alley",
                grace_minutes=20,
            )
        ],
    )
    _, plans_b_wait, _, evs_b_wait = advance_all_offscreen_movements(
        parties=[],
        character_states={"c_b": _snap("c_b", "hub", plan_b)},
        character_names={"c_b": "Rook"},
        edges=edges,
        locations=locs,
        start_player_location_id="far",
        new_player_location_id="far",
        elapsed_minutes=45,
        prev_world_timestamp="2084-06-15 09:45",
        new_world_timestamp="2084-06-15 10:30",
    )
    assert plans_b_wait["c_b"] is not None
    assert plans_b_wait["c_b"].status == "waiting_at_threshold"
    assert plans_b_wait["c_b"].blocked_target_location_id == "alley"
    _, plans_b, _, evs_b = advance_all_offscreen_movements(
        parties=[],
        character_states={"c_b": _snap("c_b", "hub", plans_b_wait["c_b"])},
        character_names={"c_b": "Rook"},
        edges=edges,
        locations=locs,
        start_player_location_id="far",
        new_player_location_id="far",
        elapsed_minutes=35,
        prev_world_timestamp="2084-06-15 10:30",
        new_world_timestamp="2084-06-15 11:05",
    )
    assert plans_b["c_b"] is None
    assert any(e.kind == "appointment_missed" for e in evs_b)

    # Case C: On-scene hold & paused_in_player_party reconciliation past grace
    plan_c = MovementPlan(
        mode="routine",
        status="paused_in_player_party",
        appointments=[
            AppointmentEntry(
                id="appt_party",
                scheduled_arrival_at="2084-06-15 10:00",
                location_id="far",
                grace_minutes=30,
            )
        ],
    )
    party_player = PartyRecord(
        id="party_player",
        name="Player Crew",
        member_ids=[USER_PARTY_MEMBER_ID, "c_c"],
        leader_id=USER_PARTY_MEMBER_ID,
        location_id="hub",
    )
    _, plans_c, _, evs_c = advance_all_offscreen_movements(
        parties=[party_player],
        character_states={"c_c": _snap("c_c", "hub", plan_c)},
        character_names={"c_c": "Vex"},
        edges=edges,
        locations=locs,
        start_player_location_id="hub",
        new_player_location_id="hub",
        elapsed_minutes=40,
        prev_world_timestamp="2084-06-15 10:00",
        new_world_timestamp="2084-06-15 10:40",
    )
    assert plans_c["c_c"] is None
    assert any(e.kind == "appointment_missed" and e.character_id == "c_c" for e in evs_c)


def test_appointment_zero_linger_missing_location_excused_and_shorter_grace() -> None:
    locs = [_loc("hub", "Hub", is_start=True), _loc("plaza", "Plaza"), _loc("far", "Far")]
    edges = [
        _edge("e1", "hub", "plaza", distance=700),
        _edge("e2", "plaza", "hub", distance=700),
        _edge("e3", "hub", "far", distance=1400),
        _edge("e4", "far", "hub", distance=1400),
    ]

    # 1. Exact arrival at scheduled_arrival_at with minimum linger (15m) completes after 15m!
    plan_min_linger = MovementPlan(
        mode="routine",
        appointments=[
            AppointmentEntry(
                id="appt_0",
                scheduled_arrival_at="2084-06-15 10:10",
                location_id="plaza",
                linger_minutes=15,
            )
        ],
    )
    _, plans_z, locs_z, evs_z = advance_all_offscreen_movements(
        parties=[],
        character_states={"c1": _snap("c1", "hub", plan_min_linger)},
        character_names={"c1": "Mira"},
        edges=edges,
        locations=locs,
        start_player_location_id="far",
        new_player_location_id="far",
        elapsed_minutes=25,
        prev_world_timestamp="2084-06-15 10:00",
        new_world_timestamp="2084-06-15 10:25",
    )
    assert locs_z.get("c1") == "plaza"
    assert plans_z["c1"] is None
    assert any(e.kind == "appointment_completed" and e.to_location_id == "plaza" for e in evs_z)

    # 2. Deleted destination expires with appointment_missed
    plan_del = MovementPlan(
        mode="routine",
        appointments=[
            AppointmentEntry(
                id="appt_del",
                scheduled_arrival_at="2084-06-15 12:00",
                location_id="deleted_room",
            )
        ],
    )
    _, plans_d, _, evs_d = advance_all_offscreen_movements(
        parties=[],
        character_states={"c2": _snap("c2", "hub", plan_del)},
        character_names={"c2": "Rook"},
        edges=edges,
        locations=locs,
        start_player_location_id="far",
        new_player_location_id="far",
        elapsed_minutes=10,
        prev_world_timestamp="2084-06-15 10:00",
        new_world_timestamp="2084-06-15 10:10",
    )
    assert plans_d["c2"] is None
    assert any(e.kind == "appointment_missed" for e in evs_d)

    # 3. Shorter-grace second appointment expires in reconcile_held_plan_appointments even while first lingers
    held_plan = MovementPlan(
        mode="routine",
        status="paused_in_player_party",
        appointments=[
            AppointmentEntry(
                id="appt_first",
                scheduled_arrival_at="2084-06-15 10:00",
                location_id="plaza",
                grace_minutes=180,
                linger_minutes=120,
                arrived_at="2084-06-15 10:00",
            ),
            AppointmentEntry(
                id="appt_short",
                scheduled_arrival_at="2084-06-15 10:30",
                location_id="far",
                grace_minutes=15,
            ),
        ],
    )
    rec_plan, rec_evs = reconcile_held_plan_appointments(
        held_plan,
        current_location_id="plaza",
        world_timestamp="2084-06-15 11:00",
        meta=AppointmentUnitMeta("solo", "c_p", "Vex", None, "c_p"),
        location_names={"hub": "Hub", "plaza": "Plaza", "far": "Far"},
        valid_location_ids={"hub", "plaza", "far"},
    )
    assert rec_plan is not None
    assert [a.id for a in rec_plan.appointments] == ["appt_first"]
    assert any(e.kind == "appointment_missed" for e in rec_evs)

    # 4. Player-party companion brought to appointment location records arrived_at & completes after linger!
    comp_plan = MovementPlan(
        mode="routine",
        status="paused_in_player_party",
        appointments=[
            AppointmentEntry(
                id="appt_comp",
                scheduled_arrival_at="2084-06-15 10:00",
                location_id="plaza",
                linger_minutes=30,
                grace_minutes=20,
            )
        ],
    )
    player_party = PartyRecord(
        id="p_user",
        name="Crew",
        member_ids=[USER_PARTY_MEMBER_ID, "c_comp"],
        leader_id=USER_PARTY_MEMBER_ID,
        location_id="hub",
    )
    _, comp_arrived, _, comp_evs1 = advance_all_offscreen_movements(
        parties=[player_party],
        character_states={"c_comp": _snap("c_comp", "hub", comp_plan)},
        character_names={"c_comp": "Vex"},
        edges=edges,
        locations=locs,
        start_player_location_id="hub",
        new_player_location_id="plaza",
        elapsed_minutes=10,
        prev_world_timestamp="2084-06-15 10:10",
        new_world_timestamp="2084-06-15 10:20",
    )
    assert comp_arrived["c_comp"] is not None
    assert comp_arrived["c_comp"].appointments[0].arrived_at == "2084-06-15 10:20"
    assert not any(e.kind == "appointment_missed" for e in comp_evs1)
    _, comp_done, _, comp_evs2 = advance_all_offscreen_movements(
        parties=[player_party],
        character_states={"c_comp": _snap("c_comp", "plaza", comp_arrived["c_comp"])},
        character_names={"c_comp": "Vex"},
        edges=edges,
        locations=locs,
        start_player_location_id="plaza",
        new_player_location_id="plaza",
        elapsed_minutes=20,
        prev_world_timestamp="2084-06-15 10:20",
        new_world_timestamp="2084-06-15 10:40",
    )
    assert comp_done["c_comp"] is None
    assert any(e.kind == "appointment_completed" and e.character_id == "c_comp" for e in comp_evs2)

    # 5. Appointment-only execute_excused_departure_step moves unit off-scene
    exc_plan = MovementPlan(
        mode="routine",
        appointments=[
            AppointmentEntry(
                id="appt_exc",
                scheduled_arrival_at="2084-06-15 10:00",
                location_id="plaza",
                grace_minutes=60,
            )
        ],
    )
    step_loc, step_plan, step_evs = execute_excused_departure_step(
        unit_kind="solo",
        unit_id="c_exc",
        unit_name="Mira",
        party_id=None,
        character_id="c_exc",
        current_location_id="hub",
        plan=exc_plan,
        edges=edges,
        valid_location_ids={"hub", "plaza", "far"},
        location_names={"hub": "Hub", "plaza": "Plaza", "far": "Far"},
        player_location_id="hub",
        prev_world_timestamp="2084-06-15 10:10",
        new_world_timestamp="2084-06-15 10:20",
        turn_elapsed_minutes=10.0,
    )
    assert step_loc == "plaza" or (step_plan is not None and step_plan.in_transit)
    assert any(e.kind == "excused_departure" for e in step_evs)


# ---------------------------------------------------------------------------
# 3. Phase 3/Zone 4 Prompts, Excused Departures & Player-Party Reminders
# ---------------------------------------------------------------------------


def test_excused_departure_and_zone4_appointment_cues() -> None:
    locs = [_loc("hub", "Hub", is_start=True), _loc("plaza", "Plaza")]
    edges = [_edge("e1", "hub", "plaza", distance=700), _edge("e2", "plaza", "hub", distance=700)]

    solo_plan = MovementPlan(
        mode="routine",
        appointments=[
            AppointmentEntry(
                id="appt_due",
                scheduled_arrival_at="2084-06-15 10:00",
                location_id="plaza",
                label="Bribe Broker",
                grace_minutes=60,
            )
        ],
    )
    eligible, cue = is_unit_eligible_for_excused_departure(
        solo_plan,
        current_location_id="hub",
        world_timestamp="2084-06-15 10:20",
        world_edges=edges,
        valid_location_ids={"hub", "plaza"},
    )
    assert eligible is True
    assert cue is not None and cue.is_appointment is True and cue.appointment_id == "appt_due"

    # Companion in player party receives reminder without excuse_self eligibility
    companion_plan = pause_plan_in_party(solo_plan, "paused_in_player_party")
    assert companion_plan is not None
    vex_char = CharacterRecord(
        id="c_comp",
        owner_id="u1",
        world_id="w1",
        name="Vex",
        tagline="Scout",
        core_persona="Scout",
        core_drive="Explore",
        core_fear="Traps",
        baseline_psyche=BaselinePsyche(
            core_drive="Explore",
            core_fear="Traps",
            default_want="Scout",
            default_plan="Move",
        ),
        voice_lines=["Eyes open."],
        created_at="2026-01-01T00:00:00Z",
    )
    block_text = render_zone4_party_and_movement_blocks(
        active_parties=[
            PartyRecord(
                id="p_player",
                name="Group",
                member_ids=[USER_PARTY_MEMBER_ID, "c_comp"],
                leader_id=USER_PARTY_MEMBER_ID,
                location_id="hub",
            )
        ],
        active_location_id="hub",
        active_location_name="Hub",
        present_characters=[vex_char],
        pre_turn=PreTurnAnalysis(spatial_intent="stay"),
        character_name_map={"c_comp": "Vex"},
        character_states={"c_comp": _snap("c_comp", "hub", companion_plan)},
        world_timestamp="2084-06-15 10:20",
        world_edges=edges,
        location_names={"hub": "Hub", "plaza": "Plaza"},
    )
    assert "Vex" in block_text
    assert "personal appointment" in block_text.lower() or "Bribe Broker" in block_text
    assert "excuse_self" not in block_text.lower()


# ---------------------------------------------------------------------------
# 4. Branch-Safe Missed-Appointment Memories & Off-Screen Hydration
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_missed_appointment_records_branch_safe_memory_preserving_offscreen_shards(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    _client, repo, _ = api_env
    _, user_id, _ = api_user_factory("memuser")
    persona = repo.create_persona(PersonaCreatePayload(name="Runner"), user_id)
    w = seed_world(
        repo,
        owner_id=user_id,
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Hub",
                summary="Main hub",
                description="Hub.",
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="plaza",
                name="Plaza",
                summary="Market",
                description="Plaza.",
                is_character_starting_location=True,
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hub",
                to_key="plaza",
                direction_label="E",
                distance_meters=700,
                is_blocked=True,
            ),
            LocationEdgeDraft(
                from_key="plaza",
                to_key="hub",
                direction_label="W",
                distance_meters=700,
                is_blocked=True,
            ),
        ],
        global_rules=WorldGlobalRules(
            genre="Cyberpunk",
            tone="Noir",
            setting_overview="Rain",
            tech_or_magic_rules="Tech",
            starting_timestamp="2084-06-15 09:30",
        ),
    )
    hub_id, plaza_id = w.locations[0].id, w.locations[1].id
    c_off = seed_character(repo, owner_id=user_id, world_id=w.id, name="Offscreen Mira")
    camp = repo.create_campaign(
        name="Memory Miss Campaign",
        world_id=w.id,
        character_id=c_off.id,
        persona_id=persona.id,
        owner_id=user_id,
    )
    root_turn = repo.get_turn_node(camp.active_leaf_turn_id)  # type: ignore[arg-type]
    # Give Offscreen Mira a pre-existing MemoryShard AND an overdue blocked appointment!
    prior_shard = MemoryShard(
        id="mem_existing_mira",
        title="Owed a favor",
        content="Rook still owes Mira fifty credits.",
        origin="backstory",
        anchor_turn_id=root_turn.id,
        created_at_depth=0,
    )
    repo.update_campaign_character_memories(camp.id, c_off.id, [prior_shard])

    next_turn = repo.save_turn_node(
        turn_id="turn_miss_1",
        campaign_id=camp.id,
        parent_turn_id=root_turn.id,
        depth_index=1,
        actor_id="__narrator__",
        user_message="Wait around.",
        cognition=root_turn.cognition,
        raw_prose="The rain keeps falling at the Hub.",
        pre_turn=PreTurnAnalysis(time_elapsed_minutes=90),
        world_snapshot=WorldStateSnapshot(
            turn_id="turn_miss_1",
            active_location_id=hub_id,
            world_timestamp="2084-06-15 11:00",
            visited_location_ids=[hub_id],
            parties=[],
        ),
        character_state=_snap(
            c_off.id,
            hub_id,
            MovementPlan(
                mode="routine",
                appointments=[
                    AppointmentEntry(
                        id="appt_miss",
                        scheduled_arrival_at="2084-06-15 10:00",
                        location_id=plaza_id,
                        label="Dock Meet",
                        grace_minutes=30,
                    )
                ],
            ),
            turn_id="turn_miss_1",
        ),
        recalled_items=[],
    )

    loc_hub = w.locations[0]
    ctx = ClerkTurnContext(
        repo=repo,
        campaign_id=camp.id,
        world_id=w.id,
        character=c_off,
        completed_turn=next_turn,
        active_location=loc_hub,
        neighbors=[],
        present_characters=[],
        all_participants=[c_off],
    )
    ctx.world_rec = w
    ctx.updated_world_snapshot = next_turn.world_snapshot.model_copy(deep=True)
    ctx.new_location_id = hub_id
    ctx.turn_elapsed = 90
    ctx.current_timestamp = "2084-06-15 09:30"
    ctx.new_timestamp = "2084-06-15 11:00"
    ctx.char_name_map = {c_off.id: c_off.name}
    ctx.pre_on_scene_char_ids = set()  # offscreen miss allowed!
    ctx.world_delta = WorldPostTurnDelta(
        elapsed_minutes=90,
        new_world_timestamp="2084-06-15 11:00",
    )

    await advance_movements_routines_and_gossip(ctx)
    assert c_off.id in ctx.appointment_miss_memory_char_ids

    await persist_and_index_turn_post_clerk(ctx)

    all_shards = repo.get_raw_campaign_character_memories(camp.id, c_off.id)
    ids = {s.id for s in all_shards}
    # Both pre-existing shard AND branch-scoped missed-appointment shard exist!
    assert "mem_existing_mira" in ids
    miss_shards = [s for s in all_shards if s.id.startswith("mem_appt_miss_")]
    assert len(miss_shards) == 1
    assert miss_shards[0].anchor_turn_id == "turn_miss_1"
    assert miss_shards[0].origin == "clerk_ephemeral"

    # Rewind/branch check: filtering by root branch [root_turn.id] hides the missed shard
    root_only = [s for s in all_shards if s.anchor_turn_id in {root_turn.id}]
    assert [s.id for s in root_only] == ["mem_existing_mira"]


# ---------------------------------------------------------------------------
# 5. Opt-In Dialogue Appointment Extractor
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_dialogue_appointment_extractor_prefilter_ops_and_offline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert should_run_appointment_extractor("I check my datapad.", "You inspect the screen.", False) is False
    assert should_run_appointment_extractor("I look around the tavern and order a drink.", "", False) is False
    assert should_run_appointment_extractor("Let's meet tomorrow at noon by the plaza.", "Mira nods.", False) is True
    assert should_run_appointment_extractor("Let's hit the Docks tomorrow at 20:00", "Mira agrees.", False) is True
    assert should_run_appointment_extractor("I'll drop by in 2 hours.", "", False) is True
    assert should_run_appointment_extractor("See you at 8pm", "", False) is True
    assert should_run_appointment_extractor("We have to cancel our plan.", "She sighs.", True) is True
    assert should_run_appointment_extractor("Let's take a rain check.", "", True) is True

    locs = [_loc("hub", "Hub", is_start=True), _loc("plaza", "Plaza")]
    edges = [_edge("e1", "hub", "plaza", distance=700), _edge("e2", "plaza", "hub", distance=700)]
    mira = CharacterRecord(
        id="c_mira",
        owner_id="u1",
        world_id="w1",
        name="Mira",
        tagline="Streetwise broker",
        core_persona="Broker",
        core_drive="Trade",
        core_fear="Loss",
        baseline_psyche=BaselinePsyche(
            core_drive="Trade",
            core_fear="Loss",
            default_want="Make a deal",
            default_plan="Meet clients",
        ),
        voice_lines=["Watch the clock."],
        created_at="2026-01-01T00:00:00Z",
    )

    # Skips LLM when pre-filter doesn't match
    fake_skip = _FakeLLM(AppointmentExtractionResult(operations=[]))
    res_skip = await extract_and_apply_dialogue_appointments(
        world_timestamp="2084-06-15 10:00",
        user_message="How is business?",
        turn_prose="Mira cleans a glass.",
        edges=edges,
        allowed_locations=locs,
        co_present_characters=[mira],
        character_states={"c_mira": _snap("c_mira", "hub")},
        co_present_npc_parties=[],
        player_location_id="hub",
        llm_client_override=fake_skip,
    )
    assert res_skip.source == "skipped_prefilter"
    assert fake_skip.calls == 0

    # Add -> Reschedule -> Cancel validation
    fake_add = _FakeLLM(
        AppointmentExtractionResult(
            operations=[
                # Rejected because explicitly_agreed=False
                AppointmentExtractionOp(
                    op="add",
                    explicitly_agreed=False,
                    unit_kind="character",
                    unit_id="c_mira",
                    scheduled_arrival_at="2084-06-15 18:00",
                    location_id="plaza",
                    label="Ignored",
                ),
                # Rejected because timestamp in the past
                AppointmentExtractionOp(
                    op="add",
                    explicitly_agreed=True,
                    unit_kind="character",
                    unit_id="c_mira",
                    scheduled_arrival_at="2084-06-15 09:00",
                    location_id="plaza",
                    label="Past",
                ),
                # Accepted
                AppointmentExtractionOp(
                    op="add",
                    explicitly_agreed=True,
                    unit_kind="character",
                    unit_id="c_mira",
                    scheduled_arrival_at="2084-06-15 16:00",
                    location_id="plaza",
                    label="Exchange Data",
                ),
            ]
        )
    )
    res_add = await extract_and_apply_dialogue_appointments(
        world_timestamp="2084-06-15 10:00",
        user_message="Meet me at Plaza at 16:00?",
        turn_prose="Mira agrees, 'See you at 16:00 at the Plaza.'",
        edges=edges,
        allowed_locations=locs,
        co_present_characters=[mira],
        character_states={"c_mira": _snap("c_mira", "hub")},
        co_present_npc_parties=[],
        player_location_id="hub",
        llm_client_override=fake_add,
    )
    assert fake_add.calls == 1
    assert "c_mira" in res_add.updated_char_plans
    added_plan = res_add.updated_char_plans["c_mira"]
    assert added_plan is not None and len(added_plan.appointments) == 1
    appt_id = added_plan.appointments[0].id
    assert any(ev.kind == "auto_extracted_appointment" for ev in res_add.movement_events)

    # Reschedule then cancel
    fake_resched = _FakeLLM(
        AppointmentExtractionResult(
            operations=[
                AppointmentExtractionOp(
                    op="reschedule",
                    explicitly_agreed=True,
                    unit_kind="character",
                    unit_id="c_mira",
                    appointment_id=appt_id,
                    scheduled_arrival_at="2084-06-15 19:00",
                    location_id="",
                    label="Evening Exchange",
                ),
            ]
        )
    )
    res_rs = await extract_and_apply_dialogue_appointments(
        world_timestamp="2084-06-15 10:30",
        user_message="Can we reschedule to 19:00?",
        turn_prose="Mira nods, '19:00 works.'",
        edges=edges,
        allowed_locations=locs,
        co_present_characters=[mira],
        character_states={"c_mira": _snap("c_mira", "hub", added_plan)},
        co_present_npc_parties=[],
        player_location_id="hub",
        llm_client_override=fake_resched,
    )
    rs_plan = res_rs.updated_char_plans["c_mira"]
    assert rs_plan is not None and rs_plan.appointments[0].scheduled_arrival_at == "2084-06-15 19:00"

    fake_cancel = _FakeLLM(
        AppointmentExtractionResult(
            operations=[
                AppointmentExtractionOp(
                    op="cancel",
                    explicitly_agreed=True,
                    unit_kind="character",
                    unit_id="c_mira",
                    appointment_id=appt_id,
                )
            ]
        )
    )
    res_can = await extract_and_apply_dialogue_appointments(
        world_timestamp="2084-06-15 11:00",
        user_message="Actually, call off tonight's meeting.",
        turn_prose="Mira crosses it off her calendar.",
        edges=edges,
        allowed_locations=locs,
        co_present_characters=[mira],
        character_states={"c_mira": _snap("c_mira", "hub", rs_plan)},
        co_present_npc_parties=[],
        player_location_id="hub",
        llm_client_override=fake_cancel,
    )
    assert res_can.updated_char_plans["c_mira"] is None
    assert any(ev.kind == "auto_extracted_appointment" for ev in res_can.movement_events)

    # Offline fallback returns clean empty no-op
    monkeypatch.setattr(settings, "allow_offline_fallback", True)
    fake_err = _FakeLLM(RuntimeError("offline"))
    res_off = await extract_and_apply_dialogue_appointments(
        world_timestamp="2084-06-15 10:00",
        user_message="See you at 16:00.",
        turn_prose="Mira agrees.",
        edges=edges,
        allowed_locations=locs,
        co_present_characters=[mira],
        character_states={"c_mira": _snap("c_mira", "hub")},
        co_present_npc_parties=[],
        player_location_id="hub",
        llm_client_override=fake_err,
    )
    assert res_off.source == "offline_fallback"
    assert res_off.updated_char_plans == {}


@pytest.mark.asyncio
async def test_stage4b_appointment_extractor_narrator_gate_and_party_pause_preservation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    locs = [_loc("hub", "Hub", is_start=True), _loc("plaza", "Plaza")]
    edges = [_edge("e1", "hub", "plaza", distance=700), _edge("e2", "plaza", "hub", distance=700)]
    comp = CharacterRecord(
        id="c_comp",
        owner_id="u1",
        world_id="w1",
        name="Vex",
        tagline="Scout",
        core_persona="Scout",
        core_drive="Explore",
        core_fear="Traps",
        baseline_psyche=BaselinePsyche(
            core_drive="Explore",
            core_fear="Traps",
            default_want="Scout",
            default_plan="Watch",
        ),
        voice_lines=["Copy."],
        created_at="2026-01-01T00:00:00Z",
    )
    npc_mate = comp.model_copy(update={"id": "c_npc", "name": "Kael"})
    npc_mate2 = comp.model_copy(update={"id": "c_npc2", "name": "Bram"})

    fake_extractor_calls: list[dict[str, Any]] = []

    async def _fake_stage4_extract(**kwargs: Any):
        fake_extractor_calls.append(kwargs)
        p_plan = build_movement_plan(
            mode="routine",
            current_location_id="hub",
            appointments=[
                AppointmentEntry(
                    id="auto_comp",
                    scheduled_arrival_at="2084-06-15 18:00",
                    location_id="plaza",
                    label="Meet",
                )
            ],
            edges=edges,
            valid_location_ids={"hub", "plaza"},
            player_location_id="hub",
            world_timestamp="2084-06-15 10:00",
        )
        n_plan = build_movement_plan(
            mode="routine",
            current_location_id="hub",
            appointments=[
                AppointmentEntry(
                    id="auto_npc",
                    scheduled_arrival_at="2084-06-15 19:00",
                    location_id="plaza",
                    label="Solo Errand",
                )
            ],
            edges=edges,
            valid_location_ids={"hub", "plaza"},
            player_location_id="hub",
            world_timestamp="2084-06-15 10:00",
        )
        from app.engine.appointment_extractor import AppointmentExtractionApplyResult

        return AppointmentExtractionApplyResult(
            source="llm",
            updated_char_plans={"c_comp": p_plan, "c_npc": n_plan},
        )

    monkeypatch.setattr(
        "app.engine.clerk.stage4_movement_gossip.resolve_appointment_extractor_fn",
        lambda: _fake_stage4_extract,
    )

    dummy_world = SimpleNamespace(id="w1", locations=locs, edges=edges)

    player_party = PartyRecord(
        id="p_user",
        name="Crew",
        member_ids=[USER_PARTY_MEMBER_ID, "c_comp"],
        leader_id=USER_PARTY_MEMBER_ID,
        location_id="hub",
    )
    npc_party = PartyRecord(
        id="p_npc",
        name="Guild",
        member_ids=["c_npc", "c_npc2"],
        leader_id="c_npc",
        location_id="hub",
    )

    narrator_turn = SimpleNamespace(
        id="t_narr",
        campaign_id="camp1",
        parent_turn_id="t0",
        depth_index=1,
        actor_id="__narrator__",
        user_message="See you at 18:00 at Plaza.",
        raw_prose="Everyone agrees.",
        world_snapshot=WorldStateSnapshot(
            turn_id="t_narr",
            active_location_id="hub",
            world_timestamp="2084-06-15 10:00",
            visited_location_ids=["hub"],
            parties=[player_party, npc_party],
        ),
        character_states={
            "c_comp": _snap("c_comp", "hub", None, turn_id="t_narr"),
            "c_npc": _snap("c_npc", "hub", None, turn_id="t_narr"),
            "c_npc2": _snap("c_npc2", "hub", None, turn_id="t_narr"),
        },
        created_at="2026-01-01T00:00:00Z",
    )

    class _MinRepo:
        pass

    ctx_narr = ClerkTurnContext(
        repo=_MinRepo(),  # type: ignore[arg-type]
        campaign_id="camp1",
        world_id="w1",
        character=comp,
        completed_turn=narrator_turn,  # type: ignore[arg-type]
        active_location=locs[0],
        neighbors=[locs[1]],
        present_characters=[comp, npc_mate, npc_mate2],
        all_participants=[comp, npc_mate, npc_mate2],
    )
    ctx_narr.world_rec = dummy_world  # type: ignore[assignment]
    ctx_narr.scene_characters = [comp, npc_mate, npc_mate2]
    ctx_narr.updated_world_snapshot = narrator_turn.world_snapshot.model_copy(deep=True)
    ctx_narr.new_location_id = "hub"
    ctx_narr.current_timestamp = "2084-06-15 09:50"
    ctx_narr.new_timestamp = "2084-06-15 10:00"
    ctx_narr.auto_extract_appointments_enabled = True
    ctx_narr.is_narrator_turn = True

    from app.engine.clerk.stage4_movement_gossip import _extract_auto_appointments_from_dialogue

    await _extract_auto_appointments_from_dialogue(ctx_narr, [])
    assert fake_extractor_calls == []

    # Now non-narrator dialogue turn: co-present NPC-party member IS included AND party pause is preserved!
    ctx_narr.is_narrator_turn = False
    await _extract_auto_appointments_from_dialogue(ctx_narr, [])
    assert len(fake_extractor_calls) == 1
    passed_char_ids = {c.id for c in fake_extractor_calls[0]["co_present_characters"]}
    assert {"c_comp", "c_npc"}.issubset(passed_char_ids)
    assert ctx_narr.updated_states_by_char["c_comp"].movement_plan is not None
    assert ctx_narr.updated_states_by_char["c_comp"].movement_plan.status == "paused_in_player_party"
    assert ctx_narr.updated_states_by_char["c_npc"].movement_plan is not None
    assert ctx_narr.updated_states_by_char["c_npc"].movement_plan.status == "paused_in_npc_party"


# ---------------------------------------------------------------------------
# 6. Masking, API Preservation, Party Inheritance, GM Talk & .zcc Remap
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_api_masking_secret_preservation_party_inherit_gm_tools_and_zcc(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("appt_api")
    persona = repo.create_persona(PersonaCreatePayload(name="Runner"), user_id)
    w = seed_world(
        repo,
        owner_id=user_id,
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Hub",
                summary="Main hub",
                description="Hub.",
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="plaza",
                name="Plaza",
                summary="Public plaza",
                description="Plaza.",
                is_character_starting_location=True,
            ),
            LocationNodeDraft(
                key="vault",
                name="Secret Vault",
                summary="Hidden bunker",
                description="Vault.",
                is_character_starting_location=True,
            ),
        ],
        edges=[
            LocationEdgeDraft(from_key="hub", to_key="plaza", direction_label="E", distance_meters=700),
            LocationEdgeDraft(from_key="plaza", to_key="hub", direction_label="W", distance_meters=700),
            LocationEdgeDraft(from_key="hub", to_key="vault", direction_label="D", distance_meters=700, is_secret=True),
            LocationEdgeDraft(from_key="vault", to_key="hub", direction_label="U", distance_meters=700, is_secret=True),
        ],
        global_rules=WorldGlobalRules(
            genre="Cyberpunk",
            tone="Noir",
            setting_overview="Rain",
            tech_or_magic_rules="Tech",
            starting_timestamp="2084-06-15 08:00",
            auto_extract_appointments=True,
        ),
    )
    hub_id, plaza_id, vault_id = w.locations[0].id, w.locations[1].id, w.locations[2].id
    c1 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Mira")
    c2 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Rook")
    camp = repo.create_campaign(
        name="Appt Full Stack",
        world_id=w.id,
        character_id=c1.id,
        character_ids=[c1.id, c2.id],
        persona_id=persona.id,
        owner_id=user_id,
    )
    assert camp.world_settings.auto_extract_appointments is True

    # Set both public & secret appointments in GM Mode
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": True})
    res_set = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "appointments": [
                {"id": "a_pub", "scheduled_arrival_at": "2084-06-15 10:00", "location_id": plaza_id, "label": "Cafe"},
                {"id": "a_sec", "scheduled_arrival_at": "2084-06-15 14:00", "location_id": vault_id, "label": "Secret Drop"},
            ],
        },
    )
    assert res_set.status_code == 200

    # Turn off GM Mode -> GET masks a_sec location & label
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": False})
    state_res = client.get(f"/api/campaigns/{camp.id}/state", headers=headers)
    assert state_res.status_code == 200
    mira_plan = state_res.json()["character_states"][c1.id]["movement_plan"]
    by_id = {a["id"]: a for a in mira_plan["appointments"]}
    assert by_id["a_pub"]["location_id"] == plaza_id
    assert by_id["a_sec"]["location_id"] == SECRET_ROUTINE_LOCATION_SENTINEL
    assert by_id["a_sec"]["label"] is None

    # Player-Mode direct 403 when trying to target unrevealed vault directly
    bad_set = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "appointments": [{"scheduled_arrival_at": "2084-06-15 12:00", "location_id": vault_id}],
        },
    )
    assert bad_set.status_code == 403

    # Player-Mode non-clear edit adds visible appointment while PRESERVING a_sec!
    keep_sec = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "appointments": [
                {"id": "a_pub", "scheduled_arrival_at": "2084-06-15 10:30", "location_id": plaza_id},
            ],
        },
    )
    assert keep_sec.status_code == 200
    raw_bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    raw_mira_appts = raw_bundle.character_states[c1.id].movement_plan.appointments  # type: ignore[union-attr]
    assert {a.id for a in raw_mira_appts} == {"a_pub", "a_sec"}

    # Player-Mode clear_appointments removes public appointment while STILL preserving hidden a_sec,
    # AND submitting an appointment colliding with hidden a_sec timestamp fails cleanly with 400!
    col_res = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "appointments": [
                {"id": "a_col", "scheduled_arrival_at": "2084-06-15 14:00", "location_id": plaza_id},
            ],
        },
    )
    assert col_res.status_code == 400
    clear_pub = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={"clear_appointments": True},
    )
    assert clear_pub.status_code == 200
    raw_after_clear = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    raw_appts_after_clear = raw_after_clear.character_states[c1.id].movement_plan.appointments  # type: ignore[union-attr]
    assert [a.id for a in raw_appts_after_clear] == ["a_sec"]

    # Custom non-timestamp calendar rejects dated appointments with 422
    w_custom = seed_world(
        repo,
        owner_id=user_id,
        locations=[
            LocationNodeDraft(key="c_hub", name="Hub", summary="H", description="H", is_starting_location=True),
            LocationNodeDraft(key="c_p", name="Plaza", summary="P", description="P"),
        ],
        edges=[
            LocationEdgeDraft(from_key="c_hub", to_key="c_p", direction_label="N", distance_meters=700),
            LocationEdgeDraft(from_key="c_p", to_key="c_hub", direction_label="S", distance_meters=700),
        ],
        global_rules=WorldGlobalRules(
            genre="Fantasy",
            tone="Epic",
            setting_overview="Myth",
            tech_or_magic_rules="Magic",
            starting_timestamp="3rd Moon of Frost",
        ),
    )
    c_cust = seed_character(repo, owner_id=user_id, world_id=w_custom.id, name="Alden")
    camp_cust = repo.create_campaign(
        name="Custom Clock Appts",
        world_id=w_custom.id,
        character_id=c_cust.id,
        persona_id=persona.id,
        owner_id=user_id,
    )
    bad_clock_res = client.patch(
        f"/api/campaigns/{camp_cust.id}/characters/{c_cust.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "appointments": [{"scheduled_arrival_at": "2084-06-15 12:00", "location_id": w_custom.locations[1].id}],
        },
    )
    assert bad_clock_res.status_code == 422

    # Unit masking helper clears active_appointment_id & status_reason pointing to secret location
    plan_with_secret_active = raw_bundle.character_states[c1.id].movement_plan.model_copy(  # type: ignore[union-attr]
        update={
            "active_appointment_id": "a_sec",
            "status": "blocked",
            "status_reason": f"Blocked en route to Secret Vault ({vault_id}).",
        }
    )
    masked_plan = mask_movement_plan_for_player(
        plan_with_secret_active,
        edges=w.edges,
        revealed_edge_ids=set(),
        revealed_edge_pairs=set(),
        non_secret_reachable_ids={hub_id, plaza_id},
    )
    assert masked_plan is not None
    assert masked_plan.active_appointment_id is None
    assert masked_plan.status_reason is None or "Secret Vault" not in masked_plan.status_reason
    assert any(a.location_id == SECRET_ROUTINE_LOCATION_SENTINEL for a in masked_plan.appointments)
    masked_evs = mask_movement_events_for_player(
        [
            MovementEvent(
                unit_kind="solo",
                unit_id=c1.id,
                unit_name="Mira",
                character_id=c1.id,
                kind="appointment_missed",
                from_location_id=hub_id,
                to_location_id=vault_id,
                note="Mira missed her appointment at Secret Vault (scheduled 2084-06-15 14:00).",
            )
        ],
        edges=w.edges,
        revealed_edge_ids=set(),
        non_secret_reachable_ids={hub_id, plaza_id},
    )
    assert masked_evs[0].to_location_id == hub_id
    assert "Secret Vault" not in masked_evs[0].note
    assert masked_evs[0].note == "Mira missed a scheduled appointment."

    # GM Talk get_movement_plans + propose_movement_plan + 403 guard on masked sentinel
    vis_player = _compute_branch_visibility(raw_bundle)
    tool_res, _, _ = await execute_gm_tool(
        repo,
        bundle=raw_bundle,
        vis=vis_player,
        base_world_ids=set(),
        call=LlmToolCall(id="tc1", name="get_movement_plans", arguments={"unit_query": "Mira"}),
        emitted_proposals=[],
    )
    assert tool_res["solo_characters"][0]["routine_state"]["is_appointment"] is True

    emitted: list[Any] = []
    prop_res, _, mprop = await execute_gm_tool(
        repo,
        bundle=raw_bundle,
        vis=vis_player,
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc2",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": "Rook",
                "action": "set",
                "appointments": [{"scheduled_arrival_at": "2084-06-15 15:00", "location_id": plaza_id, "label": "Meet"}],
            },
        ),
        emitted_proposals=emitted,
    )
    assert prop_res["status"] == "proposal_ready"
    assert mprop is not None and len(mprop.draft.appointments) == 1

    # Persisted GM proposal 403 guard when Player submits __secret__ appointment on confirm
    secret_prop = GmMovementProposal(
        id="mprop_sec_1",
        status="pending",
        draft=GmMovementPlanProposalDraft(
            unit_kind="character",
            unit_id=c2.id,
            unit_name="Rook",
            action="set",
            mode="routine",
            appointments=[
                AppointmentEntry(
                    id="sec_gm",
                    scheduled_arrival_at="2084-06-15 16:00",
                    location_id=vault_id,
                )
            ],
        ),
    )
    masked_props = mask_gm_movement_proposals_for_player(
        [secret_prop],
        unlock_lore=False,
        edges=w.edges,
        revealed_edge_ids=set(),
        revealed_edge_pairs=set(),
        non_secret_reachable_ids={hub_id, plaza_id},
    )
    assert masked_props[0].draft.appointments[0].location_id == SECRET_ROUTINE_LOCATION_SENTINEL
    _, asst_msg = repo.append_gm_message_pair(
        camp.id,
        raw_bundle.active_branch_turns[-1].id,
        "Schedule Rook",
        [],
        "Proposal",
        [],
        assistant_movement_proposals=[secret_prop],
    )
    confirm_403 = client.post(
        f"/api/campaigns/{camp.id}/gm/movement-proposals/{secret_prop.id}/confirm",
        headers=headers,
        json={"proposal_message_id": asst_msg.id, "draft": masked_props[0].draft.model_dump()},
    )
    assert confirm_403.status_code == 403

    # NPC party creation with inherit_leader_movement_plan=True blocks secret leader plan in Player Mode (403)
    party_403 = client.post(
        f"/api/campaigns/{camp.id}/parties",
        headers=headers,
        json={"member_ids": [c1.id, c2.id], "name": "Pair", "inherit_leader_movement_plan": True},
    )
    assert party_403.status_code == 403

    # With GM Mode enabled, inherit_leader_movement_plan=True carries Mira's appointments
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": True})
    party_res = client.post(
        f"/api/campaigns/{camp.id}/parties",
        headers=headers,
        json={"member_ids": [c1.id, c2.id], "name": "Pair", "inherit_leader_movement_plan": True},
    )
    assert party_res.status_code == 200
    created_party = next(p for p in party_res.json()["current_world_snapshot"]["parties"] if p["name"] == "Pair")
    assert len(created_party["movement_plan"]["appointments"]) >= 1

    # .zcc remap remaps appointments & active_appointment_id and preserves appointment-only plans
    remapped_plan = _remap_movement_plan_dict(
        {
            "mode": "routine",
            "appointments": [
                {"id": "a1", "scheduled_arrival_at": "2084-06-15 10:00", "location_id": plaza_id},
                {"id": "a_drop", "scheduled_arrival_at": "2084-06-15 12:00", "location_id": "missing"},
            ],
            "active_appointment_id": "a_drop",
            "in_transit": True,
        },
        {plaza_id: "plaza_new"},
    )
    assert remapped_plan is not None
    assert len(remapped_plan["appointments"]) == 1
    assert remapped_plan["appointments"][0]["location_id"] == "plaza_new"
    assert remapped_plan["active_appointment_id"] is None
    assert remapped_plan["in_transit"] is False

    remapped_gm_json = _remap_gm_movement_proposals_json(
        [
            {
                "id": "old",
                "draft": {
                    "unit_kind": "character",
                    "unit_id": "c1",
                    "unit_name": "Mira",
                    "action": "set",
                    "mode": "routine",
                    "appointments": [{"id": "a1", "scheduled_arrival_at": "2084-06-15 10:00", "location_id": plaza_id}],
                },
            }
        ],
        {"c1": "c1_new", plaza_id: "plaza_new"},
    )
    assert "plaza_new" in remapped_gm_json


def test_long_wait_routine_with_distant_appointment_fast_forwards_safely() -> None:
    locs = {_loc("hub").id: "Hub", _loc("cafe").id: "Cafe", _loc("docks").id: "Docks", _loc("tower").id: "Tower"}
    valid_ids = set(locs.keys())
    edges = [
        _edge("e1", "hub", "cafe", distance=700),
        _edge("e2", "cafe", "hub", distance=700),
        _edge("e3", "cafe", "docks", distance=700),
        _edge("e4", "docks", "cafe", distance=700),
        _edge("e5", "docks", "tower", distance=700),
        _edge("e6", "tower", "docks", distance=700),
    ]

    # (a) 30-day /wait with high-frequency 12-stop/day routine (>600 ticks without FF, exceeding MAX_TICK_STEPS=512)
    #     + appointment on day 25 arrives cleanly
    dense_entries = [
        RoutineEntry(
            location_id="cafe" if h % 2 == 0 else "docks",
            target_time=f"{h:02d}:00",
        )
        for h in range(1, 24, 2)
    ]
    daily_plan = MovementPlan(
        mode="routine",
        routine_entries=dense_entries,
        appointments=[
            AppointmentEntry(
                id="appt_d25",
                scheduled_arrival_at="2084-07-10 12:00",
                location_id="tower",
                linger_minutes=60,
            )
        ],
    )
    loc_out, plan_out, evs = advance_movement_plan(
        unit_kind="solo",
        unit_id="c_mira",
        unit_name="Mira",
        party_id=None,
        character_id="c_mira",
        current_location_id="cafe",
        plan=daily_plan,
        edges=edges,
        valid_location_ids=valid_ids,
        location_names=locs,
        elapsed_minutes=30 * 24 * 60,
        start_player_location_id="hub",
        new_player_location_id="hub",
        prev_world_timestamp="2084-06-15 08:00",
        new_world_timestamp="2084-07-15 08:00",
    )
    assert plan_out is not None
    assert any(e.kind == "appointment_completed" for e in evs)
    assert not any(e.kind == "appointment_missed" for e in evs)
    assert plan_out.appointments == []
    assert loc_out in valid_ids

    # (b) Weekly days_of_week routine preserves weekday parity (2084-06-15 is Thursday -> 3) and arrives on day 25
    weekly_plan = MovementPlan(
        mode="routine",
        routine_entries=[
            RoutineEntry(location_id="cafe", target_time="08:00", days_of_week=[3]),
            RoutineEntry(location_id="docks", target_time="18:00", days_of_week=[3]),
        ],
        appointments=[
            AppointmentEntry(
                id="appt_w25",
                scheduled_arrival_at="2084-07-10 12:00",
                location_id="tower",
                linger_minutes=60,
            )
        ],
    )
    _loc_w, plan_w, evs_w = advance_movement_plan(
        unit_kind="solo",
        unit_id="c_mira",
        unit_name="Mira",
        party_id=None,
        character_id="c_mira",
        current_location_id="cafe",
        plan=weekly_plan,
        edges=edges,
        valid_location_ids=valid_ids,
        location_names=locs,
        elapsed_minutes=30 * 24 * 60,
        start_player_location_id="hub",
        new_player_location_id="hub",
        prev_world_timestamp="2084-06-15 08:00",
        new_world_timestamp="2084-07-15 08:00",
    )
    assert plan_w is not None
    assert any(e.kind == "appointment_completed" for e in evs_w)
    assert not any(e.kind == "appointment_missed" for e in evs_w)

    # (c) Multi-day travel route (> 24h leg) still reaches distant appointment without overshooting departure
    far_edges = [
        _edge("f1", "hub", "cafe", distance=700),
        _edge("f2", "cafe", "hub", distance=700),
        _edge("f3", "cafe", "tower", distance=120000),  # ~2000 min (~33.3 hours) at 60 m/min
        _edge("f4", "tower", "cafe", distance=120000),
    ]
    far_plan = MovementPlan(
        mode="routine",
        routine_entries=[
            RoutineEntry(location_id="cafe", target_time="08:00"),
            RoutineEntry(location_id="hub", target_time="20:00"),
        ],
        appointments=[
            AppointmentEntry(
                id="appt_far",
                scheduled_arrival_at="2084-07-10 12:00",
                location_id="tower",
                linger_minutes=60,
            )
        ],
    )
    _loc_f, _plan_f, evs_f = advance_movement_plan(
        unit_kind="solo",
        unit_id="c_mira",
        unit_name="Mira",
        party_id=None,
        character_id="c_mira",
        current_location_id="cafe",
        plan=far_plan,
        edges=far_edges,
        valid_location_ids={"hub", "cafe", "tower"},
        location_names=locs,
        elapsed_minutes=30 * 24 * 60,
        start_player_location_id="docks",
        new_player_location_id="docks",
        prev_world_timestamp="2084-06-15 08:00",
        new_world_timestamp="2084-07-15 08:00",
    )
    assert any(e.kind == "appointment_completed" for e in evs_f)
    assert not any(e.kind == "appointment_missed" for e in evs_f)

    # (d) Lingering appointment (arrived_at set) does NOT fast-forward prematurely
    linger_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(location_id="cafe", target_time="08:00")],
        appointments=[
            AppointmentEntry(
                id="appt_ling",
                scheduled_arrival_at="2084-06-15 08:00",
                location_id="tower",
                linger_minutes=120,
                arrived_at="2084-06-15 08:00",
            )
        ],
    )
    _loc_l, plan_l, evs_l = advance_movement_plan(
        unit_kind="solo",
        unit_id="c_mira",
        unit_name="Mira",
        party_id=None,
        character_id="c_mira",
        current_location_id="tower",
        plan=linger_plan,
        edges=edges,
        valid_location_ids=valid_ids,
        location_names=locs,
        elapsed_minutes=60.0,
        start_player_location_id="hub",
        new_player_location_id="hub",
        prev_world_timestamp="2084-06-15 08:30",
        new_world_timestamp="2084-06-15 09:30",
    )
    assert plan_l is not None and len(plan_l.appointments) == 1
    assert not any(e.kind == "appointment_completed" for e in evs_l)

    # (e) Two widely separated appointments (day 4 and day 28) on a 12-stop/day routine during 30-day /wait
    #     must reset fast-forward after the first completes so the second does not exhaust MAX_TICK_STEPS=512
    two_appt_plan = MovementPlan(
        mode="routine",
        routine_entries=dense_entries,
        appointments=[
            AppointmentEntry(
                id="appt_d4",
                scheduled_arrival_at="2084-06-19 12:00",
                location_id="tower",
                linger_minutes=60,
            ),
            AppointmentEntry(
                id="appt_d28",
                scheduled_arrival_at="2084-07-13 12:00",
                location_id="tower",
                linger_minutes=60,
            ),
        ],
    )
    _loc_2, plan_2, evs_2 = advance_movement_plan(
        unit_kind="solo",
        unit_id="c_mira",
        unit_name="Mira",
        party_id=None,
        character_id="c_mira",
        current_location_id="cafe",
        plan=two_appt_plan,
        edges=edges,
        valid_location_ids=valid_ids,
        location_names=locs,
        elapsed_minutes=30 * 24 * 60,
        start_player_location_id="hub",
        new_player_location_id="hub",
        prev_world_timestamp="2084-06-15 08:00",
        new_world_timestamp="2084-07-15 08:00",
    )
    assert plan_2 is not None and plan_2.appointments == []
    assert sum(1 for e in evs_2 if e.kind == "appointment_completed") == 2
    assert not any(e.kind == "appointment_missed" for e in evs_2)


def test_manual_route_paused_on_scene_reconciles_appointments() -> None:
    locs = {"hub": "Hub", "plaza": "Plaza"}
    edges = [_edge("e1", "hub", "plaza"), _edge("e2", "plaza", "hub")]

    # At appointment venue while paused_on_scene -> records arrival & completes on time
    route_at_venue = MovementPlan(
        mode="manual",
        target_location_ids=["plaza"],
        route_stops=[RouteStop(location_id="plaza", dwell_minutes=10)],
        status="paused_on_scene",
        appointments=[
            AppointmentEntry(
                id="a_here",
                scheduled_arrival_at="2084-06-15 12:00",
                location_id="hub",
                linger_minutes=30,
            )
        ],
    )
    _, rec_here, _evs_here = advance_movement_plan(
        unit_kind="solo",
        unit_id="c_mira",
        unit_name="Mira",
        party_id=None,
        character_id="c_mira",
        current_location_id="hub",
        plan=route_at_venue,
        edges=edges,
        valid_location_ids={"hub", "plaza"},
        location_names=locs,
        elapsed_minutes=30.0,
        start_player_location_id="hub",
        new_player_location_id="hub",
        prev_world_timestamp="2084-06-15 11:45",
        new_world_timestamp="2084-06-15 12:15",
    )
    assert rec_here is not None and rec_here.appointments[0].arrived_at == "2084-06-15 12:15"

    # Away from appointment venue past grace window while paused_on_scene -> marks missed
    route_away = MovementPlan(
        mode="manual",
        target_location_ids=["plaza"],
        route_stops=[RouteStop(location_id="plaza", dwell_minutes=10)],
        status="moving",
        appointments=[
            AppointmentEntry(
                id="a_miss",
                scheduled_arrival_at="2084-06-15 12:00",
                location_id="plaza",
                grace_minutes=15,
            )
        ],
    )
    _, rec_away, evs_away = advance_movement_plan(
        unit_kind="solo",
        unit_id="c_mira",
        unit_name="Mira",
        party_id=None,
        character_id="c_mira",
        current_location_id="hub",
        plan=route_away,
        edges=edges,
        valid_location_ids={"hub", "plaza"},
        location_names=locs,
        elapsed_minutes=60.0,
        start_player_location_id="hub",
        new_player_location_id="hub",
        prev_world_timestamp="2084-06-15 11:45",
        new_world_timestamp="2084-06-15 12:45",
    )
    assert rec_away is not None and rec_away.status == "paused_on_scene"
    assert rec_away.appointments == []
    assert any(e.kind == "appointment_missed" for e in evs_away)

    # Second paused_on_scene branch (player moved onto unit's location this turn: start != loc, new == loc)
    _, rec_second_branch, evs_second = advance_movement_plan(
        unit_kind="solo",
        unit_id="c_mira",
        unit_name="Mira",
        party_id=None,
        character_id="c_mira",
        current_location_id="hub",
        plan=route_at_venue,
        edges=edges,
        valid_location_ids={"hub", "plaza"},
        location_names=locs,
        elapsed_minutes=90.0,
        start_player_location_id="plaza",
        new_player_location_id="hub",
        prev_world_timestamp="2084-06-15 11:45",
        new_world_timestamp="2084-06-15 13:15",
    )
    assert rec_second_branch is not None and rec_second_branch.appointments == []
    assert any(e.kind == "appointment_missed" for e in evs_second)


def test_appointment_extractor_prefilter_gates_atmospheric_words() -> None:
    # Atmospheric RP prose without commitment cue must NOT fire Clerk extractor
    assert should_run_appointment_extractor("I walk outside.", "Dawn broke over the alley.", False) is False
    assert should_run_appointment_extractor("She watches the street.", "The neon flickered at midnight.", False) is False
    assert should_run_appointment_extractor("", "Dusk settled over the docks.", False) is False
    assert should_run_appointment_extractor("It rained tonight.", "Noon heat shimmered off the chrome.", False) is False

    # Committed or explicit scheduling cues still fire
    assert should_run_appointment_extractor("See you at dusk.", "", False) is True
    assert should_run_appointment_extractor("Let's meet tomorrow.", "", False) is True
    assert should_run_appointment_extractor("I'll be there at midnight.", "", False) is True
    assert should_run_appointment_extractor("Next Tuesday at the plaza?", "", False) is True
    assert should_run_appointment_extractor("Four o'clock by the gate.", "", False) is True


@pytest.mark.asyncio
async def test_departing_scene_character_keeps_appointment_extraction_and_routine_leg(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.engine.clerk.stage4_movement_gossip import _extract_auto_appointments_from_dialogue

    locs = [
        _loc("refectory", "The Refectory", is_start=True),
        _loc("hall", "The Great Hall"),
        _loc("room101", "Room 101"),
        _loc("library", "The Great Library"),
    ]
    edges = [
        _edge("e_rh", "refectory", "hall", distance=60.0),
        _edge("e_hr", "hall", "refectory", distance=60.0),
        _edge("e_h1", "hall", "room101", distance=60.0),
        _edge("e_1h", "room101", "hall", distance=60.0),
        _edge("e_hl", "hall", "library", distance=60.0),
        _edge("e_lh", "library", "hall", distance=60.0),
    ]
    lilly = CharacterRecord(
        id="c_lilly",
        owner_id="u1",
        world_id="w1",
        name="Lilly Shepherd",
        tagline="Bookish student",
        core_persona="Bookish student",
        core_drive="Learn",
        core_fear="Failing",
        baseline_psyche=BaselinePsyche(
            core_drive="Learn",
            core_fear="Failing",
            default_want="Make it to class",
            default_plan="Walk to Room 101",
        ),
        voice_lines=["Three-thirty."],
        created_at="2026-01-01T00:00:00Z",
    )
    routine_entries = [
        RoutineEntry(
            target_time="12:45",
            location_id="room101",
            label="2nd Period",
            days_of_week=[0, 1, 2, 3, 4],
        ),
        RoutineEntry(
            target_time="15:36",
            location_id="library",
            label="Study",
            days_of_week=[0, 1, 2, 3, 4],
        ),
    ]
    lilly_plan = MovementPlan(
        mode="routine",
        routine_entries=routine_entries,
        appointments=[],
        status="moving",
        target_index=0,
        waypoints=["hall", "room101"],
        scheduled_departure_at="2024-09-02 12:44",
        scheduled_arrival_at="2024-09-02 12:45",
    )
    lilly_post_state = _snap("c_lilly", "hall", lilly_plan, turn_id="t19")
    turn19 = SimpleNamespace(
        id="t19",
        campaign_id="camp1",
        parent_turn_id="t18",
        depth_index=19,
        actor_id="c_lilly",
        user_message='"Three-thirty today at the library then," I say.',
        raw_prose='"Three-thirty," Lilly confirms. "See you later," she adds before slipping out into the hall.',
        world_snapshot=WorldStateSnapshot(
            turn_id="t19",
            active_location_id="refectory",
            world_timestamp="2024-09-02 12:45",
            visited_location_ids=["refectory", "hall", "room101", "library"],
            parties=[],
        ),
        character_states={"c_lilly": lilly_post_state},
        created_at="2026-01-01T00:00:00Z",
    )

    class _MinRepo:
        pass

    captured_prompts: list[str] = []

    class _DepartingAddLLM:
        async def complete_structured(self, messages: list[dict[str, str]], *args: Any, **kwargs: Any) -> Any:
            captured_prompts.append(messages[1]["content"])
            return AppointmentExtractionResult(
                operations=[
                    AppointmentExtractionOp(
                        op="add",
                        explicitly_agreed=True,
                        unit_kind="character",
                        unit_id="c_lilly",
                        scheduled_arrival_at="2024-09-02 15:30",
                        location_id="library",
                        label="Meet at the library",
                        meeting_with=["player"],
                    )
                ]
            )

    from app.engine import appointment_extractor as ae_mod

    monkeypatch.setattr(ae_mod, "llm_client", _DepartingAddLLM())

    ctx = ClerkTurnContext(
        repo=_MinRepo(),  # type: ignore[arg-type]
        campaign_id="camp1",
        world_id="w1",
        character=lilly,
        completed_turn=turn19,  # type: ignore[arg-type]
        active_location=locs[0],
        neighbors=[],
        present_characters=[lilly],
        all_participants=[lilly],
    )
    ctx.clerk_prof = ModelProfile(provider="ollama", model="test", max_tokens=200)
    ctx.world_rec = SimpleNamespace(id="w1", locations=locs, edges=edges)  # type: ignore[assignment]
    ctx.scene_characters = [lilly]
    ctx.known_participants = [lilly]
    ctx.updated_world_snapshot = turn19.world_snapshot.model_copy(deep=True)
    ctx.updated_states_by_char = {"c_lilly": lilly_post_state}
    ctx.new_location_id = "refectory"
    ctx.current_timestamp = "2024-09-02 12:43"
    ctx.new_timestamp = "2024-09-02 12:45"
    ctx.auto_extract_appointments_enabled = True
    ctx.is_narrator_turn = False

    movement_events: list[MovementEvent] = []
    await _extract_auto_appointments_from_dialogue(ctx, movement_events)

    assert len(captured_prompts) == 1
    assert "character id=c_lilly name=Lilly Shepherd" in captured_prompts[0]
    updated_state = ctx.updated_states_by_char["c_lilly"]
    assert updated_state.current_location_id == "hall"
    plan = updated_state.movement_plan
    assert plan is not None
    assert len(plan.appointments) == 1
    assert plan.appointments[0].scheduled_arrival_at == "2024-09-02 15:30"
    assert plan.appointments[0].location_id == "library"
    # Active 12:45 routine leg must be preserved rather than skipped to 15:36
    assert plan.status == "moving"
    assert plan.target_index == 0
    assert plan.scheduled_arrival_at == "2024-09-02 12:45"
    assert plan.waypoints == ["hall", "room101"]
    assert any(
        e.kind == "auto_extracted_appointment" and e.character_id == "c_lilly"
        for e in movement_events
    )


@pytest.mark.asyncio
async def test_player_move_away_includes_scene_chars_pre_scene_party_and_excludes_dormant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.engine.clerk.stage4_movement_gossip import _extract_auto_appointments_from_dialogue
    from app.engine.appointment_extractor import AppointmentExtractionApplyResult

    locs = [
        _loc("refectory", "The Refectory", is_start=True),
        _loc("hall", "The Great Hall"),
        _loc("library", "The Great Library"),
    ]
    edges = [
        _edge("e_rh", "refectory", "hall", distance=60.0),
        _edge("e_hr", "hall", "refectory", distance=60.0),
        _edge("e_hl", "hall", "library", distance=60.0),
        _edge("e_lh", "library", "hall", distance=60.0),
    ]
    lilly = CharacterRecord(
        id="c_lilly",
        owner_id="u1",
        world_id="w1",
        name="Lilly Shepherd",
        tagline="Student",
        core_persona="Student",
        core_drive="Learn",
        core_fear="Failing",
        baseline_psyche=BaselinePsyche(
            core_drive="Learn",
            core_fear="Failing",
            default_want="Study",
            default_plan="Read",
        ),
        voice_lines=["See you later."],
        created_at="2026-01-01T00:00:00Z",
    )
    dormant = lilly.model_copy(update={"id": "c_dormant", "name": "Dormant NPC"})
    party_member = lilly.model_copy(update={"id": "c_pm", "name": "Party Member"})
    party_member2 = lilly.model_copy(update={"id": "c_pm2", "name": "Party Member 2"})
    npc_party = PartyRecord(
        id="p_study",
        name="Study Group",
        member_ids=["c_pm", "c_pm2"],
        leader_id="c_pm",
        location_id="library",
    )
    turn_obj = SimpleNamespace(
        id="t_move",
        campaign_id="camp1",
        parent_turn_id="t0",
        depth_index=2,
        actor_id="c_lilly",
        user_message="See you at 16:00 at the library, heading to the hall now.",
        raw_prose="You wave goodbye to Lilly and the Study Group as you head into the hall.",
        world_snapshot=WorldStateSnapshot(
            turn_id="t_move",
            active_location_id="hall",
            world_timestamp="2024-09-02 12:45",
            visited_location_ids=["refectory", "hall", "library"],
            parties=[npc_party],
        ),
        character_states={
            "c_lilly": _snap("c_lilly", "refectory", None, turn_id="t_move"),
            "c_dormant": _snap("c_dormant", "refectory", None, turn_id="t_move"),
            "c_pm": _snap("c_pm", "library", None, turn_id="t_move"),
            "c_pm2": _snap("c_pm2", "library", None, turn_id="t_move"),
        },
        created_at="2026-01-01T00:00:00Z",
    )
    captured_kwargs: list[dict[str, Any]] = []

    async def _fake_extract(**kwargs: Any) -> AppointmentExtractionApplyResult:
        captured_kwargs.append(kwargs)
        return AppointmentExtractionApplyResult(source="skipped_prefilter")

    monkeypatch.setattr(
        "app.engine.clerk.stage4_movement_gossip.resolve_appointment_extractor_fn",
        lambda: _fake_extract,
    )

    class _MinRepo:
        pass

    ctx = ClerkTurnContext(
        repo=_MinRepo(),  # type: ignore[arg-type]
        campaign_id="camp1",
        world_id="w1",
        character=lilly,
        completed_turn=turn_obj,  # type: ignore[arg-type]
        active_location=locs[0],
        neighbors=[],
        present_characters=[lilly, dormant],
        all_participants=[lilly, dormant, party_member, party_member2],
        dormant_bundled_character_ids={"c_dormant"},
    )
    ctx.clerk_prof = ModelProfile(provider="ollama", model="test", max_tokens=200)
    ctx.world_rec = SimpleNamespace(id="w1", locations=locs, edges=edges)  # type: ignore[assignment]
    ctx.scene_characters = [lilly, dormant]
    ctx.known_participants = [lilly, dormant, party_member, party_member2]
    ctx.updated_world_snapshot = turn_obj.world_snapshot.model_copy(deep=True)
    ctx.pre_on_scene_party_ids = {"p_study"}
    ctx.new_location_id = "hall"
    ctx.current_timestamp = "2024-09-02 12:43"
    ctx.new_timestamp = "2024-09-02 12:45"
    ctx.auto_extract_appointments_enabled = True
    ctx.is_narrator_turn = False

    await _extract_auto_appointments_from_dialogue(ctx, [])

    assert len(captured_kwargs) == 1
    passed_char_ids = {c.id for c in captured_kwargs[0]["co_present_characters"]}
    passed_party_ids = {p.id for p in captured_kwargs[0]["co_present_npc_parties"]}
    assert "c_lilly" in passed_char_ids
    assert "c_dormant" not in passed_char_ids
    assert "p_study" in passed_party_ids


@pytest.mark.asyncio
async def test_departing_scene_character_end_only_finalizes_ongoing_appointment(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, repo, _ = api_env
    _, user_id, _ = api_user_factory("clerk_depart_end")
    persona = repo.create_persona(PersonaCreatePayload(name="Jake"), user_id)
    w = seed_world(
        repo,
        owner_id=user_id,
        locations=[
            LocationNodeDraft(key="refectory", name="Refectory", summary="R", description="R", is_starting_location=True),
            LocationNodeDraft(key="hall", name="Great Hall", summary="H", description="H", is_character_starting_location=True),
        ],
        edges=[
            LocationEdgeDraft(from_key="refectory", to_key="hall", direction_label="N", distance_meters=60),
            LocationEdgeDraft(from_key="hall", to_key="refectory", direction_label="S", distance_meters=60),
        ],
        global_rules=WorldGlobalRules(
            genre="Slice of Life",
            tone="Warm",
            setting_overview="College",
            tech_or_magic_rules="Modern",
            starting_timestamp="2024-09-02 12:40",
            auto_extract_appointments=False,
        ),
    )
    ref_id, hall_id = w.locations[0].id, w.locations[1].id
    lilly = seed_character(repo, owner_id=user_id, world_id=w.id, name="Lilly Shepherd")
    camp = repo.create_campaign(
        name="Departing End",
        world_id=w.id,
        character_id=lilly.id,
        character_ids=[lilly.id],
        persona_id=persona.id,
        owner_id=user_id,
    )
    b0 = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert b0 is not None
    root_tid = camp.active_leaf_turn_id
    assert root_tid is not None

    ongoing = AppointmentEntry(
        id="a_lunch_meet",
        scheduled_arrival_at="2024-09-02 12:40",
        location_id=ref_id,
        linger_minutes=45,
        grace_minutes=15,
        status="ongoing",
        arrived_at="2024-09-02 12:40",
        started_at="2024-09-02 12:40",
        attended_ids=["player"],
    )
    st_start = b0.character_states[lilly.id].model_copy(
        update={
            "current_location_id": ref_id,
            "movement_plan": MovementPlan(mode="routine", appointments=[ongoing]),
        }
    )
    st_departed = st_start.model_copy(update={"current_location_id": hall_id})
    ws_next = b0.current_world_snapshot.model_copy(
        update={"active_location_id": ref_id, "world_timestamp": "2024-09-02 12:45"}
    )
    t1 = repo.save_turn_node(
        turn_id="t_depart_end",
        campaign_id=camp.id,
        parent_turn_id=root_tid,
        depth_index=1,
        user_message="Let's wrap up this meeting now before your class.",
        actor_id=lilly.id,
        raw_prose="Lilly nods, wrapping up before heading into the hall.",
        cognition=CognitionBlock(skipped=False),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=ws_next,
        character_state=st_departed,
        recalled_items=[],
    )

    class _DepartEndLLM:
        async def complete_structured(self, messages: list[dict[str, str]], *args: Any, **kwargs: Any) -> Any:
            assert f"character id={lilly.id} name=Lilly Shepherd" in messages[1]["content"]
            assert "a_lunch_meet" in messages[1]["content"]
            return AppointmentExtractionResult(
                operations=[
                    AppointmentExtractionOp(
                        op="end",
                        explicitly_agreed=True,
                        unit_kind="character",
                        unit_id=lilly.id,
                        appointment_id="a_lunch_meet",
                    )
                ]
            )

    from app.engine import appointment_extractor as ae_mod

    monkeypatch.setattr(ae_mod, "llm_client", _DepartEndLLM())

    ctx = ClerkTurnContext(
        repo=repo,
        campaign_id=camp.id,
        world_id=w.id,
        character=lilly,
        completed_turn=t1,
        active_location=w.locations[0],
        neighbors=[],
        present_characters=[lilly],
        all_participants=[lilly],
        persona_snapshot=persona,
    )
    ctx.clerk_prof = ModelProfile(provider="ollama", model="test", max_tokens=200)
    ctx.world_rec = w
    ctx.scene_characters = [lilly]
    ctx.known_participants = [lilly]
    ctx.char_name_map = {lilly.id: lilly.name}
    ctx.updated_world_snapshot = ws_next.model_copy(deep=True)
    ctx.new_location_id = ref_id
    ctx.current_timestamp = "2024-09-02 12:40"
    ctx.new_timestamp = "2024-09-02 12:45"
    ctx.turn_elapsed = 5
    ctx.new_campaign_elapsed = 5
    ctx.auto_extract_appointments_enabled = False
    ctx.all_char_locations = {lilly.id: ref_id}
    ctx.prev_states_by_char = {lilly.id: st_start}
    ctx.pre_on_scene_char_ids = {lilly.id}
    ctx.resolved_end_locs = {lilly.id: hall_id}
    ctx.updated_states_by_char = {lilly.id: st_departed.model_copy()}
    ctx.world_delta = WorldPostTurnDelta()

    await advance_movements_routines_and_gossip(ctx)

    assert ctx.updated_states_by_char[lilly.id].current_location_id == hall_id
    assert ctx.updated_states_by_char[lilly.id].movement_plan is None
    ended_evs = [
        e
        for e in (ctx.party_event_delta.movement_events if ctx.party_event_delta else [])
        if e.kind == "appointment_ended_early"
    ]
    assert len(ended_evs) == 1
    assert len(ctx.appointment_history_rows) == 1
    assert ctx.appointment_history_rows[0]["outcome"] == "completed"
    assert ctx.appointment_history_rows[0]["outcome_subtype"] == "explicit_end"


def test_has_spelled_clock_time_and_prefilter_spelled_forms() -> None:
    # Exact turn_45ab2f0b2b dialogue reproduction
    assert (
        should_run_appointment_extractor(
            '"three-thirty today at the library then," I say with a smile, "I\'ll look for your pencil, I promise,"',
            '"Three-thirty," she murmurs, offering a small, polite nod.',
            False,
        )
        is True
    )
    for sample in (
        "three-thirty today at the library then",
        "seven fifteen",
        "twelve forty-five",
        "nine oh five",
        "half past three",
        "quarter to five",
        "quarter till noon",
        "three pm",
        "eight a.m.",
        "3 p.m.",
        "3p.m.",
        "four o\u2019clock",
    ):
        assert has_spelled_clock_time(sample) is True, sample
        assert should_run_appointment_extractor(sample, "", False) is True, sample

    # Negative false-positive guards
    for non_clock in (
        "two fifteen-minute breaks",
        "one ten-year-old",
        "There were three. Thirty minutes later they left.",
        "She stared at three guards.",
        "Dawn broke over the alley.",
    ):
        assert has_spelled_clock_time(non_clock) is False, non_clock

    # ReDoS linear-time guard
    adversarial = ("three " + "a" * 5000 + " ") * 12
    t0 = time.monotonic()
    assert has_spelled_clock_time(adversarial) is False
    assert (time.monotonic() - t0) < 0.1


@pytest.mark.asyncio
async def test_touches_schedule_bypasses_keyword_prefilter_except_end_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.engine.clerk.stage4_movement_gossip import _extract_auto_appointments_from_dialogue

    locs = [_loc("hub", "Hub", is_start=True), _loc("library", "The Great Library")]
    edges = [_edge("e1", "hub", "library"), _edge("e2", "library", "hub")]
    lilly = CharacterRecord(
        id="c_lilly",
        owner_id="u1",
        world_id="w1",
        name="Lilly Shepherd",
        tagline="Student",
        core_persona="Student",
        core_drive="Learn",
        core_fear="Failing",
        baseline_psyche=BaselinePsyche(
            core_drive="Learn",
            core_fear="Failing",
            default_want="Study",
            default_plan="Read",
        ),
        voice_lines=["See you then."],
        created_at="2026-01-01T00:00:00Z",
    )

    class _AddLLM:
        def __init__(self) -> None:
            self.calls = 0

        async def complete_structured(self, *args: Any, **kwargs: Any) -> Any:
            self.calls += 1
            return AppointmentExtractionResult(
                operations=[
                    AppointmentExtractionOp(
                        op="add",
                        explicitly_agreed=True,
                        unit_kind="character",
                        unit_id="c_lilly",
                        scheduled_arrival_at="2024-09-02 15:30",
                        location_id="library",
                        label="Meet at library",
                        meeting_with=["player"],
                    )
                ]
            )

    llm = _AddLLM()
    res_true = await extract_and_apply_dialogue_appointments(
        world_timestamp="2024-09-02 12:45",
        user_message="Sounds good, see you then at the library.",
        turn_prose="Lilly nods.",
        edges=edges,
        allowed_locations=locs,
        co_present_characters=[lilly],
        character_states={"c_lilly": _snap("c_lilly", "hub", None)},
        co_present_npc_parties=[],
        player_location_id="hub",
        llm_client_override=llm,
        touches_schedule=True,
    )
    assert res_true.source == "llm"
    assert llm.calls == 1
    assert res_true.updated_char_plans["c_lilly"] is not None
    assert len(res_true.updated_char_plans["c_lilly"].appointments) == 1

    # end_only=True must NOT bypass should_run_appointment_end_check even when touches_schedule=True
    ongoing = AppointmentEntry(
        id="a_now",
        scheduled_arrival_at="2024-09-02 12:40",
        location_id="hub",
        status="ongoing",
        arrived_at="2024-09-02 12:40",
        started_at="2024-09-02 12:40",
    )
    res_end_only = await extract_and_apply_dialogue_appointments(
        world_timestamp="2024-09-02 12:45",
        user_message="Sounds good, see you then at the library.",
        turn_prose="Lilly nods.",
        edges=edges,
        allowed_locations=locs,
        co_present_characters=[lilly],
        character_states={
            "c_lilly": _snap("c_lilly", "hub", MovementPlan(mode="routine", appointments=[ongoing]))
        },
        co_present_npc_parties=[],
        player_location_id="hub",
        llm_client_override=llm,
        end_only=True,
        touches_schedule=True,
    )
    assert res_end_only.source == "skipped_prefilter"
    assert llm.calls == 1

    # Stage 4B forwards pre_turn.touches_schedule into extractor kwargs
    captured_kwargs: list[dict[str, Any]] = []

    async def _fake_extract(**kwargs: Any):
        captured_kwargs.append(kwargs)
        from app.engine.appointment_extractor import AppointmentExtractionApplyResult

        return AppointmentExtractionApplyResult(source="skipped_prefilter")

    monkeypatch.setattr(
        "app.engine.clerk.stage4_movement_gossip.resolve_appointment_extractor_fn",
        lambda: _fake_extract,
    )

    class _MinRepo:
        pass

    turn_obj = SimpleNamespace(
        id="t_sched",
        campaign_id="camp1",
        parent_turn_id="t0",
        depth_index=1,
        actor_id="c_lilly",
        user_message="Sounds good, see you then.",
        raw_prose="Lilly nods.",
        pre_turn=PreTurnAnalysis(touches_schedule=True),
        world_snapshot=WorldStateSnapshot(
            turn_id="t_sched",
            active_location_id="hub",
            world_timestamp="2024-09-02 12:45",
            visited_location_ids=["hub", "library"],
            parties=[],
        ),
        character_states={"c_lilly": _snap("c_lilly", "hub", None, turn_id="t_sched")},
        created_at="2026-01-01T00:00:00Z",
    )
    ctx = ClerkTurnContext(
        repo=_MinRepo(),  # type: ignore[arg-type]
        campaign_id="camp1",
        world_id="w1",
        character=lilly,
        completed_turn=turn_obj,  # type: ignore[arg-type]
        active_location=locs[0],
        neighbors=[],
        present_characters=[lilly],
        all_participants=[lilly],
    )
    ctx.world_rec = SimpleNamespace(id="w1", locations=locs, edges=edges)  # type: ignore[assignment]
    ctx.scene_characters = [lilly]
    ctx.known_participants = [lilly]
    ctx.updated_world_snapshot = turn_obj.world_snapshot.model_copy(deep=True)
    ctx.new_location_id = "hub"
    ctx.current_timestamp = "2024-09-02 12:43"
    ctx.new_timestamp = "2024-09-02 12:45"
    ctx.auto_extract_appointments_enabled = True
    ctx.is_narrator_turn = False

    await _extract_auto_appointments_from_dialogue(ctx, [])
    assert len(captured_kwargs) == 1
    assert captured_kwargs[0]["touches_schedule"] is True
