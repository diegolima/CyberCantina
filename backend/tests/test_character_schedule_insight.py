"""Comprehensive tests for Character Schedule Insight (Phase 1, Cognition Tier 1/2, Zone 4 scoping & spoiler safety)."""

from __future__ import annotations

from typing import Any

import pytest

from app.engine.cognition import runner as cognition_runner
from app.engine.context.zone4_ephemeral import build_zone4_ephemeral_tail_frame
from app.engine.mentions import CharacterWhisper, DecomposedUserMessage, MentionTargetScope
from app.engine.parties import (
    cognition_references_schedule,
    render_cognition_party_context,
    render_cognition_schedule_awareness,
    render_zone4_party_and_movement_blocks,
)
from app.engine.phase1_pre import (
    _build_heuristic_llm_output,
    detect_schedule_query_heuristic,
    heuristic_pre_turn_analysis,
    run_phase1_pre_analysis,
)
from app.schemas.character import BaselinePsyche, CharacterRecord, CognitionBlock
from app.schemas.party import (
    AppointmentEntry,
    MovementPlan,
    PartyActionSpec,
    PartyRecord,
    RoutineEntry,
    RouteStop,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    USER_PARTY_MEMBER_ID,
)
from app.schemas.turn import (
    CharacterStateSnapshot,
    PreTurnAnalysis,
    PreTurnLLMOutput,
    PreTurnWithRoutingLLMOutput,
    WorldStateSnapshot,
)
from app.schemas.world import LocationEdge, LocationNode, WorldGlobalRules, WorldRecord


def _char(cid: str, name: str) -> CharacterRecord:
    return CharacterRecord(
        id=cid,
        owner_id="u1",
        world_id="w1",
        name=name,
        tagline="Scout",
        core_persona="Practical and observant.",
        baseline_psyche=BaselinePsyche(
            core_drive="Keep watch",
            core_fear="Exposure",
            default_want="Observe",
            default_plan="- Stay alert",
        ),
        created_at="2094-11-14T14:00:00Z",
    )


def _snap(cid: str, loc_id: str, plan: MovementPlan | None = None) -> CharacterStateSnapshot:
    return CharacterStateSnapshot(
        turn_id="t0",
        character_id=cid,
        current_location_id=loc_id,
        mood_label="Steady",
        active_want="Wait",
        active_plan="- Stand by",
        movement_plan=plan,
    )


def _loc(lid: str, name: str, *, is_start: bool = False) -> LocationNode:
    return LocationNode(
        id=lid,
        world_id="w1",
        name=name,
        summary="Room",
        description="A room.",
        is_starting_location=is_start,
    )


def _world(locs: list[LocationNode], edges: list[LocationEdge] | None = None) -> WorldRecord:
    return WorldRecord(
        id="w1",
        owner_id="u1",
        name="Test World",
        global_rules=WorldGlobalRules(
            genre="Cyberpunk",
            tone="Gritty",
            setting_overview="Neon docks.",
            tech_or_magic_rules="Cyberware.",
            starting_timestamp="2094-11-14 14:00",
        ),
        locations=locs,
        edges=edges or [],
        created_at="2094-11-14T14:00:00Z",
    )


def test_phase1_touches_schedule_schema_required_and_heuristic_fallback() -> None:
    for cls in (PreTurnLLMOutput, PreTurnWithRoutingLLMOutput):
        req = set(cls.model_json_schema().get("required") or [])
        assert "touches_schedule" in req

    assert detect_schedule_query_heuristic("What are your plans later tonight?") is True
    assert detect_schedule_query_heuristic("Are you free around 18:30 on Mondays?") is True
    assert detect_schedule_query_heuristic("Where can I find you tomorrow?") is True
    assert detect_schedule_query_heuristic("three-thirty today at the library then") is True
    assert detect_schedule_query_heuristic("half past seven") is True
    assert detect_schedule_query_heuristic("eight pm") is True
    assert detect_schedule_query_heuristic("He draws his pistol and aims at the door.") is False
    assert detect_schedule_query_heuristic("Meet my gaze and tell me the truth.") is False
    assert detect_schedule_query_heuristic("two fifteen-minute breaks") is False
    assert detect_schedule_query_heuristic("There were three. Thirty seconds later.") is False

    loc = _loc("hub", "Station Hub", is_start=True)
    kira = _char("kira", "Kira")
    raw = _build_heuristic_llm_output(
        user_message="What is your routine tomorrow?",
        active_location=loc,
        neighbors=[],
        known_entities=[],
        present_characters=[kira],
    )
    assert raw.touches_schedule is True

    pre = heuristic_pre_turn_analysis(
        user_message="What is your routine tomorrow?",
        active_location=loc,
        neighbors=[],
        known_entities=[],
        present_characters=[kira],
    )
    assert pre.touches_schedule is True

    pre_idle = heuristic_pre_turn_analysis(
        user_message="Pass me the wrench.",
        active_location=loc,
        neighbors=[],
        known_entities=[],
        present_characters=[kira],
    )
    assert pre_idle.touches_schedule is False


