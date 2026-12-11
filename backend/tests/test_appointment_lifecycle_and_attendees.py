"""Phase 1–7 tests for appointment attendees, lifecycle statuses, mirroring, CARE, and cues."""

from __future__ import annotations

from datetime import datetime

import pytest

from app.engine.movement import (
    build_movement_plan,
    reroute_movement_plan_after_relocation,
)
from app.engine.movement.advancement import advance_movement_plan
from app.engine.movement.appointment_lifecycle import reconcile_appointment_lifecycles
from app.engine.movement.appointment_trace import (
    TraceSink,
    build_constant_trace,
    build_player_trace,
    co_located_intervals,
    first_presence_at,
    is_co_located_at,
    location_at,
    segment_at,
)
from app.engine.movement.masking import (
    mask_movement_events_for_player,
    mask_movement_plan_for_player,
)
from app.engine.movement.orchestration import advance_all_offscreen_movements_with_appointments
from app.engine.movement.routine_advancement import advance_routine_movement_plan
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import (
    DEFAULT_APPOINTMENT_GRACE_MINUTES,
    MIN_APPOINTMENT_LINGER_MINUTES,
    AppointmentAttendee,
    AppointmentEntry,
    MovementEvent,
    MovementPlan,
    RouteStop,
    RoutineEntry,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    pause_plan_in_party,
    validate_appointment_windows_no_overlap,
    validate_meeting_with_targets,
)
from app.schemas.world import LocationEdge, LocationNode


def _loc(lid: str, name: str) -> LocationNode:
    return LocationNode(id=lid, world_id="w1", name=name, summary="", description="")


def _snap(cid: str, loc: str, plan: MovementPlan | None = None) -> CharacterStateSnapshot:
    return CharacterStateSnapshot(
        character_id=cid,
        turn_id="t1",
        current_location_id=loc,
        mood_label="neutral",
        active_want="",
        active_plan="",
        movement_plan=plan,
    )


def _edge(eid: str, src: str, dst: str, distance: float = 700.0) -> LocationEdge:
    return LocationEdge(
        id=eid,
        world_id="w1",
        from_location_id=src,
        to_location_id=dst,
        direction_label="Go",
        distance_meters=distance,
        speed_modifier=1.0,
    )


def test_phase1_legacy_clamp_attendees_and_defaults() -> None:
    assert DEFAULT_APPOINTMENT_GRACE_MINUTES == 30
    assert MIN_APPOINTMENT_LINGER_MINUTES == 15

    # Legacy v0.91.0 payload with linger=0 and grace=60 must load cleanly without ValidationError
    legacy_plan = MovementPlan.model_validate(
        {
            "mode": "routine",
            "appointments": [
                {
                    "id": "appt_old_zero",
                    "scheduled_arrival_at": "2084-06-15 10:00",
                    "location_id": "plaza",
                    "linger_minutes": 0,
                    "grace_minutes": 60,
                },
                {
                    "id": "appt_old_short",
                    "scheduled_arrival_at": "2084-06-15 14:00",
                    "location_id": "hub",
                    "linger_minutes": 20,
                },
            ],
        }
    )
    a0, a1 = legacy_plan.appointments
    assert a0.linger_minutes == 15
    assert a0.grace_minutes == 15
    assert a0.status == "pending"
    assert a0.meeting_with == []
    assert a1.linger_minutes == 20
    assert a1.grace_minutes == 20

    # Attendee normalization: player forces id='user', parties keep fallback_member_ids, duplicates deduped
    appt = AppointmentEntry(
        id="appt_att",
        scheduled_arrival_at="2084-06-15 18:00",
        location_id="plaza",
        meeting_with=[
            AppointmentAttendee(kind="player", id="ignored_name", fallback_member_ids=["x"]),
            AppointmentAttendee(kind="player", id="user"),
            AppointmentAttendee(kind="character", id=" char_bob "),
            AppointmentAttendee(kind="character", id="char_bob"),
            AppointmentAttendee(
                kind="party",
                id="party_crew",
                fallback_member_ids=["char_a", "user", "char_a"],
            ),
        ],
    )
    assert [(att.kind, att.id, att.fallback_member_ids) for att in appt.meeting_with] == [
        ("player", "user", []),
        ("character", "char_bob", []),
        ("party", "party_crew", ["char_a", "user"]),
    ]


