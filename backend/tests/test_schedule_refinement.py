"""Comprehensive regression tests for Off-Screen Schedule Refinement."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from app.db.repos.base import ForbiddenMovementPlanError
from app.db.repository import CantinaRepository
from app.engine.gm_talk import _compute_branch_visibility
from app.engine.gm_tools import execute_gm_tool
from app.engine.movement import (
    advance_all_offscreen_movements,
    advance_movement_plan,
    build_movement_plan,
    mask_movement_plan_for_player,
)
from app.engine.movement.routine_advancement import _routine_cycle_touches_player
from app.engine.parties import (
    is_unit_eligible_for_excused_departure,
    resolve_location_override_movement,
    resolve_phase5_spatial_and_parties,
)
from app.engine.routine_extractor import (
    ExtractedMovementPlanLLMOutput,
    ExtractedRouteStopSchema,
    ExtractedRoutineStopSchema,
    _normalize_extracted_output,
)
from app.schemas.character import CognitionBlock
from app.schemas.gm import GmMovementPlanProposalDraft
from app.schemas.llm_tools import LlmToolCall
from app.schemas.party import (
    USER_PARTY_MEMBER_ID,
    MovementLinkOverride,
    MovementPlan,
    PartyActionSpec,
    PartyRecord,
    RouteStop,
    RoutineEntry,
)
from app.schemas.turn import CampaignWorldSettings
from app.schemas.world import LocationEdge, LocationEdgeDraft, LocationNode, LocationNodeDraft
from app.services.zcc.campaign_remap_core import _remap_movement_plan_dict
from app.services.zcc.campaign_remap_turns import _remap_gm_movement_proposals_json
from tests.factories import seed_character, seed_linear_world, seed_user, seed_world


def _linear_edges(ids: list[str], dist: int = 700) -> list[LocationEdge]:
    out: list[LocationEdge] = []
    for i in range(len(ids) - 1):
        u, v = ids[i], ids[i + 1]
        out.append(
            LocationEdge(
                id=f"e_{u}_{v}",
                world_id="w1",
                from_location_id=u,
                to_location_id=v,
                direction_label="East",
                compass_direction="E",
                distance_meters=dist,
            )
        )
        out.append(
            LocationEdge(
                id=f"e_{v}_{u}",
                world_id="w1",
                from_location_id=v,
                to_location_id=u,
                direction_label="West",
                compass_direction="W",
                distance_meters=dist,
            )
        )
    return out


def test_weekday_recurrence_validation_normalization_and_sorting() -> None:
    # Full week or empty days_of_week normalizes to None ("Every Day")
    e_all = RoutineEntry(target_time="08:00", location_id="hub", days_of_week=[6, 5, 4, 3, 2, 1, 0])
    e_empty = RoutineEntry(target_time="08:00", location_id="hub", days_of_week=[])
    assert e_all.days_of_week is None
    assert e_empty.days_of_week is None

    # Disjoint weekdays sharing the same HH:MM are allowed & deterministically sorted
    plan = MovementPlan(
        mode="routine",
        routine_entries=[
            RoutineEntry(target_time="10:00", location_id="church", label="Service", days_of_week=[6]),
            RoutineEntry(target_time="10:00", location_id="office", label="Work", days_of_week=[0, 1, 2, 3, 4]),
            RoutineEntry(target_time="07:00", location_id="home", label="Breakfast"),
        ],
    )
    assert [(e.target_time, e.location_id, e.days_of_week) for e in plan.routine_entries] == [
        ("07:00", "home", None),
        ("10:00", "office", [0, 1, 2, 3, 4]),
        ("10:00", "church", [6]),
    ]

    # Intersecting (target_time, day) raises Duplicate routine time error
    with pytest.raises(ValidationError, match="Duplicate routine time"):
        MovementPlan(
            mode="routine",
            routine_entries=[
                RoutineEntry(target_time="10:00", location_id="home"),
                RoutineEntry(target_time="10:00", location_id="church", days_of_week=[6]),
            ],
        )


def test_weekday_routine_rollover_and_7day_parity() -> None:
    locs = ["home", "office", "market"]
    edges = _linear_edges(locs, dist=700)
    # 2026-12-04 is Friday (Mon=0..Fri=4..Sun=6). Monday-only stop should fire on Mon 2026-12-07 09:00.
    entries = [
        RoutineEntry(target_time="09:00", location_id="office", label="Monday Briefing", days_of_week=[0]),
        RoutineEntry(target_time="18:00", location_id="home", label="Evening Rest"),
    ]
    plan = build_movement_plan(
        current_location_id="home",
        routine_entries=entries,
        edges=edges,
        valid_location_ids=set(locs),
        mode="routine",
        world_timestamp="2026-12-04 08:00",
    )
    # Jump 10 days (exceeding 1 day, exercises 7-day-multiple fast-forward)
    loc_id, next_plan, _ = advance_movement_plan(
        unit_kind="solo",
        unit_id="npc_1",
        unit_name="Mira",
        party_id=None,
        character_id="npc_1",
        plan=plan,
        current_location_id="home",
        edges=edges,
        location_names={lid: lid for lid in locs},
        elapsed_minutes=10 * 1440,
        start_player_location_id="market",
        new_player_location_id="market",
        prev_world_timestamp="2026-12-04 08:00",
        new_world_timestamp="2026-12-14 08:00",
        valid_location_ids=set(locs),
    )
    assert next_plan is not None
    # On Mon 2026-12-14 08:00 (after 10 days from Fri Dec 4), evening rest from Sun Dec 13 18:00 puts Mira at home
    assert loc_id == "home"

    # Jump exactly to Mon 2026-12-07 09:15 (3 days + 75 min = 4395 min from Fri 08:00) -> office arrived!
    loc_mon, mon_plan, _ = advance_movement_plan(
        unit_kind="solo",
        unit_id="npc_1",
        unit_name="Mira",
        party_id=None,
        character_id="npc_1",
        plan=plan,
        current_location_id="home",
        edges=edges,
        location_names={lid: lid for lid in locs},
        elapsed_minutes=4395,
        start_player_location_id="market",
        new_player_location_id="market",
        prev_world_timestamp="2026-12-04 08:00",
        new_world_timestamp="2026-12-07 09:15",
        valid_location_ids=set(locs),
    )
    assert loc_mon == "office"
    assert mon_plan is not None


def test_layered_route_linger_handoff_and_routine_only_excuse_self() -> None:
    locs = ["hub", "alley", "market"]
    edges = _linear_edges(locs, dist=700)  # 10 min per leg
    routine = [
        RoutineEntry(target_time="08:00", location_id="hub", label="Morning Coffee"),
        RoutineEntry(target_time="09:00", location_id="market", label="Work Shift"),
    ]
    stops = [
        RouteStop(location_id="alley", label="Inspect Dock", linger_minutes=15),
        RouteStop(location_id="market", label="Deliver Package", linger_minutes=5),
    ]
    plan = build_movement_plan(
        current_location_id="hub",
        route_stops=stops,
        routine_entries=routine,
        edges=edges,
        valid_location_ids=set(locs),
        loop=False,
        world_timestamp="2026-12-07 09:10",
    )
    assert plan is not None
    assert plan.route_stops == stops
    assert len(plan.routine_entries) == 2

    # Active route disables excused departures (strictly Routine-only)
    eligible, _ = is_unit_eligible_for_excused_departure(
        plan,
        current_location_id="hub",
        world_timestamp="2026-12-07 09:30",
        world_edges=edges,
        valid_location_ids=set(locs),
    )
    assert eligible is False

    # Step 15 min: 10m walk hub->alley + 5m lingering at alley (stays dwelling on target_index=0)
    cur_loc, p1, _ = advance_movement_plan(
        unit_kind="solo",
        unit_id="npc_2",
        unit_name="Vex",
        party_id=None,
        character_id="npc_2",
        plan=plan,
        current_location_id="hub",
        edges=edges,
        location_names={lid: lid for lid in locs},
        elapsed_minutes=15,
        start_player_location_id="market",
        new_player_location_id="market",
        prev_world_timestamp="2026-12-07 09:10",
        new_world_timestamp="2026-12-07 09:25",
        valid_location_ids=set(locs),
    )
    assert cur_loc == "alley"
    assert p1 is not None and p1.status == "dwelling" and p1.target_index == 0
    assert pytest.approx(p1.dwell_remaining_minutes, abs=0.1) == 10.0

    # Step 30 min more: 10m remaining linger + 10m walk alley->market + 5m linger at market = 25m consumed -> Route finishes -> Routine smart catch-up keeps Vex at market!
    cur_loc2, p2, _ = advance_movement_plan(
        unit_kind="solo",
        unit_id="npc_2",
        unit_name="Vex",
        party_id=None,
        character_id="npc_2",
        plan=p1,
        current_location_id=cur_loc,
        edges=edges,
        location_names={lid: lid for lid in locs},
        elapsed_minutes=30,
        start_player_location_id="hub",
        new_player_location_id="hub",
        prev_world_timestamp="2026-12-07 09:25",
        new_world_timestamp="2026-12-07 09:55",
        valid_location_ids=set(locs),
    )
    assert cur_loc2 == "market"
    assert p2 is not None
    assert p2.route_stops == []
    assert p2.target_location_ids == []
    assert p2.mode == "routine"
    assert len(p2.routine_entries) == 2


def test_party_pause_resume_lifecycle_and_in_party_editing(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo)
    world, locs = seed_linear_world(empty_repo, owner_id=user.id, names=("Hub", "Alley", "Market"))
    hub, alley, market = locs
    a = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Alice")
    b = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Bob")
    c = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Cara")

    camp = empty_repo.create_campaign(
        name="Party Pause",
        world_id=world.id,
        character_id=a.id,
        character_ids=[a.id, b.id, c.id],
        character_locations={a.id: hub.id, b.id: alley.id, c.id: alley.id},
        owner_id=user.id,
    )
    # Give Bob a personal layered schedule while solo
    empty_repo.update_character_movement_plan(
        camp.id,
        b.id,
        route_stops=[RouteStop(location_id=market.id, label="Errand", linger_minutes=10)],
        routine_entries=[RoutineEntry(target_time="08:00", location_id=hub.id, label="Home")],
        owner_id=user.id,
    )
    # Group Bob & Cara into an NPC party -> Bob's personal plan pauses cleanly instead of being wiped
    b_npc = empty_repo.create_npc_party(camp.id, [b.id, c.id], name="Duo", owner_id=user.id)
    bob_paused = b_npc.character_states[b.id].movement_plan
    assert bob_paused is not None
    assert bob_paused.status == "paused_in_npc_party"
    assert bob_paused.route_stops[0].location_id == market.id

    # Edit Bob's personal schedule WHILE still in NPC party -> persists in paused state!
    b_edited = empty_repo.update_character_movement_plan(
        camp.id,
        b.id,
        route_stops=[RouteStop(location_id=hub.id, label="Visit Hub", linger_minutes=5)],
        owner_id=user.id,
    )
    bob_edited_plan = b_edited.character_states[b.id].movement_plan
    assert bob_edited_plan is not None
    assert bob_edited_plan.status == "paused_in_npc_party"
    assert bob_edited_plan.route_stops[0].location_id == hub.id

    # Verify orchestration guard skips advancing Bob's personal schedule directly
    npc_party = next(p for p in b_edited.current_world_snapshot.parties if USER_PARTY_MEMBER_ID not in p.member_ids)
    _, plans_out, char_locs_out, _ = advance_all_offscreen_movements(
        parties=[npc_party],
        character_states=b_edited.character_states,
        character_names={b.id: "Bob", c.id: "Cara"},
        edges=world.edges,
        locations=world.locations,
        start_player_location_id=hub.id,
        new_player_location_id=hub.id,
        elapsed_minutes=20,
        prev_world_timestamp=b_edited.current_world_snapshot.world_timestamp,
        new_world_timestamp=b_edited.current_world_snapshot.world_timestamp,
    )
    assert plans_out.get(b.id, bob_edited_plan) is not None
    assert (plans_out.get(b.id) or bob_edited_plan).status == "paused_in_npc_party"
    assert char_locs_out.get(b.id, alley.id) == alley.id

    # Disband NPC party -> Bob resumes his preserved/edited personal schedule automatically
    b_disbanded = empty_repo.disband_party(camp.id, npc_party.id, owner_id=user.id)
    bob_resumed = b_disbanded.character_states[b.id].movement_plan
    assert bob_resumed is not None
    assert bob_resumed.status == "moving"
    assert bob_resumed.route_stops[0].location_id == hub.id

    # Also verify Location Override & Phase 5 unpause
    a_paused = build_movement_plan(
        current_location_id=hub.id,
        route_stops=[RouteStop(location_id=market.id, linger_minutes=0)],
        edges=world.edges,
        valid_location_ids={hub.id, alley.id, market.id},
    )
    assert a_paused is not None
    a_paused = a_paused.model_copy(update={"status": "paused_in_player_party"})
    pp = PartyRecord(id="p_pl", name="Heroes", member_ids=[USER_PARTY_MEMBER_ID, a.id], leader_id=USER_PARTY_MEMBER_ID, location_id=hub.id)
    ov_plans_out: dict[str, MovementPlan | None] = {}
    resolve_location_override_movement(
        prior_parties=[pp],
        old_loc_id=hub.id,
        target_loc_id=market.id,
        move_mode="alone",
        all_char_locations={a.id: hub.id, b.id: alley.id, c.id: alley.id},
        prior_char_movement_plans={a.id: a_paused},
        updated_char_plans_out=ov_plans_out,
        edges=world.edges,
        valid_location_ids={hub.id, alley.id, market.id},
    )
    assert ov_plans_out[a.id] is not None and ov_plans_out[a.id].status == "moving"
    out_plans: dict[str, MovementPlan | None] = {}
    resolve_phase5_spatial_and_parties(
        prior_parties=[pp],
        start_location_id=hub.id,
        new_player_location_id=alley.id,
        all_character_locations={a.id: hub.id},
        cognitions={a.id: CognitionBlock(feeling="Fine", want="Wait", plan="Stay", travel_intent="stay_behind")},
        char_deltas={},
        valid_neighbor_ids={alley.id},
        is_narrator_turn=False,
        party_action=PartyActionSpec(kind="leave"),
        turn_id="t1",
        name_map={a.id: "Alice"},
        prior_char_movement_plans={a.id: a_paused},
        updated_char_plans_out=out_plans,
        edges=world.edges,
        valid_location_ids={hub.id, alley.id, market.id},
    )
    assert out_plans[a.id] is not None and out_plans[a.id].status == "moving"


async def test_masking_gm_layers_extractor_and_zcc_remap(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo)
    w = seed_world(
        empty_repo,
        owner_id=user.id,
        locations=[
            LocationNodeDraft(key="hub", name="Hub", summary="Hub", description="Hub", is_starting_location=True),
            LocationNodeDraft(key="plaza", name="Plaza", summary="Plaza", description="Plaza"),
            LocationNodeDraft(key="vault", name="Vault", summary="Secret", description="Secret"),
        ],
        edges=[
            LocationEdgeDraft(from_key="hub", to_key="plaza", direction_label="E", compass_direction="E", distance_meters=500),
            LocationEdgeDraft(from_key="plaza", to_key="hub", direction_label="W", compass_direction="W", distance_meters=500),
            LocationEdgeDraft(from_key="plaza", to_key="vault", direction_label="S", compass_direction="S", distance_meters=300, is_secret=True),
            LocationEdgeDraft(from_key="vault", to_key="plaza", direction_label="N", compass_direction="N", distance_meters=300, is_secret=True),
        ],
    )
    hub, plaza, vault = w.locations
    alice = seed_character(empty_repo, owner_id=user.id, world_id=w.id, name="Alice")
    camp = empty_repo.create_campaign(
        name="Mask Layered",
        world_id=w.id,
        character_id=alice.id,
        character_ids=[alice.id],
        character_locations={alice.id: hub.id},
        owner_id=user.id,
    )
    # Set layered schedule with secret stop on BOTH route_stops & routine_entries in GM Mode
    gm_plan = build_movement_plan(
        current_location_id=hub.id,
        route_stops=[RouteStop(location_id=vault.id, label="Steal Relic", linger_minutes=20)],
        routine_entries=[RoutineEntry(target_time="10:00", location_id=vault.id, label="Guard Vault", days_of_week=[0, 1])],
        edges=w.edges,
        valid_location_ids={hub.id, plaza.id, vault.id},
        world_timestamp="2026-12-07 08:00",
    )
    masked = mask_movement_plan_for_player(
        gm_plan,
        edges=w.edges,
        revealed_edge_ids=set(),
        revealed_edge_pairs=set(),
        non_secret_reachable_ids={hub.id, plaza.id},
    )
    assert masked is not None
    assert masked.route_stops[0].location_id == "__secret__"
    assert masked.route_stops[0].label is None
    assert masked.routine_entries[0].location_id == "__secret__"
    assert masked.routine_entries[0].label is None

    # GM tool: set layered + clear_route preserves routine
    b = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    vis = _compute_branch_visibility(b)
    res_set, _, prop_set = await execute_gm_tool(
        empty_repo,
        bundle=b,
        vis=vis,
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc_layered",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": "Alice",
                "action": "set",
                "route_stops": [{"location_id": plaza.id, "label": "Scout", "linger_minutes": 15}],
                "routine_entries": [{"target_time": "09:00", "location_id": hub.id, "label": "Home", "days_of_week": [0, 2]}],
            },
        ),
        emitted_proposals=[],
    )
    assert res_set["status"] == "proposal_ready"
    assert prop_set is not None and len(prop_set.draft.route_stops) == 1 and len(prop_set.draft.routine_entries) == 1

    # Routine extractor honors preferred_layer="route" and preserves linger_minutes + days_of_week
    raw_llm = ExtractedMovementPlanLLMOutput(
        has_routine=True,
        mode="manual",
        route_stops=[ExtractedRouteStopSchema(location_id=plaza.id, label="Patrol", linger_minutes=25)],
        routine_entries=[ExtractedRoutineStopSchema(target_time="08:00", location_id=hub.id, label="Rest", days_of_week=[5, 6])],
        loop=False,
    )
    norm_route = _normalize_extracted_output(
        raw_llm,
        allowed_locations=[hub, plaza],
        clock_parseable=True,
        preferred_mode=None,
        preferred_layer="route",
    )
    assert norm_route.has_routine and norm_route.route_stops[0].linger_minutes == 25

    # .zcc ID remap preserves days_of_week, linger_minutes & remaps route_stops and GM proposals
    assert gm_plan is not None
    id_remap = {hub.id: "new_hub", plaza.id: "new_plaza", vault.id: "new_vault", alice.id: "new_alice"}
    remapped_plan = _remap_movement_plan_dict(gm_plan.model_dump(), id_remap)
    assert remapped_plan is not None
    assert remapped_plan["route_stops"][0]["location_id"] == "new_vault"
    assert remapped_plan["route_stops"][0]["linger_minutes"] == 20
    assert remapped_plan["routine_entries"][0]["days_of_week"] == [0, 1]
    assert prop_set is not None
    remapped_props = json.loads(_remap_gm_movement_proposals_json(json.dumps([prop_set.model_dump()]), id_remap))
    assert remapped_props[0]["draft"]["route_stops"][0]["location_id"] == "new_plaza"
    assert remapped_props[0]["draft"]["route_stops"][0]["linger_minutes"] == 15
    assert isinstance(w.locations[0], LocationNode)


def test_stop0_linger_loop_override_single_arrival_midturn_handoff_and_weekday_touch() -> None:
    locs = ["hub", "alley", "market", "harbor"]
    edges = _linear_edges(locs, dist=700)  # 10 min per hop
    # 1) Starting at stop 0 with linger_minutes > 0 starts in dwelling at target_index=0
    stops = [
        RouteStop(location_id="hub", label="Pack Crate", linger_minutes=15),
        RouteStop(location_id="alley", label="Check Lock", linger_minutes=10),
    ]
    routine = [
        RoutineEntry(target_time="08:00", location_id="hub", label="Home"),
        RoutineEntry(target_time="09:00", location_id="harbor", label="Dock Watch"),
    ]
    plan = build_movement_plan(
        current_location_id="hub",
        route_stops=stops,
        routine_entries=routine,
        edges=edges,
        valid_location_ids=set(locs),
        loop=False,
        world_timestamp="2026-12-07 08:30",
    )
    assert plan.status == "dwelling"
    assert plan.target_index == 0
    assert pytest.approx(plan.dwell_remaining_minutes, abs=0.1) == 15.0

    # Turn 1 (30m): 15m dwell at hub + 10m walk hub->alley + 5m dwell at alley (arrived_destination emitted ONCE)
    loc1, p1, evs1 = advance_movement_plan(
        unit_kind="solo",
        unit_id="npc_s",
        unit_name="Soren",
        party_id=None,
        character_id="npc_s",
        current_location_id="hub",
        plan=plan,
        edges=edges,
        valid_location_ids=set(locs),
        location_names={lid: lid for lid in locs},
        elapsed_minutes=30,
        start_player_location_id="harbor",
        new_player_location_id="harbor",
        prev_world_timestamp="2026-12-07 08:30",
        new_world_timestamp="2026-12-07 09:00",
    )
    assert loc1 == "alley"
    assert p1.status == "dwelling"
    assert p1.target_index == 1
    assert sum(1 for ev in evs1 if ev.kind == "arrived_destination") == 1

    # Turn 2 (15m): 5m finish final linger at alley -> mid-turn handoff at 09:05 to 09:00 Dock Watch -> 10m walk to market (1 hop toward harbor)
    loc2, p2, evs2 = advance_movement_plan(
        unit_kind="solo",
        unit_id="npc_s",
        unit_name="Soren",
        party_id=None,
        character_id="npc_s",
        current_location_id=loc1,
        plan=p1,
        edges=edges,
        valid_location_ids=set(locs),
        location_names={lid: lid for lid in locs},
        elapsed_minutes=15,
        start_player_location_id="hub",
        new_player_location_id="hub",
        prev_world_timestamp="2026-12-07 09:00",
        new_world_timestamp="2026-12-07 09:15",
    )
    assert not any(ev.kind == "arrived_destination" for ev in evs2)
    assert p2.mode == "routine"
    assert p2.route_stops == []
    assert loc2 == "market"

    # 2) Looping Route overrides Routine indefinitely
    loop_plan = build_movement_plan(
        current_location_id="hub",
        route_stops=[
            RouteStop(location_id="alley", linger_minutes=5),
            RouteStop(location_id="hub", linger_minutes=5),
        ],
        routine_entries=routine,
        edges=edges,
        valid_location_ids=set(locs),
        loop=True,
        world_timestamp="2026-12-07 08:30",
    )
    _, loop_after, _ = advance_movement_plan(
        unit_kind="solo",
        unit_id="npc_s",
        unit_name="Soren",
        party_id=None,
        character_id="npc_s",
        current_location_id="hub",
        plan=loop_plan,
        edges=edges,
        valid_location_ids=set(locs),
        location_names={lid: lid for lid in locs},
        elapsed_minutes=60,
        start_player_location_id="harbor",
        new_player_location_id="harbor",
        prev_world_timestamp="2026-12-07 08:30",
        new_world_timestamp="2026-12-07 09:30",
    )
    assert loop_after.mode == "manual"
    assert loop_after.loop is True
    assert len(loop_after.route_stops) == 2

    # 3) _routine_cycle_touches_player catches weekday-to-weekday transition skipping weekend entry
    weekday_plan = MovementPlan(
        mode="routine",
        routine_entries=[
            RoutineEntry(target_time="08:00", location_id="hub", days_of_week=[0, 1, 2, 3, 4]),
            RoutineEntry(target_time="12:00", location_id="harbor", days_of_week=[0, 1, 2, 3, 4]),
            RoutineEntry(target_time="18:00", location_id="alley", days_of_week=[5, 6]),
        ],
    )
    # Chronological list includes alley only on Sat/Sun; on Mon-Fri, hub <-> harbor goes directly through "market"!
    assert _routine_cycle_touches_player(
        weekday_plan,
        "hub",
        edges,
        set(locs),
        "market",
    ) is True


def test_security_negative_cases_split_precedence_and_gm_layer_preserve(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo)
    w = seed_world(
        empty_repo,
        owner_id=user.id,
        locations=[
            LocationNodeDraft(key="hub", name="Hub", summary="Hub", description="Hub", is_starting_location=True),
            LocationNodeDraft(key="plaza", name="Plaza", summary="Plaza", description="Plaza"),
            LocationNodeDraft(key="vault", name="Vault", summary="Vault", description="Secret Vault"),
        ],
        edges=[
            LocationEdgeDraft(from_key="hub", to_key="plaza", direction_label="E", compass_direction="E", distance_meters=700),
            LocationEdgeDraft(from_key="plaza", to_key="hub", direction_label="W", compass_direction="W", distance_meters=700),
            LocationEdgeDraft(from_key="plaza", to_key="vault", direction_label="S", compass_direction="S", distance_meters=700, is_secret=True),
            LocationEdgeDraft(from_key="vault", to_key="plaza", direction_label="N", compass_direction="N", distance_meters=700, is_secret=True),
        ],
    )
    hub, plaza, vault = w.locations
    alice = seed_character(empty_repo, owner_id=user.id, world_id=w.id, name="Alice")
    bob = seed_character(empty_repo, owner_id=user.id, world_id=w.id, name="Bob")
    cara = seed_character(empty_repo, owner_id=user.id, world_id=w.id, name="Cara")

    camp = empty_repo.create_campaign(
        name="Security & Precedence",
        world_id=w.id,
        character_id=alice.id,
        character_ids=[alice.id, bob.id, cara.id],
        character_locations={alice.id: hub.id, bob.id: hub.id, cara.id: hub.id},
        owner_id=user.id,
    )

    # 1) Leader has PUBLIC route_stops layered over SECRET routine_entries -> inherit_leader_movement_plan in Player Mode raises 403
    empty_repo.update_campaign_world_settings(
        camp.id, CampaignWorldSettings(unlock_lore=True), owner_id=user.id
    )
    empty_repo.update_character_movement_plan(
        camp.id,
        bob.id,
        route_stops=[RouteStop(location_id=plaza.id, label="Public Patrol", linger_minutes=5)],
        routine_entries=[RoutineEntry(target_time="22:00", location_id=vault.id, label="Secret Vault Shift")],
        owner_id=user.id,
    )
    empty_repo.update_campaign_world_settings(
        camp.id, CampaignWorldSettings(unlock_lore=False), owner_id=user.id
    )
    with pytest.raises(ForbiddenMovementPlanError, match="secret"):
        empty_repo.create_npc_party(
            camp.id,
            [bob.id, cara.id],
            name="Tainted Inheritance",
            inherit_leader_movement_plan=True,
            owner_id=user.id,
        )

    # 2) Two-person off-screen NPC party with movement_plan=None: relocate one away -> surviving partner unpauses personal plan
    empty_repo.override_character_location(camp.id, bob.id, plaza.id, owner_id=user.id)
    empty_repo.override_character_location(camp.id, cara.id, plaza.id, owner_id=user.id)
    empty_repo.update_character_movement_plan(
        camp.id,
        bob.id,
        clear_routine=True,
        route_stops=[RouteStop(location_id=hub.id, label="Solo Route", linger_minutes=0)],
        owner_id=user.id,
    )
    empty_repo.create_npc_party(
        camp.id,
        [bob.id, cara.id],
        name="Plain Duo",
        inherit_leader_movement_plan=False,
        owner_id=user.id,
    )
    split_none = empty_repo.override_character_location(camp.id, cara.id, hub.id, owner_id=user.id)
    bob_after_split = split_none.character_states[bob.id].movement_plan
    assert bob_after_split is not None and bob_after_split.status == "moving"
    assert bob_after_split.route_stops[0].location_id == hub.id

    # 3) split_transfers precedence: prior personal plan wins over party plan; prior_plan=None inherits party plan
    valid_ids = {hub.id, plaza.id, vault.id}
    party_plan = build_movement_plan(
        current_location_id=hub.id,
        route_stops=[RouteStop(location_id=plaza.id, linger_minutes=0)],
        edges=w.edges,
        valid_location_ids=valid_ids,
    )
    bob_personal = build_movement_plan(
        current_location_id=hub.id,
        route_stops=[RouteStop(location_id=hub.id, linger_minutes=15), RouteStop(location_id=plaza.id, linger_minutes=0)],
        edges=w.edges,
        valid_location_ids=valid_ids,
    ).model_copy(update={"status": "paused_in_npc_party"})
    npc_p = PartyRecord(
        id="p_split_prec",
        name="Split Duo",
        member_ids=[bob.id, cara.id],
        leader_id=bob.id,
        location_id=hub.id,
        movement_plan=party_plan,
    )
    out_with_personal: dict[str, MovementPlan | None] = {}
    resolve_location_override_movement(
        prior_parties=[npc_p],
        old_loc_id=hub.id,
        target_loc_id=plaza.id,
        move_mode="alone",
        accompanying_character_ids=None,
        all_char_locations={bob.id: hub.id, cara.id: hub.id},
        edges=w.edges,
        valid_location_ids=valid_ids,
        prior_char_movement_plans={bob.id: bob_personal, cara.id: None},
        updated_char_plans_out=out_with_personal,
    )
    # Invite Cara away via Phase 5 -> Bob stays solo with HIS personal plan (not overwritten by party_plan)
    phase5_plans: dict[str, MovementPlan | None] = {}
    resolve_phase5_spatial_and_parties(
        prior_parties=[npc_p],
        start_location_id=hub.id,
        new_player_location_id=hub.id,
        all_character_locations={bob.id: hub.id, cara.id: hub.id},
        cognitions={
            cara.id: CognitionBlock(
                feeling="Glad",
                want="Join",
                plan="Join",
                party_invite_decision="accept",
            )
        },
        char_deltas={},
        valid_neighbor_ids={plaza.id},
        is_narrator_turn=False,
        party_action=PartyActionSpec(kind="invite", target_character_ids=[cara.id]),
        turn_id="t_prec",
        name_map={bob.id: "Bob", cara.id: "Cara"},
        prior_char_movement_plans={bob.id: bob_personal, cara.id: None},
        updated_char_plans_out=phase5_plans,
        edges=w.edges,
        valid_location_ids=valid_ids,
    )
    assert phase5_plans[bob.id] is not None
    assert phase5_plans[bob.id].dwell_remaining_minutes == 15.0

    # And when Cara has prior_plan=None and Bob is invited away, Cara inherits party_plan
    phase5_none_prior: dict[str, MovementPlan | None] = {}
    resolve_phase5_spatial_and_parties(
        prior_parties=[npc_p],
        start_location_id=hub.id,
        new_player_location_id=hub.id,
        all_character_locations={bob.id: hub.id, cara.id: hub.id},
        cognitions={
            bob.id: CognitionBlock(
                feeling="Glad",
                want="Join",
                plan="Join",
                party_invite_decision="accept",
            )
        },
        char_deltas={},
        valid_neighbor_ids={plaza.id},
        is_narrator_turn=False,
        party_action=PartyActionSpec(kind="invite", target_character_ids=[bob.id]),
        turn_id="t_prec2",
        name_map={bob.id: "Bob", cara.id: "Cara"},
        prior_char_movement_plans={bob.id: bob_personal, cara.id: None},
        updated_char_plans_out=phase5_none_prior,
        edges=w.edges,
        valid_location_ids=valid_ids,
    )
    assert phase5_none_prior[cara.id] is not None
    assert phase5_none_prior[cara.id].route_stops[0].location_id == plaza.id

    # 4) GM clear_route preserves surviving Routine speed & overrides
    empty_repo.update_character_movement_plan(
        camp.id,
        alice.id,
        route_stops=[RouteStop(location_id=plaza.id, linger_minutes=5)],
        routine_entries=[RoutineEntry(target_time="10:00", location_id=hub.id, label="Rest")],
        unit_speed_modifier=2.5,
        bypass_blocked_links=[MovementLinkOverride(from_location_id=hub.id, to_location_id=plaza.id, bidirectional=True)],
        owner_id=user.id,
    )
    clear_route_draft = GmMovementPlanProposalDraft(
        unit_kind="character",
        unit_id=alice.id,
        unit_name="Alice",
        action="clear_route",
        mode="routine",
    )
    _, clear_kwargs = clear_route_draft.normalized_for_confirmation()
    after_gm_clear = empty_repo.update_character_movement_plan(
        camp.id,
        alice.id,
        **clear_kwargs,
        owner_id=user.id,
    )
    alice_plan = after_gm_clear.character_states[alice.id].movement_plan
    assert alice_plan is not None
    assert alice_plan.route_stops == []
    assert alice_plan.mode == "routine"
    assert alice_plan.unit_speed_modifier == 2.5
    assert len(alice_plan.bypass_blocked_links) == 1