def test_cognition_membership_combinations_and_zero_tokens_when_no_plan() -> None:
    loc_names = {"hub": "Station Hub", "market": "Market Square", "docks": "Outer Docks"}
    reachable = {"hub", "market", "docks"}
    pre_idle = PreTurnAnalysis(spatial_intent="stay", touches_schedule=False)
    pre_sched = PreTurnAnalysis(spatial_intent="stay", touches_schedule=True)

    # 1. No plan -> 0 tokens emitted for schedule awareness
    no_plan_cog = render_cognition_party_context(
        character_id="kira",
        character_name="Kira",
        active_parties=[],
        active_location_id="hub",
        pre_turn=pre_idle,
        character_name_map={"kira": "Kira"},
        character_state=_snap("kira", "hub", None),
        world_timestamp="2094-11-14 14:00",  # Sunday
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
    )
    assert "<schedule_awareness" not in no_plan_cog

    # 2. Solo NPC: Tier 1 shows current stop + next horizon, zero "party" language
    solo_plan = MovementPlan(
        mode="routine",
        routine_entries=[
            RoutineEntry(target_time="09:00", location_id="market", label="Morning Shift"),
            RoutineEntry(target_time="18:00", location_id="docks", label="Cargo Check"),
        ],
        appointments=[
            AppointmentEntry(
                id="ap1",
                scheduled_arrival_at="2094-11-14 20:00",
                location_id="docks",
                label="Meet Broker",
            )
        ],
    )
    solo_t1 = render_cognition_party_context(
        character_id="kira",
        character_name="Kira",
        active_parties=[],
        active_location_id="market",
        pre_turn=pre_idle,
        character_name_map={"kira": "Kira"},
        character_state=_snap("kira", "market", solo_plan),
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
    )
    assert "<schedule_awareness>" in solo_t1
    assert "<routine_schedule>" not in solo_t1  # outside 30m window
    aw_block = solo_t1.split("<schedule_awareness>")[1].split("</schedule_awareness>")[0]
    assert "Current slot: Morning Shift at Market Square (since 09:00)" in aw_block
    assert "Today 20:00" in aw_block
    assert "Routine Today 18:00: Cargo Check at Outer Docks" in aw_block
    assert "at Cargo Check at" not in aw_block
    assert "party" not in aw_block.lower()

    # 3. Player-party companion: paused personal routine + appointments
    player_party = PartyRecord(
        id="p_user",
        name="Your Party",
        member_ids=[USER_PARTY_MEMBER_ID, "kira"],
        leader_id=USER_PARTY_MEMBER_ID,
        location_id="hub",
    )
    paused_plan = solo_plan.model_copy(update={"status": "paused_in_player_party"})
    comp_t1 = render_cognition_party_context(
        character_id="kira",
        character_name="Kira",
        active_parties=[player_party],
        active_location_id="hub",
        pre_turn=pre_idle,
        character_name_map={"kira": "Kira"},
        character_state=_snap("kira", "hub", paused_plan),
        persona_name="Vex",
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
    )
    assert "Paused while traveling with Vex" in comp_t1
    assert "Meet Broker at Outer Docks" in comp_t1

    # 4. NPC-party member: Tier 1 shows active Group only; Tier 2 adds paused personal schedule
    group_plan = MovementPlan(
        mode="manual",
        route_stops=[RouteStop(location_id="docks", label="Sweep Pier", linger_minutes=15)],
        status="moving",
    )
    npc_party = PartyRecord(
        id="p_npc",
        name="Night Watch",
        member_ids=["kira", "joren"],
        leader_id="kira",
        location_id="hub",
        movement_plan=group_plan,
    )
    personal_paused = MovementPlan(
        mode="routine",
        status="paused_in_npc_party",
        routine_entries=[RoutineEntry(target_time="22:00", location_id="hub", label="Bunk Rest")],
    )
    npc_t1 = render_cognition_schedule_awareness(
        character_id="kira",
        char_party=npc_party,
        character_state=_snap("kira", "hub", personal_paused),
        active_location_id="hub",
        player_label="Vex",
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
        expanded=False,
    )
    assert npc_t1 is not None
    assert "Group 'Night Watch' Schedule" in npc_t1
    assert "Bunk Rest" not in npc_t1

    npc_t2 = render_cognition_schedule_awareness(
        character_id="kira",
        char_party=npc_party,
        character_state=_snap("kira", "hub", personal_paused),
        active_location_id="hub",
        player_label="Vex",
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
        expanded=True,
    )
    assert npc_t2 is not None
    assert '<schedule_awareness tier="expanded">' in npc_t2
    assert "Group 'Night Watch' Schedule" in npc_t2
    assert "Paused while traveling with group" in npc_t2
    assert "Bunk Rest at Station Hub" in npc_t2

    # Verify Tier 2 also triggers automatically on party invite in Cognition
    invite_pre = PreTurnAnalysis(
        spatial_intent="stay",
        touches_schedule=False,
        party_action=PartyActionSpec(kind="invite", target_character_ids=["kira"]),
    )
    invite_cog = render_cognition_party_context(
        character_id="kira",
        character_name="Kira",
        active_parties=[],
        active_location_id="hub",
        pre_turn=invite_pre,
        character_name_map={"kira": "Kira"},
        character_state=_snap("kira", "hub", solo_plan),
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
    )
    assert '<schedule_awareness tier="expanded">' in invite_cog

    # Normal touches_schedule triggers Tier 2 as well
    sched_cog = render_cognition_party_context(
        character_id="kira",
        character_name="Kira",
        active_parties=[],
        active_location_id="hub",
        pre_turn=pre_sched,
        character_name_map={"kira": "Kira"},
        character_state=_snap("kira", "hub", solo_plan),
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
    )
    assert '<schedule_awareness tier="expanded">' in sched_cog