def test_phase1_overlap_and_target_validation() -> None:
    a1 = AppointmentEntry(
        id="a1",
        scheduled_arrival_at="2084-06-15 12:00",
        location_id="hub",
        linger_minutes=30,
    )  # window [11:45, 12:30)
    a2_touching = AppointmentEntry(
        id="a2",
        scheduled_arrival_at="2084-06-15 12:45",
        location_id="plaza",
        linger_minutes=30,
    )  # window [12:30, 13:15) -> touching boundary is valid
    validate_appointment_windows_no_overlap([a1, a2_touching])

    a2_overlap = AppointmentEntry(
        id="a2_ov",
        scheduled_arrival_at="2084-06-15 12:30",
        location_id="plaza",
        linger_minutes=30,
    )  # window [12:15, 13:00) overlaps [11:45, 12:30)
    with pytest.raises(ValueError, match="overlaps"):
        validate_appointment_windows_no_overlap([a1, a2_overlap])

    # Ending entry (end_requested_at set) is ignored by overlap check
    a1_ending = a1.model_copy(
        update={
            "status": "ongoing",
            "started_at": "2084-06-15 12:00",
            "end_requested_at": "2084-06-15 12:05",
            "end_request_reason": "manual_end",
        }
    )
    validate_appointment_windows_no_overlap([a1_ending, a2_overlap])

    # Self-reference and unknown target rejection
    self_appt = AppointmentEntry(
        id="a_self",
        scheduled_arrival_at="2084-06-15 15:00",
        location_id="hub",
        meeting_with=[AppointmentAttendee(kind="character", id="char_owner")],
    )
    with pytest.raises(ValueError, match="own character"):
        validate_meeting_with_targets(
            [self_appt],
            owner_kind="solo",
            owner_id="char_owner",
            valid_character_ids={"char_owner", "char_bob"},
            valid_party_ids=set(),
        )
    unknown_party_appt = AppointmentEntry(
        id="a_unk",
        scheduled_arrival_at="2084-06-15 15:00",
        location_id="hub",
        meeting_with=[AppointmentAttendee(kind="party", id="party_missing")],
    )
    with pytest.raises(ValueError, match="Unknown attendee party"):
        validate_meeting_with_targets(
            [unknown_party_appt],
            owner_kind="solo",
            owner_id="char_owner",
            valid_character_ids={"char_owner"},
            valid_party_ids={"party_real"},
        )


def test_phase1_ongoing_route_and_party_pause_preservation() -> None:
    ongoing = AppointmentEntry(
        id="appt_live",
        scheduled_arrival_at="2084-06-15 12:00",
        location_id="hub",
        status="ongoing",
        started_at="2084-06-15 12:00",
        attended_ids=["player"],
        meeting_with=[AppointmentAttendee(kind="player", id="user")],
    )
    pending = AppointmentEntry(
        id="appt_wait",
        scheduled_arrival_at="2084-06-15 18:00",
        location_id="plaza",
        status="pending",
    )

    # MovementPlan with route_stops keeps active_appointment_id & route_suspended_by_appointment_id for ongoing*
    plan = MovementPlan(
        mode="manual",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=10)],
        appointments=[ongoing],
        active_appointment_id="appt_live",
        route_suspended_by_appointment_id="appt_live",
        status="dwelling",
    )
    assert plan.active_appointment_id == "appt_live"
    assert plan.route_suspended_by_appointment_id == "appt_live"

    # Pending appointment pointers under a Route are still cleared
    pending_plan = MovementPlan(
        mode="manual",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=10)],
        appointments=[pending],
        active_appointment_id="appt_wait",
        route_suspended_by_appointment_id="appt_wait",
    )
    assert pending_plan.active_appointment_id is None
    assert pending_plan.route_suspended_by_appointment_id is None

    # pause_plan_in_party preserves ongoing* active_appointment_id, route_suspended_by_appointment_id, and runtime fields
    paused = pause_plan_in_party(plan, "paused_in_player_party")
    assert paused is not None
    assert paused.status == "paused_in_player_party"
    assert paused.active_appointment_id == "appt_live"
    assert paused.route_suspended_by_appointment_id == "appt_live"
    assert paused.appointments[0].status == "ongoing"
    assert paused.appointments[0].started_at == "2084-06-15 12:00"

    # build_movement_plan and reroute_movement_plan_after_relocation preserve ongoing + suspended Route
    edges = [_edge("e1", "hub", "plaza"), _edge("e2", "plaza", "hub")]
    built = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=10)],
        routine_entries=[RoutineEntry(target_time="08:00", location_id="hub")],
        appointments=[ongoing],
        active_appointment_id="appt_live",
        route_suspended_by_appointment_id="appt_live",
        edges=edges,
        valid_location_ids={"hub", "plaza"},
        player_location_id="other",
        world_timestamp="2084-06-15 12:05",
    )
    assert built.active_appointment_id == "appt_live"
    assert built.route_suspended_by_appointment_id == "appt_live"

    rerouted = reroute_movement_plan_after_relocation(
        built,
        "plaza",
        edges,
        valid_location_ids={"hub", "plaza"},
        player_location_id="other",
        force_resume=True,
        world_timestamp="2084-06-15 12:08",
    )
    assert rerouted is not None
    assert rerouted.status == "dwelling"
    assert rerouted.active_appointment_id == "appt_live"
    assert rerouted.route_suspended_by_appointment_id == "appt_live"