def test_edge_states_custom_calendar_and_tier2_bounds() -> None:
    loc_names = {f"loc_{i}": f"Sector {i}" for i in range(70)}
    reachable = set(loc_names.keys())

    # Completed non-looping one-shot route -> suppressed (no phantom pending route)
    done_route = MovementPlan(
        mode="manual",
        route_stops=[RouteStop(location_id="loc_1", label="Done")],
        target_index=0,
        status="arrived",
    )
    assert (
        render_cognition_schedule_awareness(
            character_id="kira",
            char_party=None,
            character_state=_snap("kira", "loc_1", done_route),
            active_location_id="loc_1",
            player_label="Player",
            world_timestamp="2094-11-14 14:00",
            location_names=loc_names,
            non_secret_reachable_location_ids=reachable,
            expanded=False,
        )
        is None
    )

    # Custom non-Gregorian calendar: Mode 1 route_stops still render cleanly; Mode 2 alone skips safely
    custom_route = MovementPlan(
        mode="manual",
        route_stops=[RouteStop(location_id="loc_1", label="North Gate"), RouteStop(location_id="loc_2")],
        loop=True,
        in_transit=True,
    )
    custom_out = render_cognition_schedule_awareness(
        character_id="kira",
        char_party=None,
        character_state=_snap("kira", "loc_0", custom_route),
        active_location_id="loc_0",
        player_label="Player",
        world_timestamp="Cycle 42, Red Moon",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
        expanded=False,
    )
    assert custom_out is not None
    assert "North Gate at Sector 1 (+1 more), patrol loop" in custom_out
    assert "in transit" in custom_out

    # Appointments edge states: lingering, overdue, and stale expired (> miss_dt)
    appt_plan = MovementPlan(
        mode="routine",
        appointments=[
            # Stale expired (10:00 + 30m grace = 10:30 < 14:00)
            AppointmentEntry(
                id="a_stale",
                scheduled_arrival_at="2094-11-14 10:00",
                grace_minutes=30,
                location_id="loc_1",
                label="Old Briefing",
            ),
            # Lingering active (arrived 13:45, linger 30m -> until 14:15)
            AppointmentEntry(
                id="a_linger",
                scheduled_arrival_at="2094-11-14 13:40",
                linger_minutes=30,
                arrived_at="2094-11-14 13:45",
                location_id="loc_2",
                label="Lunch Debrief",
            ),
            # Overdue within grace (13:50 + 60m = 14:50 >= 14:00)
            AppointmentEntry(
                id="a_overdue",
                scheduled_arrival_at="2094-11-14 13:50",
                linger_minutes=60,
                grace_minutes=60,
                location_id="loc_3",
                label="Hand-off",
            ),
        ],
    )
    appt_out = render_cognition_schedule_awareness(
        character_id="kira",
        char_party=None,
        character_state=_snap("kira", "loc_2", appt_plan),
        active_location_id="loc_2",
        player_label="Player",
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
        expanded=True,
    )
    assert appt_out is not None
    assert "Old Briefing" not in appt_out
    assert "Current Appointment: Lunch Debrief at Sector 2 (until 14:15)" in appt_out
    assert "Hand-off at Sector 3 (overdue)" in appt_out

    # Huge plan capping + weekday compression (48 routine entries / 24 appointments / 64 route stops)
    big_routine = (
        [
            RoutineEntry(
                target_time=f"{h // 2:02d}:{(h % 2) * 30:02d}",
                location_id=f"loc_{h % 10}",
                days_of_week=[0, 1, 2, 3, 4],
            )
            for h in range(16)
        ]
        + [
            RoutineEntry(
                target_time=f"{8 + h // 2:02d}:{(h % 2) * 30:02d}",
                location_id=f"loc_{10 + h}",
                days_of_week=[h % 6],
            )
            for h in range(24)
        ]
        + [
            RoutineEntry(
                target_time=f"{20 + h // 2:02d}:{(h % 2) * 30:02d}",
                location_id=f"loc_{40 + h}",
                days_of_week=[6],
            )
            for h in range(8)
        ]
    )
    assert len(big_routine) == 48
    big_appts = [
        AppointmentEntry(
            id=f"ap_{i}",
            scheduled_arrival_at=f"2094-11-{15 + (i // 2):02d} {10 + (i % 2) * 4:02d}:00",
            location_id=f"loc_{i}",
        )
        for i in range(24)
    ]
    big_plan = MovementPlan(
        mode="manual",
        route_stops=[RouteStop(location_id=f"loc_{i}") for i in range(64)],
        appointments=big_appts,
        routine_entries=big_routine,
    )
    big_t2 = render_cognition_schedule_awareness(
        character_id="kira",
        char_party=None,
        character_state=_snap("kira", "loc_0", big_plan),
        active_location_id="loc_0",
        player_label="Player",
        world_timestamp="2094-11-15 00:00",  # Monday (weekday=0)
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
        expanded=True,
    )
    assert big_t2 is not None
    assert "(+60 more stops)" in big_t2
    assert "(+20 more)" in big_t2
    assert "Today (Mon):" in big_t2
    assert "(+13 more)" in big_t2
    assert "Mon–Fri:" in big_t2
    assert "more weekday schedules)" in big_t2
    assert len(big_t2.splitlines()) <= 12