def test_phase2_trace_interval_and_co_location_math() -> None:
    t0 = datetime(2084, 6, 15, 10, 0)
    t1 = datetime(2084, 6, 15, 10, 10)
    t2 = datetime(2084, 6, 15, 10, 20)
    t3 = datetime(2084, 6, 15, 10, 30)

    sink_a = TraceSink(travel_group="party:p1")
    sink_a.record("hub", t0, t1)
    sink_a.record(None, t1, t2)
    sink_a.record("plaza", t2, t3)

    sink_b = TraceSink(travel_group="party:p1")
    sink_b.record("bar", t0, t1)
    sink_b.record(None, t1, t2)
    sink_b.record("plaza", t2, t3)

    assert location_at(sink_a.segments, datetime(2084, 6, 15, 10, 5)) == "hub"
    assert location_at(sink_a.segments, datetime(2084, 6, 15, 10, 15)) is None
    assert location_at(sink_a.segments, datetime(2084, 6, 15, 10, 25)) == "plaza"

    # Shared travel_group counts as co-located during transit [10:10, 10:20] and at plaza [10:20, 10:30]
    spans = co_located_intervals(sink_a.segments, sink_b.segments, t0, t3)
    assert spans == [(t1, t3)]

    # Different travel_group transit is NOT co-located
    player_trace = build_player_trace("bar", "plaza", t0, t2)
    assert is_co_located_at(
        segment_at(sink_a.segments, datetime(2084, 6, 15, 10, 15)),
        segment_at(player_trace, datetime(2084, 6, 15, 10, 15)),
    ) is False

    assert first_presence_at(sink_a.segments, "plaza", t0, t3) == t2
    assert first_presence_at(sink_a.segments, "plaza", t0, datetime(2084, 6, 15, 10, 19)) is None