def test_cognition_bridge_precision_and_secret_safety() -> None:
    loc_names = {"hub": "Station Hub", "docks": "Outer Docks", "vault": "Secret Vault"}
    reachable = {"hub", "docks"}
    plan = MovementPlan(
        mode="routine",
        routine_entries=[
            RoutineEntry(target_time="14:00", location_id="hub", label="Station Desk"),
            RoutineEntry(target_time="19:00", location_id="docks", label="Freight Audit"),
            RoutineEntry(target_time="23:00", location_id="vault", label="Syndicate Drop"),
        ],
    )

    # Broad words or current location name must NOT trigger false positives
    non_trigger = CognitionBlock(
        recall="- Standing at Station Hub.",
        want="Meet their gaze and keep them busy.",
        plan="- Watch Station Desk carefully.\n- Meet the contact's eyes later.",
    )
    assert (
        cognition_references_schedule(
            non_trigger,
            [plan],
            loc_names,
            active_location_id="hub",
            non_secret_reachable_location_ids=reachable,
        )
        is False
    )

    # Secret stop name or secret label in Cognition must NOT match via stop-name matching
    secret_cog = CognitionBlock(
        recall="- Keep quiet.",
        want="Stay alert.",
        plan="- Think about Syndicate Drop and Secret Vault.",
    )
    assert (
        cognition_references_schedule(
            secret_cog,
            [plan],
            loc_names,
            active_location_id="hub",
            non_secret_reachable_location_ids=reachable,
        )
        is False
    )

    # Explicit schedule phrase or non-local reachable stop / clock time triggers cleanly
    for cog in (
        CognitionBlock(want="Check my schedule.", plan="- Mention I have a shift at 19:00."),
        CognitionBlock(want="Wrap up.", plan="- Mention I need to head to Outer Docks."),
        CognitionBlock(want="Finish.", plan="- Mention the Freight Audit."),
    ):
        assert (
            cognition_references_schedule(
                cog,
                [plan],
                loc_names,
                active_location_id="hub",
                non_secret_reachable_location_ids=reachable,
            )
            is True
        )