def test_phase2_pass1_hold_semantics_and_route_suspension() -> None:
    edges = [_edge("e1", "hub", "plaza", distance=700.0), _edge("e2", "plaza", "bar", distance=700.0)]
    # 700m at 70 m/min = 10 min leg duration

    # 1. Pending arrival holds in place without removing entry or emitting completion under defer_lifecycle_to_pass2=True
    pending_appt = AppointmentEntry(
        id="appt_p",
        scheduled_arrival_at="2084-06-15 10:15",
        location_id="plaza",
        linger_minutes=30,
        grace_minutes=30,
    )
    routine_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="10:30", location_id="bar")],
        appointments=[pending_appt],
        status="dwelling",
    )
    sink_r = TraceSink(travel_group="solo:c1")
    loc, next_plan, evs = advance_routine_movement_plan(
        unit_kind="solo",
        unit_id="c1",
        unit_name="Mira",
        party_id=None,
        character_id="c1",
        current_location_id="hub",
        plan=routine_plan,
        edges=edges,
        valid_location_ids={"hub", "plaza", "bar"},
        location_names={"hub": "Hub", "plaza": "Plaza", "bar": "Bar"},
        elapsed_minutes=60.0,
        start_player_location_id=None,
        new_player_location_id=None,
        prev_world_timestamp="2084-06-15 10:00",
        new_world_timestamp="2084-06-15 11:00",
        trace_sink=sink_r,
        defer_lifecycle_to_pass2=True,
    )
    assert loc == "bar"  # Held until 10:45 end_at without premature removal, then walked 10m to Bar (arrived 10:55)
    assert next_plan is not None
    assert len(next_plan.appointments) == 1
    assert next_plan.appointments[0].arrived_at == "2084-06-15 10:15"
    assert not any(ev.kind == "appointment_completed" for ev in evs)
    # Trace recorded wait/transit/plaza-hold/post-hold-transit/bar
    assert location_at(sink_r.segments, datetime(2084, 6, 15, 10, 10)) is None
    assert location_at(sink_r.segments, datetime(2084, 6, 15, 10, 20)) == "plaza"
    assert location_at(sink_r.segments, datetime(2084, 6, 15, 10, 50)) is None

    # 2. Ongoing appointment holds unit at current location even away from appt venue, skipping end_requested_at entries
    ongoing_away = AppointmentEntry(
        id="appt_ong",
        scheduled_arrival_at="2084-06-15 12:00",
        location_id="plaza",
        status="ongoing",
        started_at="2084-06-15 12:00",
        linger_minutes=30,
    )
    ending_appt = AppointmentEntry(
        id="appt_end",
        scheduled_arrival_at="2084-06-15 12:00",
        location_id="plaza",
        status="ongoing",
        started_at="2084-06-15 12:00",
        end_requested_at="2084-06-15 12:05",
        end_request_reason="manual_end",
        linger_minutes=30,
    )
    sink_o = TraceSink()
    loc_o, _, _ = advance_routine_movement_plan(
        unit_kind="solo",
        unit_id="c1",
        unit_name="Mira",
        party_id=None,
        character_id="c1",
        current_location_id="hub",
        plan=MovementPlan(
            mode="routine",
            routine_entries=[RoutineEntry(target_time="12:05", location_id="bar")],
            appointments=[ongoing_away],
        ),
        edges=edges,
        valid_location_ids={"hub", "plaza", "bar"},
        location_names={"hub": "Hub", "plaza": "Plaza", "bar": "Bar"},
        elapsed_minutes=15.0,
        start_player_location_id=None,
        new_player_location_id=None,
        prev_world_timestamp="2084-06-15 12:05",
        new_world_timestamp="2084-06-15 12:20",
        trace_sink=sink_o,
        defer_lifecycle_to_pass2=True,
    )
    assert loc_o == "hub"
    assert location_at(sink_o.segments, datetime(2084, 6, 15, 12, 15)) == "hub"

    loc_e, _, _ = advance_routine_movement_plan(
        unit_kind="solo",
        unit_id="c1",
        unit_name="Mira",
        party_id=None,
        character_id="c1",
        current_location_id="hub",
        plan=MovementPlan(
            mode="routine",
            routine_entries=[RoutineEntry(target_time="12:15", location_id="plaza")],
            appointments=[ending_appt],
        ),
        edges=edges,
        valid_location_ids={"hub", "plaza", "bar"},
        location_names={"hub": "Hub", "plaza": "Plaza", "bar": "Bar"},
        elapsed_minutes=20.0,
        start_player_location_id=None,
        new_player_location_id=None,
        prev_world_timestamp="2084-06-15 12:00",
        new_world_timestamp="2084-06-15 12:20",
        defer_lifecycle_to_pass2=True,
    )
    assert loc_e == "plaza"

    # 3. Suspended Route holds in place until end_at then runs remaining tail
    susp_plan = MovementPlan(
        mode="manual",
        target_location_ids=["plaza"],
        route_stops=[RouteStop(location_id="plaza", linger_minutes=10)],
        appointments=[ongoing_away],
        route_suspended_by_appointment_id="appt_ong",
        status="dwelling",
    )
    sink_s = TraceSink()
    loc_s1, plan_s1, _ = advance_movement_plan(
        unit_kind="party",
        unit_id="p1",
        unit_name="Crew",
        party_id="p1",
        character_id=None,
        current_location_id="hub",
        plan=susp_plan,
        edges=edges,
        valid_location_ids={"hub", "plaza", "bar"},
        location_names={"hub": "Hub", "plaza": "Plaza", "bar": "Bar"},
        elapsed_minutes=15.0,
        start_player_location_id=None,
        new_player_location_id=None,
        prev_world_timestamp="2084-06-15 12:10",
        new_world_timestamp="2084-06-15 12:25",
        trace_sink=sink_s,
        defer_lifecycle_to_pass2=True,
    )
    assert loc_s1 == "hub"
    assert plan_s1 is not None and plan_s1.route_suspended_by_appointment_id == "appt_ong"

    sink_s2 = TraceSink(travel_group="party:p1")
    loc_s2, _, _ = advance_movement_plan(
        unit_kind="party",
        unit_id="p1",
        unit_name="Crew",
        party_id="p1",
        character_id=None,
        current_location_id="hub",
        plan=susp_plan,
        edges=edges,
        valid_location_ids={"hub", "plaza", "bar"},
        location_names={"hub": "Hub", "plaza": "Plaza", "bar": "Bar"},
        elapsed_minutes=30.0,
        start_player_location_id=None,
        new_player_location_id=None,
        prev_world_timestamp="2084-06-15 12:20",
        new_world_timestamp="2084-06-15 12:50",
        trace_sink=sink_s2,
        defer_lifecycle_to_pass2=True,
    )
    # Held [12:20, 12:30] at hub, then walked 10m to plaza arriving 12:40!
    assert loc_s2 == "plaza"
    assert location_at(sink_s2.segments, datetime(2084, 6, 15, 12, 25)) == "hub"
    assert location_at(sink_s2.segments, datetime(2084, 6, 15, 12, 35)) is None
    assert location_at(sink_s2.segments, datetime(2084, 6, 15, 12, 45)) == "plaza"

    # 4. >48h fast-forward under defer_lifecycle_to_pass2=True stays bounded without fake interpolated segments
    ff_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="08:00", location_id="hub")],
        appointments=[
            AppointmentEntry(
                id="appt_far",
                scheduled_arrival_at="2084-06-20 12:00",
                location_id="plaza",
            )
        ],
    )
    sink_ff = TraceSink()
    loc_ff, _, _ = advance_routine_movement_plan(
        unit_kind="solo",
        unit_id="c1",
        unit_name="Mira",
        party_id=None,
        character_id="c1",
        current_location_id="hub",
        plan=ff_plan,
        edges=edges,
        valid_location_ids={"hub", "plaza"},
        location_names={"hub": "Hub", "plaza": "Plaza"},
        elapsed_minutes=72 * 60.0,
        start_player_location_id=None,
        new_player_location_id=None,
        prev_world_timestamp="2084-06-15 08:00",
        new_world_timestamp="2084-06-18 08:00",
        trace_sink=sink_ff,
        defer_lifecycle_to_pass2=True,
    )
    assert loc_ff == "hub"
    # Fast-forward skipped intermediate days directly; segments stay minimal rather than per-day spam
    assert len(sink_ff.segments) <= 3


def test_phase3_co_arrival_order_invariance_stood_up_and_partial_promotion() -> None:
    locs = [_loc("inn", "Inn"), _loc("hub", "Hub"), _loc("plaza", "Plaza"), _loc("bar", "Bar")]
    edges = [
        _edge("e1", "hub", "plaza", 700), _edge("e2", "plaza", "hub", 700),
        _edge("e3", "plaza", "bar", 700), _edge("e4", "bar", "plaza", 700),
        _edge("e5", "hub", "bar", 700), _edge("e6", "bar", "hub", 700),
    ]
    # Shuffled dict iteration order yields identical ongoing_partial -> promoted -> completed
    appt_c1 = AppointmentEntry(
        id="a1", scheduled_arrival_at="2084-06-15 10:15", location_id="plaza",
        linger_minutes=30, grace_minutes=30,
        meeting_with=[
            AppointmentAttendee(kind="character", id="c2"),
            AppointmentAttendee(kind="character", id="c3"),
        ],
    )
    appt_c2 = AppointmentEntry(
        id="a2", scheduled_arrival_at="2084-06-15 10:15", location_id="plaza",
        linger_minutes=30, grace_minutes=30,
        meeting_with=[AppointmentAttendee(kind="character", id="c1")],
    )
    appt_c3 = AppointmentEntry(
        id="a3", scheduled_arrival_at="2084-06-15 10:30", location_id="plaza",
        linger_minutes=15, grace_minutes=15,
        meeting_with=[AppointmentAttendee(kind="character", id="c1")],
    )
    states_a = {
        "c1": _snap("c1", "hub", MovementPlan(mode="routine", appointments=[appt_c1])),
        "c2": _snap("c2", "bar", MovementPlan(mode="routine", appointments=[appt_c2])),
        "c3": _snap("c3", "bar", MovementPlan(mode="routine", appointments=[appt_c3])),
    }
    states_b = {"c3": states_a["c3"], "c2": states_a["c2"], "c1": states_a["c1"]}
    names = {"c1": "A", "c2": "B", "c3": "C"}

    res_a = advance_all_offscreen_movements_with_appointments(
        parties=[], character_states=states_a, character_names=names,
        edges=edges, locations=locs, start_player_location_id="inn", new_player_location_id="inn",
        elapsed_minutes=50, prev_world_timestamp="2084-06-15 10:00", new_world_timestamp="2084-06-15 10:50",
    )
    res_b = advance_all_offscreen_movements_with_appointments(
        parties=[], character_states=states_b, character_names=names,
        edges=edges, locations=locs, start_player_location_id="inn", new_player_location_id="inn",
        elapsed_minutes=50, prev_world_timestamp="2084-06-15 10:00", new_world_timestamp="2084-06-15 10:50",
    )
    assert res_a.char_plans == res_b.char_plans
    assert any(o.unit_id == "c1" and o.outcome == "completed" and set(o.attended_keys) == {"character:c2", "character:c3"} for o in res_a.appointment_outcomes)
    assert any(ev.kind == "appointment_partial_started" and ev.character_id == "c1" for ev in res_a.events)
    assert any(ev.kind == "appointment_promoted" and ev.character_id == "c1" for ev in res_a.events)

    # Stood up: owner waits at plaza past miss_at without attendee -> missed_stood_up + release replay moves on
    stood_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="10:40", location_id="bar")],
        appointments=[
            AppointmentEntry(
                id="a_stood", scheduled_arrival_at="2084-06-15 10:15", location_id="plaza",
                linger_minutes=45, grace_minutes=15,
                meeting_with=[AppointmentAttendee(kind="character", id="c_absent")],
            )
        ],
    )
    res_stood = advance_all_offscreen_movements_with_appointments(
        parties=[],
        character_states={"c1": _snap("c1", "hub", stood_plan), "c_absent": _snap("c_absent", "hub", None)},
        character_names={"c1": "A", "c_absent": "Ghost"},
        edges=edges, locations=locs, start_player_location_id="inn", new_player_location_id="inn",
        elapsed_minutes=50, prev_world_timestamp="2084-06-15 10:00", new_world_timestamp="2084-06-15 10:50",
    )
    assert res_stood.moved_char_locations.get("c1") == "bar"  # Released at 10:30 miss_at -> walked to Bar by 10:40!
    assert any(o.subtype == "missed_stood_up" and o.no_show_keys == ("character:c_absent",) for o in res_stood.appointment_outcomes)

    # Removed character ignored cleanly; early 14:00 window does NOT start 20:00 appointment
    early_appt = AppointmentEntry(
        id="a_20", scheduled_arrival_at="2084-06-15 20:00", location_id="plaza",
        meeting_with=[AppointmentAttendee(kind="player"), AppointmentAttendee(kind="character", id="deleted_char")],
    )
    res_early = advance_all_offscreen_movements_with_appointments(
        parties=[], character_states={"c1": _snap("c1", "plaza", MovementPlan(mode="routine", appointments=[early_appt]))},
        character_names={"c1": "A"}, edges=edges, locations=locs,
        start_player_location_id="plaza", new_player_location_id="plaza",
        elapsed_minutes=15, prev_world_timestamp="2084-06-15 14:00", new_world_timestamp="2084-06-15 14:15",
        active_character_ids={"c1"},
    )
    assert res_early.appointment_outcomes == []
    assert res_early.char_plans["c1"] is not None
    assert res_early.char_plans["c1"].appointments[0].status == "pending"
    assert res_early.char_plans["c1"].appointments[0].arrived_at is None