def test_zone4_scoping_dedup_excused_non_interference_and_secret_masking() -> None:
    kira = _char("kira", "Kira")
    joren = _char("joren", "Joren")
    bystander = _char("byst", "Milo")
    loc_names = {"hub": "Station Hub", "docks": "Outer Docks", "vault": "Secret Vault"}
    reachable = {"hub", "docks"}

    kira_plan = MovementPlan(
        mode="routine",
        status="blocked",
        status_reason="Target location 'vault' no longer exists.",
        routine_entries=[
            RoutineEntry(target_time="19:00", location_id="docks", label="Night Audit"),
            RoutineEntry(target_time="23:00", location_id="vault", label="Black Ledger"),
        ],
    )
    byst_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="20:00", location_id="docks", label="Bystander Shift")],
    )

    # 1. Narrator & Solo turns emit zero <character_schedule_context>
    for flag_kwargs in ({"is_narrator": True}, {"is_solo": True}):
        z4_skip = render_zone4_party_and_movement_blocks(
            active_parties=[],
            active_location_id="hub",
            active_location_name="Station Hub",
            present_characters=[kira],
            pre_turn=PreTurnAnalysis(spatial_intent="stay", touches_schedule=True, active_speaker_id="kira"),
            character_states={"kira": _snap("kira", "hub", kira_plan)},
            world_timestamp="2094-11-14 14:00",
            location_names=loc_names,
            non_secret_reachable_location_ids=reachable,
            **flag_kwargs,
        )
        assert "<character_schedule_context>" not in z4_skip

    # 2. Whisper-addressed Kira gets Tier 2 in Zone 4; idle bystander Milo is omitted; secret Vault & label stripped!
    z4_scoped = render_zone4_party_and_movement_blocks(
        active_parties=[],
        active_location_id="hub",
        active_location_name="Station Hub",
        present_characters=[kira, bystander],
        pre_turn=PreTurnAnalysis(
            spatial_intent="stay",
            touches_schedule=True,
            active_speaker_id="byst",
            speaker_order=["byst", "kira"],
        ),
        established_cognitions={
            "kira": CognitionBlock(want="Deflect", plan="- Lie about my evening."),
            "byst": CognitionBlock(want="Listen", plan="- Stay silent."),
        },
        character_states={"kira": _snap("kira", "hub", kira_plan), "byst": _snap("byst", "hub", byst_plan)},
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
        user_message='@Kira "What are you doing tonight?"',
        addressed_character_ids={"kira"},
    )
    assert "<character_schedule_context>" in z4_scoped
    ctx_body = z4_scoped.split("<character_schedule_context>")[1].split("</character_schedule_context>")[0]
    assert "Kira's Schedule" in ctx_body
    assert "Milo's Schedule" not in ctx_body
    assert "Bystander Shift" not in ctx_body
    assert "19:00 Night Audit at Outer Docks" in ctx_body
    assert "23:00 private/undisclosed business" in ctx_body
    assert "Secret Vault" not in ctx_body
    assert "Black Ledger" not in ctx_body
    assert "vault" not in ctx_body.lower()
    assert "Blocked: Route currently blocked" in ctx_body
    assert "Honor <character_active_cognition> first" in ctx_body

    sentinel_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="22:00", location_id=SECRET_ROUTINE_LOCATION_SENTINEL)],
    )
    sentinel_cog = render_cognition_schedule_awareness(
        character_id="kira",
        char_party=None,
        character_state=_snap("kira", "hub", sentinel_plan),
        active_location_id="hub",
        player_label="Player",
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
        expanded=True,
    )
    assert sentinel_cog is not None
    assert "22:00 private/undisclosed business" in sentinel_cog
    assert SECRET_ROUTINE_LOCATION_SENTINEL not in sentinel_cog

    # 3. NPC party deduplication when 2 members are both selected (e.g. via touches_schedule without whisper)
    npc_group = PartyRecord(
        id="p_watch",
        name="Harbor Watch",
        member_ids=["kira", "joren"],
        leader_id="kira",
        location_id="hub",
        movement_plan=MovementPlan(
            mode="routine",
            routine_entries=[RoutineEntry(target_time="21:00", location_id="docks", label="Dock Patrol")],
        ),
    )
    z4_dedup = render_zone4_party_and_movement_blocks(
        active_parties=[npc_group],
        active_location_id="hub",
        active_location_name="Station Hub",
        present_characters=[kira, joren],
        pre_turn=PreTurnAnalysis(
            spatial_intent="stay",
            touches_schedule=True,
            active_speaker_id="kira",
            speaker_order=["kira", "joren"],
        ),
        character_states={"kira": _snap("kira", "hub", None), "joren": _snap("joren", "hub", None)},
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
        user_message="What are your plans later tonight?",
    )
    assert z4_dedup.count("Group 'Harbor Watch'") == 1
    assert "Kira, Joren" in z4_dedup

    # 4. Excused-departure non-interference when touches_schedule=False
    overdue_plan = MovementPlan(
        mode="routine",
        scheduled_arrival_at="2094-11-14 13:00",
        routine_entries=[RoutineEntry(target_time="13:00", location_id="docks", label="Overdue Shift")],
    )
    z4_excuse = render_zone4_party_and_movement_blocks(
        active_parties=[],
        active_location_id="hub",
        active_location_name="Station Hub",
        present_characters=[kira],
        pre_turn=PreTurnAnalysis(spatial_intent="stay", touches_schedule=False, active_speaker_id="kira"),
        established_cognitions={
            "kira": CognitionBlock(
                want="Leave",
                plan="- Check my schedule and excuse myself now.",
                travel_intent="excuse_self",
            )
        },
        character_states={"kira": _snap("kira", "hub", overdue_plan)},
        world_timestamp="2094-11-14 14:00",
        world_edges=[
            LocationEdge(
                id="e1",
                world_id="w1",
                from_location_id="hub",
                to_location_id="docks",
                direction_label="East",
                distance_meters=700,
            )
        ],
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
    )
    assert "<excused_departure>" in z4_excuse
    assert "<character_schedule_context>" not in z4_excuse


def test_zone4_ephemeral_passes_addressed_whispers() -> None:
    hub = _loc("hub", "Station Hub", is_start=True)
    docks = _loc("docks", "Outer Docks")
    kira = _char("kira", "Kira")
    milo = _char("milo", "Milo")
    world = _world([hub, docks])

    kira_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="19:00", location_id="docks", label="Dock Duty")],
    )
    milo_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="20:00", location_id="docks", label="Milo Duty")],
    )
    decomp = DecomposedUserMessage(
        raw_message='@Kira "Any plans tonight?"',
        public_text="",
        whispers=[
            CharacterWhisper(
                character_id="kira",
                character_name="Kira",
                target_scope=MentionTargetScope.LOCAL,
                speech_parts=["Any plans tonight?"],
            )
        ],
        whispers_by_character_id={
            "kira": CharacterWhisper(
                character_id="kira",
                character_name="Kira",
                target_scope=MentionTargetScope.LOCAL,
                speech_parts=["Any plans tonight?"],
            )
        },
    )
    frame = build_zone4_ephemeral_tail_frame(
        user_message='@Kira "Any plans tonight?"',
        character=kira,
        world_snapshot=WorldStateSnapshot(
            turn_id="t1",
            world_timestamp="2094-11-14 14:00",
            active_location_id="hub",
            scene_flags=[],
            visited_location_ids=["hub", "docks"],
        ),
        character_state=_snap("kira", "hub", kira_plan),
        active_location=hub,
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(
            spatial_intent="stay",
            touches_schedule=True,
            active_speaker_id="kira",
            speaker_order=["kira", "milo"],
        ),
        present_characters=[kira, milo],
        all_character_states={"kira": _snap("kira", "hub", kira_plan), "milo": _snap("milo", "hub", milo_plan)},
        decomposed_message=decomp,
        world=world,
        non_secret_reachable_location_ids={"hub", "docks"},
    )
    assert "Dock Duty at Outer Docks" in frame
    assert "Milo Duty" not in frame