def test_phase3_d1_fallback_d4_route_separation_early_window_and_masking() -> None:
    locs = [_loc("hub", "Hub"), _loc("plaza", "Plaza"), _loc("bar", "Bar"), _loc("secret", "Secret")]
    edges = [
        _edge("e1", "hub", "plaza", 700), _edge("e2", "plaza", "bar", 700),
        LocationEdge(id="esec", world_id="w1", from_location_id="hub", to_location_id="secret", direction_label="Hidden", is_secret=True),
    ]
    t0, t1, t2 = datetime(2084, 6, 15, 19, 45), datetime(2084, 6, 15, 20, 0), datetime(2084, 6, 15, 20, 30)

    # 1. D1 disbanded party fallback: present if any fallback member is present
    fb_appt = AppointmentEntry(
        id="a_fb", scheduled_arrival_at="2084-06-15 20:00", location_id="plaza",
        meeting_with=[AppointmentAttendee(kind="party", id="gone_party", fallback_member_ids=["c2", "c3"])],
    )
    p2_fb = reconcile_appointment_lifecycles(
        parties=[], char_plans={"c1": MovementPlan(mode="routine", appointments=[fb_appt])},
        char_locations={"c1": "plaza", "c2": "plaza", "c3": "bar"},
        character_names={"c1": "A", "c2": "B", "c3": "C"},
        unit_traces={("solo", "c1"): build_constant_trace("plaza", t0, t2)},
        player_trace=(), active_character_ids={"c1", "c2", "c3"},
        valid_location_ids={"hub", "plaza", "bar"}, location_names={"plaza": "Plaza"},
        prev_dt=t0, new_dt=t2,
    )
    assert any(o.outcome == "completed" and o.no_show_keys == () for o in p2_fb.outcomes)

    # 2. Moving together via player_follower_char_ids + player never triggers separation; walking alone ends after 15m
    ong = AppointmentEntry(
        id="a_mov", scheduled_arrival_at="2084-06-15 12:00", location_id="plaza",
        linger_minutes=60, status="ongoing", started_at="2084-06-15 12:00",
        attended_ids=["player"], meeting_with=[AppointmentAttendee(kind="player")],
    )
    t_m0, t_m1 = datetime(2084, 6, 15, 12, 10), datetime(2084, 6, 15, 12, 35)
    res_together = advance_all_offscreen_movements_with_appointments(
        parties=[], character_states={"c1": _snap("c1", "plaza", MovementPlan(mode="routine", appointments=[ong]))},
        character_names={"c1": "A"}, edges=edges, locations=locs,
        start_player_location_id="plaza", new_player_location_id="bar",
        elapsed_minutes=25, prev_world_timestamp="2084-06-15 12:10", new_world_timestamp="2084-06-15 12:35",
        player_follower_char_ids={"c1"},
    )
    assert res_together.appointment_outcomes == []

    # Without follower trace, player leaves at 12:10 -> separation ends appointment at 12:25!
    p2_sep = reconcile_appointment_lifecycles(
        parties=[], char_plans={"c1": MovementPlan(mode="routine", appointments=[ong], status="paused_on_scene")},
        char_locations={"c1": "plaza"}, character_names={"c1": "A"},
        unit_traces={("solo", "c1"): build_constant_trace("plaza", t_m0, t_m1, travel_group="solo:c1")},
        player_trace=build_player_trace("plaza", "bar", t_m0, t_m1),
        active_character_ids={"c1"}, valid_location_ids={"plaza", "bar"}, location_names={"plaza": "Plaza"},
        prev_dt=t_m0, new_dt=t_m1,
    )
    assert p2_sep.outcomes and p2_sep.outcomes[0].subtype == "separation"
    assert p2_sep.release_requests and p2_sep.release_requests[0].release_dt == datetime(2084, 6, 15, 12, 25)

    # 3. D4 Route-active owner only evaluates pending start at new_ts, suspending route without wiping stops
    route_appt = AppointmentEntry(
        id="a_rt", scheduled_arrival_at="2084-06-15 10:15", location_id="plaza",
        linger_minutes=45, grace_minutes=30,
        meeting_with=[AppointmentAttendee(kind="character", id="c2")],
    )
    rt_plan = MovementPlan(
        mode="manual",
        target_location_ids=["plaza", "bar"],
        route_stops=[RouteStop(location_id="plaza", linger_minutes=20), RouteStop(location_id="bar", linger_minutes=10)],
        loop=True,
        appointments=[route_appt],
    )
    res_rt = advance_all_offscreen_movements_with_appointments(
        parties=[],
        character_states={"c1": _snap("c1", "hub", rt_plan), "c2": _snap("c2", "plaza", None)},
        character_names={"c1": "A", "c2": "B"}, edges=edges, locations=locs,
        start_player_location_id="bar", new_player_location_id="bar",
        elapsed_minutes=15, prev_world_timestamp="2084-06-15 10:00", new_world_timestamp="2084-06-15 10:15",
    )
    rt_out = res_rt.char_plans["c1"]
    assert rt_out is not None
    assert rt_out.appointments[0].status == "ongoing"
    assert rt_out.route_suspended_by_appointment_id == "a_rt"
    assert len(rt_out.route_stops) == 2

    # 4. Deleted venue + mirrored group end propagation
    grp_a = AppointmentEntry(id="ga", scheduled_arrival_at="2084-06-15 15:00", location_id="plaza", status="ongoing", started_at="2084-06-15 15:00", group_id="apptgrp_1", end_requested_at="2084-06-15 15:05", end_request_reason="manual_end")
    grp_b = AppointmentEntry(id="gb", scheduled_arrival_at="2084-06-15 15:00", location_id="plaza", status="ongoing", started_at="2084-06-15 15:00", group_id="apptgrp_1")
    del_a = AppointmentEntry(id="da", scheduled_arrival_at="2084-06-15 16:00", location_id="no_room")
    p2_grp = reconcile_appointment_lifecycles(
        parties=[],
        char_plans={
            "c1": MovementPlan(mode="routine", appointments=[grp_a]),
            "c2": MovementPlan(mode="routine", appointments=[grp_b, del_a]),
        },
        char_locations={"c1": "plaza", "c2": "plaza"},
        character_names={"c1": "A", "c2": "B"},
        unit_traces={}, player_trace=(), active_character_ids={"c1", "c2"},
        valid_location_ids={"plaza"}, location_names={"plaza": "Plaza"},
        prev_dt=datetime(2084, 6, 15, 15, 0), new_dt=datetime(2084, 6, 15, 15, 10),
    )
    assert any(o.unit_id == "c2" and o.subtype == "manual_end" for o in p2_grp.outcomes)
    assert any(o.unit_id == "c2" and o.subtype == "missed_location_deleted" for o in p2_grp.outcomes)

    # 5. Masking secret appointment attendees + route suspension + 4 new events
    sec_appt = AppointmentEntry(
        id="a_sec", scheduled_arrival_at="2084-06-15 18:00", location_id="secret",
        status="ongoing", started_at="2084-06-15 18:00",
        meeting_with=[AppointmentAttendee(kind="character", id="c2")], attended_ids=["character:c2"],
    )
    sec_plan = MovementPlan(
        mode="manual", target_location_ids=["hub"], route_stops=[RouteStop(location_id="hub", linger_minutes=15)],
        appointments=[sec_appt], active_appointment_id="a_sec", route_suspended_by_appointment_id="a_sec",
    )
    masked_pl = mask_movement_plan_for_player(
        sec_plan, edges=edges, revealed_edge_ids=set(), non_secret_reachable_ids={"hub", "plaza", "bar"},
    )
    assert masked_pl is not None
    assert masked_pl.appointments[0].location_id == SECRET_ROUTINE_LOCATION_SENTINEL
    assert masked_pl.appointments[0].meeting_with == []
    assert masked_pl.appointments[0].meeting_with_hidden is True
    assert masked_pl.route_suspended_by_appointment_id is None

    ev_list = [
        MovementEvent(unit_kind="solo", unit_id="c1", unit_name="A", character_id="c1", kind="appointment_started", from_location_id="secret", to_location_id="secret", note="secret!"),
        MovementEvent(unit_kind="solo", unit_id="c1", unit_name="A", character_id="c1", kind="appointment_promoted", from_location_id="secret", to_location_id="secret", note="secret!"),
    ]
    masked_evs = mask_movement_events_for_player(ev_list, edges=edges, revealed_edge_ids=set(), non_secret_reachable_ids={"hub", "plaza", "bar"})
    assert "secret" not in masked_evs[0].note.lower()
    assert "started a scheduled appointment" in masked_evs[0].note
    assert "attendees arrived" in masked_evs[1].note

    # 6. Post-Pass 2 unpause leaves ongoing* untouched on scene pause mismatch (skip_character_ids path)
    p2_keep = advance_all_offscreen_movements_with_appointments(
        parties=[],
        character_states={
            "c1": _snap(
                "c1",
                "plaza",
                MovementPlan(
                    mode="routine",
                    status="paused_on_scene",
                    routine_entries=[RoutineEntry(target_time="12:00", location_id="hub")],
                    appointments=[ong],
                ),
            )
        },
        character_names={"c1": "A"}, edges=edges, locations=locs,
        start_player_location_id="plaza", new_player_location_id="bar",
        elapsed_minutes=5, prev_world_timestamp="2084-06-15 12:00", new_world_timestamp="2084-06-15 12:05",
        skip_character_ids={"c1"},
    )
    # Ongoing stayed paused_on_scene with active_appointment_id synced (not unpaused/rerouted by apply_post_pass2_unpause)
    assert p2_keep.moved_char_locations == {}
    assert p2_keep.char_plans["c1"] is not None
    assert p2_keep.char_plans["c1"].status == "paused_on_scene"
    assert p2_keep.char_plans["c1"].active_appointment_id == "a_mov"