@pytest.mark.asyncio
async def test_cognition_runner_threads_eff_world_time_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    hub = _loc("hub", "Station Hub", is_start=True)
    docks = _loc("docks", "Outer Docks")
    world = _world([hub, docks])
    kira = _char("kira", "Kira")
    plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="19:00", location_id="docks", label="Night Watch")],
    )
    captured_user_prompts: list[str] = []

    class _FakeActorLLM:
        async def complete_structured(self, messages: list[dict[str, Any]], schema_cls: Any, **_kwargs: Any) -> Any:
            captured_user_prompts.append(messages[1]["content"])
            return schema_cls(
                recall="- At hub.",
                feeling="Steady.",
                feeling_tone="neutral",
                feeling_intensity="low",
                feeling_agency="steady",
                scene_threat="none",
                scene_coping="adequate",
                want="Observe.",
                plan="- Wait.",
            )

    import app.engine.phase3_actor as phase3_actor_mod

    fake_llm = _FakeActorLLM()
    monkeypatch.setattr("app.engine.cognition.runner.llm_client", fake_llm)
    monkeypatch.setattr(phase3_actor_mod, "llm_client", fake_llm)
    await cognition_runner.run_character_cognition_agent(
        user_message="How is your day looking?",
        character=kira,
        world=world,
        role="primary_speaker",
        previous_state=_snap("kira", "hub", plan),
        active_location=hub,
        neighbors=[],
        shared_scene_items=[],
        character_recalled_items=[],
        pre_turn=PreTurnAnalysis(spatial_intent="stay", touches_schedule=True, active_speaker_id="kira"),
        co_present_characters=[],
        world_timestamp=None,
        non_secret_reachable_location_ids={"hub", "docks"},
    )
    assert captured_user_prompts
    assert '<schedule_awareness tier="expanded">' in captured_user_prompts[0]
    assert "Night Watch at Outer Docks" in captured_user_prompts[0]


@pytest.mark.asyncio
async def test_phase1_live_llm_precedence_over_heuristic(monkeypatch: pytest.MonkeyPatch) -> None:
    hub = _loc("hub", "Station Hub", is_start=True)
    kira = _char("kira", "Kira")

    class _FakePhase1LLM:
        async def complete_structured(self, _messages: Any, schema_cls: Any, **_kwargs: Any) -> Any:
            return schema_cls(
                user_sentiment="casual",
                subtext_interpretation="Idle banter.",
                mentioned_entities=[],
                memory_search_queries=["banter"],
                spatial_intent="stay",
                target_location_hint=None,
                active_speaker_id="kira",
                speaker_order=["kira"],
                revealed_persona_keys=[],
                touches_schedule=False,
            )

    monkeypatch.setattr("app.engine.phase1_pre.llm_client", _FakePhase1LLM())
    analysis = await run_phase1_pre_analysis(
        user_message="What are your plans tomorrow?",
        character=kira,
        active_location=hub,
        neighbors=[],
        known_entities=[],
        present_characters=[kira],
        dice_mode="disabled",
    )
    assert analysis.touches_schedule is False


def test_cognition_bridge_word_boundary_and_completed_route() -> None:
    loc_names = {"hub": "Station Hub", "hall": "Hall", "done_room": "Vault Annex"}
    reachable = {"hub", "hall", "done_room"}
    plan = MovementPlan(
        mode="routine",
        status="arrived",
        route_stops=[RouteStop(location_id="done_room", label="Finished Sweep")],
        routine_entries=[RoutineEntry(target_time="18:00", location_id="hall", label="Rest")],
    )
    # "hall" in "challenge", "rest" in "arrest", and completed one-shot route must NOT trigger
    tricky = CognitionBlock(
        want="Overcome the challenge.",
        plan="- Place the suspect under arrest.\n- Ignore Vault Annex and Finished Sweep.",
    )
    assert (
        cognition_references_schedule(
            tricky,
            [plan],
            loc_names,
            active_location_id="hub",
            non_secret_reachable_location_ids=reachable,
        )
        is False
    )