def test_phase3_mirrored_pending_member_ended_early_does_not_blame_present_attendees() -> None:
    """An absent 3rd group member whose still-pending copy ends early must have empty present_owner_char_ids."""
    a_end = AppointmentEntry(
        id="ga",
        scheduled_arrival_at="2084-06-15 10:00",
        location_id="plaza",
        linger_minutes=45,
        status="ongoing_partial",
        arrived_at="2084-06-15 10:00",
        started_at="2084-06-15 10:00",
        group_id="apptgrp_3way",
        attended_ids=["character:c2"],
        end_requested_at="2084-06-15 10:05",
        end_request_reason="manual_end",
        meeting_with=[
            AppointmentAttendee(kind="character", id="c2"),
            AppointmentAttendee(kind="character", id="c3"),
        ],
    )
    b_partial = a_end.model_copy(
        update={
            "id": "gb",
            "end_requested_at": None,
            "end_request_reason": None,
            "attended_ids": ["character:c1"],
            "meeting_with": [
                AppointmentAttendee(kind="character", id="c1"),
                AppointmentAttendee(kind="character", id="c3"),
            ],
        }
    )
    c_pending_absent = AppointmentEntry(
        id="gc",
        scheduled_arrival_at="2084-06-15 10:00",
        location_id="plaza",
        linger_minutes=45,
        status="pending",
        group_id="apptgrp_3way",
        meeting_with=[
            AppointmentAttendee(kind="character", id="c1"),
            AppointmentAttendee(kind="character", id="c2"),
        ],
    )
    p2 = reconcile_appointment_lifecycles(
        parties=[],
        char_plans={
            "c1": MovementPlan(mode="routine", appointments=[a_end]),
            "c2": MovementPlan(mode="routine", appointments=[b_partial]),
            "c3": MovementPlan(mode="routine", appointments=[c_pending_absent]),
        },
        char_locations={"c1": "plaza", "c2": "plaza", "c3": "hub"},
        character_names={"c1": "A", "c2": "B", "c3": "C"},
        unit_traces={},
        player_trace=(),
        active_character_ids={"c1", "c2", "c3"},
        valid_location_ids={"plaza", "hub"},
        location_names={"plaza": "Plaza", "hub": "Hub"},
        prev_dt=datetime(2084, 6, 15, 10, 0),
        new_dt=datetime(2084, 6, 15, 10, 5),
    )
    by_unit = {o.unit_id: o for o in p2.outcomes}
    assert by_unit["c1"].present_owner_char_ids == ("c1",)
    assert by_unit["c2"].present_owner_char_ids == ("c2",)
    assert by_unit["c3"].outcome == "completed"
    assert by_unit["c3"].subtype == "manual_end"
    assert by_unit["c3"].present_owner_char_ids == ()