def test_party_invite_paused_companion_bridge_xml_escape_and_remote_whisper() -> None:
    hub = _loc("hub", "Station Hub", is_start=True)
    docks = _loc("docks", "Outer Docks")
    world = _world([hub, docks])
    loc_names = {"hub": "Station Hub", "docks": "Outer Docks"}
    reachable = {"hub", "docks"}

    kira = _char("kira", "Kira")
    milo = _char("milo", "Milo")
    sara = _char("sara", "Sara")

    kira_plan = MovementPlan(
        mode="routine",
        status="paused_in_player_party",
        routine_entries=[
            RoutineEntry(target_time="09:00", location_id="hub", label="Morning Desk"),
            RoutineEntry(target_time="19:00", location_id="docks", label="Dock Shift"),
        ],
    )
    milo_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="20:00", location_id="docks", label="Milo Watch")],
    )
    sara_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="21:00", location_id="docks", label="Sara Watch")],
    )

    # 1. Paused player-party companion standing in routine room ("hub") must NOT show Current slot / Now
    p_party = PartyRecord(
        id="p_user",
        name="Party <1>",
        member_ids=[USER_PARTY_MEMBER_ID, "kira"],
        leader_id=USER_PARTY_MEMBER_ID,
        location_id="hub",
    )
    comp_t1 = render_cognition_schedule_awareness(
        character_id="kira",
        char_party=p_party,
        character_state=_snap("kira", "hub", kira_plan),
        active_location_id="hub",
        player_label="Vex <Lead>",
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
        expanded=False,
    )
    assert comp_t1 is not None
    assert "Current slot:" not in comp_t1
    assert "Paused while traveling with Vex &lt;Lead&gt;" in comp_t1

    comp_t2 = render_cognition_schedule_awareness(
        character_id="kira",
        char_party=p_party,
        character_state=_snap("kira", "hub", kira_plan),
        active_location_id="hub",
        player_label="Vex <Lead>",
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
        expanded=True,
    )
    assert comp_t2 is not None
    assert "Now (" not in comp_t2

    # 2. Party invite: invited Milo gets Tier 2 in Cognition & Zone 4; uninvited Sara stays Tier 1 & omitted in Zone 4
    invite_pre = PreTurnAnalysis(
        spatial_intent="stay",
        touches_schedule=False,
        party_action=PartyActionSpec(kind="invite", target_character_ids=["milo"]),
        active_speaker_id="milo",
        speaker_order=["milo", "sara"],
    )
    milo_cog = render_cognition_party_context(
        character_id="milo",
        character_name="Milo",
        active_parties=[],
        active_location_id="hub",
        pre_turn=invite_pre,
        character_name_map={"milo": "Milo", "sara": "Sara"},
        character_state=_snap("milo", "hub", milo_plan),
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
    )
    sara_cog = render_cognition_party_context(
        character_id="sara",
        character_name="Sara",
        active_parties=[],
        active_location_id="hub",
        pre_turn=invite_pre,
        character_name_map={"milo": "Milo", "sara": "Sara"},
        character_state=_snap("sara", "hub", sara_plan),
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
    )
    assert '<schedule_awareness tier="expanded">' in milo_cog
    assert "<schedule_awareness>" in sara_cog
    assert 'tier="expanded"' not in sara_cog

    z4_invite = render_zone4_party_and_movement_blocks(
        active_parties=[],
        active_location_id="hub",
        active_location_name="Station Hub",
        present_characters=[milo, sara],
        pre_turn=invite_pre,
        character_states={"milo": _snap("milo", "hub", milo_plan), "sara": _snap("sara", "hub", sara_plan)},
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
    )
    assert "Milo's Schedule" in z4_invite
    assert "Sara's Schedule" not in z4_invite

    # 3. End-to-end Cognition -> Zone 4 bridge when touches_schedule=False (Milo mentions Outer Docks; Sara idle)
    bridge_z4 = render_zone4_party_and_movement_blocks(
        active_parties=[p_party],
        active_location_id="hub",
        active_location_name="Station Hub",
        present_characters=[kira, milo, sara],
        pre_turn=PreTurnAnalysis(spatial_intent="stay", touches_schedule=False, active_speaker_id="sara"),
        established_cognitions={
            "kira": CognitionBlock(want="Assist", plan="- Mention my Dock Shift."),
            "milo": CognitionBlock(want="Plan", plan="- Head to Outer Docks at 20:00."),
            "sara": CognitionBlock(want="Wait", plan="- Stay quiet here."),
        },
        character_states={
            "kira": _snap("kira", "hub", kira_plan),
            "milo": _snap("milo", "hub", milo_plan),
            "sara": _snap("sara", "hub", sara_plan),
        },
        persona_name="Vex <Lead>",
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
    )
    assert "Kira's Schedule" in bridge_z4
    assert "Paused while traveling with Vex &lt;Lead&gt;" in bridge_z4
    assert "Vex <Lead>" not in bridge_z4
    assert "Milo's Schedule" in bridge_z4
    assert "Sara's Schedule" not in bridge_z4

    # 4. Unaddressed fallback strict 2-speaker cap & off-room speaker filtering
    capped_z4 = render_zone4_party_and_movement_blocks(
        active_parties=[],
        active_location_id="hub",
        active_location_name="Station Hub",
        present_characters=[kira, milo, sara],
        pre_turn=PreTurnAnalysis(
            spatial_intent="stay",
            touches_schedule=True,
            active_speaker_id="sara",
            speaker_order=["off_room_npc", "milo", "kira", "sara"],
        ),
        character_states={
            "kira": _snap("kira", "hub", kira_plan),
            "milo": _snap("milo", "hub", milo_plan),
            "sara": _snap("sara", "hub", sara_plan),
        },
        world_timestamp="2094-11-14 14:00",
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
        user_message="What is everyone doing later?",
    )
    assert "Sara's Schedule" in capped_z4
    assert "Milo's Schedule" in capped_z4
    assert "Kira's Schedule" not in capped_z4

    # 5. Remote whisper in build_zone4_ephemeral_tail_frame is ignored for addressed_character_ids
    decomp_remote = DecomposedUserMessage(
        raw_message='@Sara "Any plans tonight?"',
        public_text="",
        whispers=[
            CharacterWhisper(
                character_id="sara",
                character_name="Sara",
                target_scope=MentionTargetScope.REMOTE,
                speech_parts=["Any plans tonight?"],
            )
        ],
        whispers_by_character_id={
            "sara": CharacterWhisper(
                character_id="sara",
                character_name="Sara",
                target_scope=MentionTargetScope.REMOTE,
                speech_parts=["Any plans tonight?"],
            )
        },
    )
    frame_remote = build_zone4_ephemeral_tail_frame(
        user_message='@Sara "Any plans tonight?"',
        character=milo,
        world_snapshot=WorldStateSnapshot(
            turn_id="t1",
            world_timestamp="2094-11-14 14:00",
            active_location_id="hub",
            scene_flags=[],
            visited_location_ids=["hub", "docks"],
        ),
        character_state=_snap("milo", "hub", milo_plan),
        active_location=hub,
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(
            spatial_intent="stay",
            touches_schedule=True,
            active_speaker_id="milo",
            speaker_order=["milo"],
        ),
        present_characters=[milo],
        all_character_states={"milo": _snap("milo", "hub", milo_plan)},
        decomposed_message=decomp_remote,
        world=world,
        non_secret_reachable_location_ids=reachable,
    )
    assert "Milo Watch at Outer Docks" in frame_remote
    assert "Sara Watch" not in frame_remote

    # 6. NPC-party departing_party_ids non-interference (touches_schedule=False vs True)
    dep_npc_group = PartyRecord(
        id="p_dep",
        name="Pier Crew",
        member_ids=["milo", "sara"],
        leader_id="milo",
        location_id="hub",
        movement_plan=MovementPlan(
            mode="routine",
            scheduled_arrival_at="2094-11-14 13:00",
            routine_entries=[RoutineEntry(target_time="13:00", location_id="docks", label="Late Shift")],
        ),
    )
    edges = [
        LocationEdge(
            id="e1",
            world_id="w1",
            from_location_id="hub",
            to_location_id="docks",
            direction_label="East",
            distance_meters=700,
        )
    ]
    z4_npc_dep_off = render_zone4_party_and_movement_blocks(
        active_parties=[dep_npc_group],
        active_location_id="hub",
        active_location_name="Station Hub",
        present_characters=[milo, sara],
        pre_turn=PreTurnAnalysis(spatial_intent="stay", touches_schedule=False, active_speaker_id="milo"),
        established_cognitions={
            "milo": CognitionBlock(want="Leave", plan="- Check my schedule and go.", travel_intent="excuse_self"),
            "sara": CognitionBlock(want="Follow", plan="- Depart with Milo."),
        },
        character_states={"milo": _snap("milo", "hub", None), "sara": _snap("sara", "hub", None)},
        world_timestamp="2094-11-14 14:00",
        world_edges=edges,
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
    )
    assert "<excused_departure>" in z4_npc_dep_off
    assert "<character_schedule_context>" not in z4_npc_dep_off

    z4_npc_dep_on = render_zone4_party_and_movement_blocks(
        active_parties=[dep_npc_group],
        active_location_id="hub",
        active_location_name="Station Hub",
        present_characters=[milo, sara],
        pre_turn=PreTurnAnalysis(spatial_intent="stay", touches_schedule=True, active_speaker_id="milo"),
        established_cognitions={
            "milo": CognitionBlock(want="Leave", plan="- Check my schedule and go.", travel_intent="excuse_self"),
            "sara": CognitionBlock(want="Follow", plan="- Depart with Milo."),
        },
        character_states={"milo": _snap("milo", "hub", None), "sara": _snap("sara", "hub", None)},
        world_timestamp="2094-11-14 14:00",
        world_edges=edges,
        location_names=loc_names,
        non_secret_reachable_location_ids=reachable,
        user_message="Where are you heading?",
    )
    assert "<excused_departure>" in z4_npc_dep_on
    assert "<character_schedule_context>" in z4_npc_dep_on
