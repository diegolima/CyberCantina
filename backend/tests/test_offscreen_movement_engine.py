"""Comprehensive regression tests for Feature #2: Deterministic Off-Screen Movement Engine."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db.repository import CantinaRepository
from app.engine import phase5_clerk
from app.engine.cognition.runner import run_character_cognition_agent
from app.engine.context.assembler import assemble_four_zone_messages
from app.engine.context.lore_scope import was_character_present_on_turn
from app.engine.gm_talk import _compute_branch_visibility, build_gm_context_and_messages
from app.engine.gm_tools import execute_gm_tool
from app.engine.llm_client import llm_client
from app.engine.movement import (
    MAX_TICK_STEPS,
    MIN_EFFECTIVE_LEG_MINUTES,
    advance_movement_plan,
    build_movement_plan,
    compute_non_secret_reachable_location_ids,
    compute_shortest_path,
    mask_movement_events_for_player,
    mask_movement_plan_for_player,
)
from app.engine.parties import (
    render_zone4_party_and_movement_blocks,
    resolve_phase5_spatial_and_parties,
)
from app.prompts import FACTORY_DEFAULT_PROMPTS
from app.schemas.character import CognitionBlock
from app.schemas.llm_tools import LlmToolCall
from app.schemas.party import (
    USER_PARTY_MEMBER_ID,
    MovementEvent,
    MovementLinkOverride,
    MovementPlan,
    PartyActionSpec,
    PartyRecord,
)
from app.schemas.turn import (
    CharacterAgentDelta,
    PostTurnStateDelta,
    PreTurnAnalysis,
    WorldPostTurnDelta,
    WorldStateSnapshot,
)
from app.schemas.world import (
    LocationEdge,
    LocationEdgeDraft,
    LocationNode,
    LocationNodeDraft,
    resolve_revealed_edge_pairs,
)
from tests.factories import seed_character, seed_linear_world, seed_user, seed_world


def _edge(
    eid: str,
    u: str,
    v: str,
    *,
    distance_meters: int = 700,
    speed_modifier: float = 1.0,
    obstacles: list[str] | None = None,
    is_blocked: bool = False,
    is_secret: bool = False,
) -> LocationEdge:
    return LocationEdge(
        id=eid,
        world_id="w1",
        from_location_id=u,
        to_location_id=v,
        direction_label=f"to {v}",
        compass_direction="E",
        distance_meters=distance_meters,
        speed_modifier=speed_modifier,
        obstacles=obstacles or [],
        is_blocked=is_blocked,
        is_secret=is_secret,
    )


def _loc(lid: str, name: str | None = None, *, is_start: bool = False) -> LocationNode:
    return LocationNode(
        id=lid,
        world_id="w1",
        name=name or lid,
        summary="Room",
        description="A room.",
        is_starting_location=is_start,
    )


# ---------------------------------------------------------------------------
# 1. Pure Dijkstra, Obstacle Weighting, Override Isolation & Loop Normalization
# ---------------------------------------------------------------------------


def test_directed_dijkstra_obstacle_weighting_and_overrides() -> None:
    edges = [
        # Fast on raw speed (700m / 70 = 10m), but 6 distinct obstacles -> weight 10 * (1 + 0.9) = 19
        _edge("e_obs", "A", "B", distance_meters=700, obstacles=[f"obs_{i}" for i in range(6)]),
        # Longer raw leg (1050m / 70 = 15m), 0 obstacles -> weight 15 < 19 -> preferred!
        _edge("e_detour_1", "A", "C", distance_meters=525),
        _edge("e_detour_2", "C", "B", distance_meters=525),
        # Blocked shortcut
        _edge("e_blocked", "A", "B", distance_meters=70, is_blocked=True),
        # Secret shortcut
        _edge("e_secret", "B", "D", distance_meters=140, is_secret=True),
    ]
    res = compute_shortest_path("A", "B", edges)
    assert res is not None
    assert res[0] == ["A", "C", "B"]
    assert pytest.approx(res[1], abs=1e-4) == 15.0

    # Secret link unusable without override
    assert compute_shortest_path("B", "D", edges) is None

    # Honor explicit overrides
    res_bypass = compute_shortest_path(
        "A",
        "D",
        edges,
        bypass_blocked_links=[MovementLinkOverride(from_location_id="A", to_location_id="B")],
        known_secret_links=[MovementLinkOverride(from_location_id="B", to_location_id="D")],
        unit_speed_modifier=2.0,
    )
    assert res_bypass is not None
    assert res_bypass[0] == ["A", "B", "D"]
    # (70 / (70 * 2)) + (140 / (70 * 2)) = 0.5 + 1.0 = 1.5m
    assert pytest.approx(res_bypass[1], abs=1e-4) == 1.5

    # Ultra-short edge honors MIN_EFFECTIVE_LEG_MINUTES floor
    tiny_edges = [_edge("e_tiny", "A", "B", distance_meters=1, speed_modifier=10.0)]
    tiny_res = compute_shortest_path("A", "B", tiny_edges, unit_speed_modifier=10.0)
    assert tiny_res is not None
    assert tiny_res[1] >= MIN_EFFECTIVE_LEG_MINUTES

    # Player revealed_edge_ids never auto-grant NPCs known_secret_links
    reachable = compute_non_secret_reachable_location_ids(
        [_loc("A", is_start=True), _loc("B"), _loc("D")],
        edges,
        start_location_id="A",
        revealed_edge_ids={"e_secret"},
        visited_location_ids=set(),
        current_location_id="A",
    )
    assert "D" in reachable
    # Yet NPC plan without explicit known_secret_links is still blocked from traversing e_secret
    npc_plan = build_movement_plan(
        current_location_id="A",
        target_location_ids=["D"],
        edges=edges,
        valid_location_ids={"A", "B", "D"},
    )
    assert npc_plan.status == "blocked"


def test_start_at_stop_zero_and_loop_normalization() -> None:
    edges = [
        _edge("e1", "A", "B", distance_meters=350),
        _edge("e2", "B", "A", distance_meters=350),
    ]
    single = build_movement_plan(
        current_location_id="A",
        target_location_ids=["A", "A"],
        edges=edges,
        loop=True,
        valid_location_ids={"A", "B"},
    )
    assert single.target_location_ids == ["A"]
    assert single.loop is False
    assert single.status == "arrived"

    multi = build_movement_plan(
        current_location_id="A",
        target_location_ids=["A", "B"],
        edges=edges,
        loop=True,
        valid_location_ids={"A", "B"},
    )
    assert multi.loop is True
    assert multi.target_index == 1
    assert multi.waypoints == ["A", "B"]
    assert multi.status == "moving"


# ---------------------------------------------------------------------------
# 2. 24h Cyclic Fast-Forward, Interception, Deleted Targets & Mid-Transit Reroute
# ---------------------------------------------------------------------------


def test_cyclic_loop_fast_forward_and_player_interception() -> None:
    edges = [
        _edge("e_ab", "A", "B", distance_meters=700),  # 10 min
        _edge("e_ba", "B", "A", distance_meters=700),  # 10 min
    ]
    loc_names = {"A": "Alpha", "B": "Beta", "C": "PlayerHub"}
    plan = build_movement_plan(
        current_location_id="A",
        target_location_ids=["A", "B"],
        edges=edges,
        loop=True,
        dwell_minutes=5,
        valid_location_ids={"A", "B", "C"},
    )
    # 1 cycle = 10 + 5 + 10 + 5 = 30 min. Advance 1445m off-cycle (C) -> 1445 % 30 = 5m toward B!
    assert MAX_TICK_STEPS == 512
    loc_after, next_plan, evs = advance_movement_plan(
        unit_kind="solo",
        unit_id="char_1",
        unit_name="Solis",
        party_id=None,
        character_id="char_1",
        current_location_id="A",
        plan=plan,
        edges=edges,
        valid_location_ids={"A", "B", "C"},
        location_names=loc_names,
        elapsed_minutes=1445.0,
        start_player_location_id="C",
        new_player_location_id="C",
    )
    assert loc_after == "A"
    assert next_plan.in_transit is True
    assert pytest.approx(next_plan.leg_elapsed_minutes, abs=1e-3) == 5.0
    assert any(ev.kind == "in_transit" for ev in evs)
    # No 'party' wording in solo events
    assert all("party" not in ev.note.lower() for ev in evs)

    # When player sits at B on the cycle, modulo fast-forward must NOT skip past B
    loc_hit, hit_plan, hit_evs = advance_movement_plan(
        unit_kind="solo",
        unit_id="char_1",
        unit_name="Solis",
        party_id=None,
        character_id="char_1",
        current_location_id="A",
        plan=plan,
        edges=edges,
        valid_location_ids={"A", "B", "C"},
        location_names=loc_names,
        elapsed_minutes=1445.0,
        start_player_location_id="C",
        new_player_location_id="B",
    )
    assert loc_hit == "B"
    assert hit_plan.status == "paused_on_scene"
    assert hit_plan.in_transit is False
    assert any(ev.kind == "arrived_at_player_location" for ev in hit_evs)


def test_deleted_target_blocked_and_mid_transit_edge_rollback_reroute() -> None:
    edges = [
        _edge("e_ab", "A", "B", distance_meters=700),  # 10 min
        _edge("e_ac", "A", "C", distance_meters=350),  # 5 min
        _edge("e_cb", "C", "B", distance_meters=350),  # 5 min
    ]
    loc_names = {"A": "Alpha", "B": "Beta", "C": "Gamma"}
    plan = build_movement_plan(
        current_location_id="A",
        target_location_ids=["B"],
        edges=edges,
        valid_location_ids={"A", "B", "C"},
    )
    # Step 4m -> mid-edge A->B
    loc_mid, mid_plan, _ = advance_movement_plan(
        unit_kind="party",
        unit_id="p_1",
        unit_name="Scouts",
        party_id="p_1",
        character_id=None,
        current_location_id="A",
        plan=plan,
        edges=edges,
        valid_location_ids={"A", "B", "C"},
        location_names=loc_names,
        elapsed_minutes=4.0,
        start_player_location_id="Z",
        new_player_location_id="Z",
    )
    assert loc_mid == "A"
    assert mid_plan.in_transit is True
    assert mid_plan.waypoints == ["A", "B"]

    # Edge A->B is deleted mid-transit; next 6m rolls back at A and detours A->C (5m) then in_transit C->B (1m)
    detour_edges = [
        _edge("e_ac", "A", "C", distance_meters=350),
        _edge("e_cb", "C", "B", distance_meters=350),
    ]
    loc_detour, detour_plan, detour_evs = advance_movement_plan(
        unit_kind="party",
        unit_id="p_1",
        unit_name="Scouts",
        party_id="p_1",
        character_id=None,
        current_location_id="A",
        plan=mid_plan,
        edges=detour_edges,
        valid_location_ids={"A", "B", "C"},
        location_names=loc_names,
        elapsed_minutes=6.0,
        start_player_location_id="Z",
        new_player_location_id="Z",
    )
    assert any(ev.kind == "rerouted" for ev in detour_evs)
    assert loc_detour == "C"
    assert detour_plan.in_transit is True
    assert detour_plan.waypoints == ["C", "B"]

    # Delete target B cleanly -> status='blocked', zero KeyError
    loc_blk, blk_plan, blk_evs = advance_movement_plan(
        unit_kind="party",
        unit_id="p_1",
        unit_name="Scouts",
        party_id="p_1",
        character_id=None,
        current_location_id=loc_detour,
        plan=detour_plan,
        edges=detour_edges,
        valid_location_ids={"A", "C"},
        location_names=loc_names,
        elapsed_minutes=5.0,
        start_player_location_id="Z",
        new_player_location_id="Z",
    )
    assert loc_blk == "C"
    assert blk_plan.status == "blocked"
    assert blk_plan.in_transit is False
    assert any(ev.kind == "blocked" for ev in blk_evs)


# ---------------------------------------------------------------------------
# 3. Full Clerk + Remote Whisper Merge + in_transit Exclusion + Arrival Cues
# ---------------------------------------------------------------------------


async def test_phase5_solo_and_party_stepping_whisper_merge_and_turn_n1_cues(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = seed_user(empty_repo)
    world, locs = seed_linear_world(
        empty_repo,
        owner_id=user.id,
        names=("Hub", "Crossroad", "VaultDoor"),
    )
    hub, crossroad, vault_door = locs
    kira = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Kira")
    solis = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Solis")

    camp = empty_repo.create_campaign(
        name="Offscreen Merge",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, solis.id],
        character_locations={kira.id: hub.id, solis.id: vault_door.id},
        owner_id=user.id,
    )

    # Give Solis a solo route VaultDoor -> Crossroad -> Hub (140m/leg => 2m/leg => 4m total)
    empty_repo.update_character_movement_plan(
        camp.id,
        solis.id,
        target_location_ids=[hub.id],
        owner_id=user.id,
    )

    # Stub LLM calls for Phase 5 clerk via llm_client.complete_structured
    world_elapsed_to_return = 1

    async def mock_clerk_llm(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=world_elapsed_to_return, transition_type="stay")
        if response_model is CharacterAgentDelta:
            return CharacterAgentDelta(mood_label="Steady")
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", mock_clerk_llm)

    # Turn 1: 5m elapses AND player sends @Solis remote comm whisper simultaneously
    bundle1 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    parent1 = bundle1.active_branch_turns[-1]
    t1_id = "turn_t1_whisper"
    turn1 = empty_repo.save_turn_node(
        turn_id=t1_id,
        campaign_id=camp.id,
        parent_turn_id=parent1.id,
        depth_index=1,
        user_message="@Solis Hold the line while I check the scanner.",
        actor_id=kira.id,
        raw_prose="Kira nods while the comm crackles.",
        cognition=CognitionBlock(feeling="Alert", want="Wait", plan="Listen"),
        pre_turn=PreTurnAnalysis(active_speaker_id=kira.id, speaker_order=[kira.id]),
        world_snapshot=WorldStateSnapshot(
            turn_id=t1_id,
            world_timestamp=parent1.world_snapshot.world_timestamp,
            active_location_id=hub.id,
            scene_flags=[],
            campaign_elapsed_minutes=parent1.world_snapshot.campaign_elapsed_minutes,
            visited_location_ids=parent1.world_snapshot.visited_location_ids,
            parties=[],
        ),
        character_state=parent1.character_states[kira.id].model_copy(update={"turn_id": t1_id}),
        extra_character_states=[parent1.character_states[solis.id].model_copy(update={"turn_id": t1_id})],
        recalled_items=[],
    )

    await phase5_clerk.run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        completed_turn=turn1,
        character=kira,
        active_location=hub,
        neighbors=bundle1.neighbor_locations,
        all_participants=[kira, solis],
        present_characters=[kira],
    )

    b_after_t1 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    solis_st1 = b_after_t1.character_states[solis.id]
    # Solis received remote whisper CARE update AND stepped into in_transit on VaultDoor -> Crossroad!
    assert solis_st1.movement_plan is not None
    assert solis_st1.movement_plan.in_transit is True
    assert solis_st1.movement_plan.waypoints == [vault_door.id, crossroad.id, hub.id]
    assert solis_st1.care_state is not None
    assert pytest.approx(solis_st1.care_state.state_elapsed_minutes, abs=1e-2) == 1.0

    # Phase 5 retry check: restore_turn_canonical_states + re-run preserves movement_plan & state!
    empty_repo.restore_turn_canonical_states(
        turn_id=t1_id,
        character_states=[
            parent1.character_states[kira.id].model_copy(update={"turn_id": t1_id}),
            parent1.character_states[solis.id].model_copy(update={"turn_id": t1_id}),
        ],
    )
    b_restored = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    assert b_restored.character_states[solis.id].movement_plan is not None
    assert b_restored.character_states[solis.id].movement_plan.in_transit is False

    # Re-run Phase 5 Clerk for t1_id cleanly
    turn1_rerun = empty_repo.get_turn_node(t1_id)
    await phase5_clerk.run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        completed_turn=turn1_rerun,
        character=kira,
        active_location=hub,
        neighbors=bundle1.neighbor_locations,
        all_participants=[kira, solis],
        present_characters=[kira],
    )

    # Universal in_transit presence check if player happens to teleport to VaultDoor while Solis is in transit
    b_tele = empty_repo.override_campaign_location(camp.id, vault_door.id, owner_id=user.id)
    assert solis.id not in b_tele.present_character_ids
    leaf_tele = b_tele.active_branch_turns[-1]
    assert was_character_present_on_turn(leaf_tele, solis.id) is False
    # Teleport back to Hub and verify Turn 2 completes Solis's remaining 3m (1m->Crossroad + 2m->Hub) -> interception!
    empty_repo.override_campaign_location(camp.id, hub.id, owner_id=user.id)
    b_ready = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    parent2 = b_ready.active_branch_turns[-1]

    world_elapsed_to_return = 4
    t2_id = "turn_t2_arrive"
    turn2 = empty_repo.save_turn_node(
        turn_id=t2_id,
        campaign_id=camp.id,
        parent_turn_id=parent2.id,
        depth_index=parent2.depth_index + 1,
        user_message="Waiting quietly.",
        actor_id=kira.id,
        raw_prose="Minutes tick by.",
        cognition=CognitionBlock(feeling="Calm", want="Wait", plan="Stand by"),
        pre_turn=PreTurnAnalysis(active_speaker_id=kira.id, speaker_order=[kira.id]),
        world_snapshot=WorldStateSnapshot(
            turn_id=t2_id,
            world_timestamp=parent2.world_snapshot.world_timestamp,
            active_location_id=hub.id,
            scene_flags=[],
            campaign_elapsed_minutes=parent2.world_snapshot.campaign_elapsed_minutes,
            visited_location_ids=parent2.world_snapshot.visited_location_ids,
            parties=[],
        ),
        character_state=parent2.character_states[kira.id].model_copy(update={"turn_id": t2_id}),
        extra_character_states=[parent2.character_states[solis.id].model_copy(update={"turn_id": t2_id})],
        recalled_items=[],
    )
    await phase5_clerk.run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        completed_turn=turn2,
        character=kira,
        active_location=hub,
        neighbors=b_ready.neighbor_locations,
        all_participants=[kira, solis],
        present_characters=[kira],
    )

    b_after_t2 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    solis_st2 = b_after_t2.character_states[solis.id]
    assert solis_st2.current_location_id == hub.id
    assert solis_st2.movement_plan is not None
    assert solis_st2.movement_plan.status == "paused_on_scene"
    assert solis_st2.movement_plan.in_transit is False
    assert solis.id in b_after_t2.present_character_ids
    ped2 = b_after_t2.active_branch_turns[-1].post_turn.party_event_delta
    assert ped2 is not None
    assert any(ev.kind == "arrived_at_player_location" and ev.unit_kind == "solo" for ev in ped2.movement_events)
    assert all("party" not in n.lower() for n in ped2.notes)

    # Turn N+1 <recent_arrivals> cue in BOTH Zone 4 AND Phase 3 Cognition
    z4_msgs = assemble_four_zone_messages(
        world=world,
        character=kira,
        branch_turns=b_after_t2.active_branch_turns,
        episodic_chunks=[],
        active_location=hub,
        neighbors=b_after_t2.neighbor_locations,
        recalled_items=[],
        pre_turn=PreTurnAnalysis(active_speaker_id=kira.id, speaker_order=[kira.id]),
        user_message="Look toward the door.",
        present_characters=[kira, solis],
    )
    assert "<recent_arrivals>" in z4_msgs[-1]["content"]
    assert "Solis just arrived at Hub" in z4_msgs[-1]["content"]
    assert "party" not in z4_msgs[-1]["content"].lower().split("<recent_arrivals>")[1].split("</recent_arrivals>")[0]

    captured_cognition_prompts: list[str] = []

    async def mock_cog_llm(messages: list[dict[str, str]], response_model: Any, **_: Any) -> Any:
        captured_cognition_prompts.append(messages[-1]["content"])
        return CognitionBlock(feeling="Alert", want="Greet", plan="Nod")

    monkeypatch.setattr(llm_client, "complete_structured", mock_cog_llm)
    await run_character_cognition_agent(
        user_message="Look toward the door.",
        character=kira,
        world=world,
        role="primary_speaker",
        previous_state=b_after_t2.character_states[kira.id],
        active_location=hub,
        neighbors=b_after_t2.neighbor_locations,
        shared_scene_items=[],
        character_recalled_items=[],
        pre_turn=PreTurnAnalysis(active_speaker_id=kira.id, speaker_order=[kira.id]),
        co_present_characters=[solis],
        recent_arrivals_cue="<recent_arrivals>\n- Solis just arrived at Hub (from Crossroad).\n</recent_arrivals>",
    )
    assert captured_cognition_prompts and "<recent_arrivals>" in captured_cognition_prompts[0]


# ---------------------------------------------------------------------------
# 4. Lifecycle Rules: Player Join/Leave, 2->1 Split, Disband, Teleports
# ---------------------------------------------------------------------------


def test_lifecycle_join_leave_splits_disband_and_teleports(
    empty_repo: CantinaRepository,
) -> None:
    user = seed_user(empty_repo)
    world, locs = seed_linear_world(empty_repo, owner_id=user.id, names=("Hub", "Alley", "Market"))
    hub, alley, market = locs
    kira = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Kira")
    nyx = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Nyx")
    vik = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Viktor")

    camp = empty_repo.create_campaign(
        name="Lifecycle",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, nyx.id, vik.id],
        character_locations={kira.id: hub.id, nyx.id: alley.id, vik.id: alley.id},
        owner_id=user.id,
    )

    # 1) Solo joins player party -> pauses plan in player party; OOC player teleport alone resumes it
    empty_repo.update_character_movement_plan(
        camp.id,
        kira.id,
        target_location_ids=[market.id],
        owner_id=user.id,
    )
    solo_plan = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id).character_states[kira.id].movement_plan
    assert solo_plan is not None
    joined_plans_out: dict[str, MovementPlan | None] = {}
    parties_joined, end_locs, _ = resolve_phase5_spatial_and_parties(
        prior_parties=[],
        start_location_id=hub.id,
        new_player_location_id=hub.id,
        all_character_locations={kira.id: hub.id, nyx.id: alley.id, vik.id: alley.id},
        cognitions={
            kira.id: CognitionBlock(
                feeling="Willing",
                want="Join",
                plan="Follow",
                party_invite_decision="accept",
            )
        },
        char_deltas={},
        valid_neighbor_ids={alley.id},
        is_narrator_turn=False,
        party_action=PartyActionSpec(kind="invite", target_character_ids=[kira.id]),
        turn_id="t_join",
        name_map={kira.id: "Kira"},
        prior_char_movement_plans={kira.id: solo_plan},
        updated_char_plans_out=joined_plans_out,
        edges=world.edges,
        valid_location_ids={hub.id, alley.id, market.id},
    )
    assert len(parties_joined) == 1
    assert joined_plans_out[kira.id] is not None
    assert joined_plans_out[kira.id].status == "paused_in_player_party"

    # Leave player party via kick -> auto-resumes paused_on_scene/moving cleanly
    left_plans_out: dict[str, MovementPlan | None] = {}
    parties_after_leave, _, _ = resolve_phase5_spatial_and_parties(
        prior_parties=parties_joined,
        start_location_id=hub.id,
        new_player_location_id=alley.id,
        all_character_locations={kira.id: hub.id, nyx.id: alley.id, vik.id: alley.id},
        cognitions={kira.id: CognitionBlock(feeling="Okay", want="Stay", plan="Move", travel_intent="stay_behind")},
        char_deltas={},
        valid_neighbor_ids={alley.id},
        is_narrator_turn=False,
        party_action=PartyActionSpec(kind="leave"),
        turn_id="t_leave",
        name_map={kira.id: "Kira"},
        prior_char_movement_plans={kira.id: joined_plans_out[kira.id]},
        updated_char_plans_out=left_plans_out,
        edges=world.edges,
        valid_location_ids={hub.id, alley.id, market.id},
    )
    assert parties_after_leave == []
    assert left_plans_out[kira.id] is not None
    assert left_plans_out[kira.id].status == "moving"

    # 2) create_npc_party with inherit_leader_movement_plan preserves & pauses member solo plans in NPC party
    empty_repo.update_character_movement_plan(camp.id, nyx.id, target_location_ids=[market.id], owner_id=user.id)
    empty_repo.update_character_movement_plan(camp.id, vik.id, target_location_ids=[market.id], owner_id=user.id)
    b_npc = empty_repo.create_npc_party(
        camp.id,
        [nyx.id, vik.id],
        name="Pair",
        inherit_leader_movement_plan=True,
        owner_id=user.id,
    )
    npc_party = next(p for p in b_npc.current_world_snapshot.parties if USER_PARTY_MEMBER_ID not in p.member_ids)
    assert npc_party.movement_plan is not None
    assert npc_party.movement_plan.target_location_ids == [market.id]
    assert b_npc.character_states[nyx.id].movement_plan is not None
    assert b_npc.character_states[nyx.id].movement_plan.status == "paused_in_npc_party"
    assert b_npc.character_states[vik.id].movement_plan is not None
    assert b_npc.character_states[vik.id].movement_plan.status == "paused_in_npc_party"

    # 3) 2 -> 1 partial split via override_character_location resumes remaining solo NPC's schedule
    b_split = empty_repo.override_character_location(camp.id, nyx.id, market.id, owner_id=user.id)
    assert [p for p in b_split.current_world_snapshot.parties if USER_PARTY_MEMBER_ID not in p.member_ids] == []
    assert b_split.character_states[vik.id].movement_plan is not None
    assert b_split.character_states[vik.id].movement_plan.target_location_ids == [market.id]
    assert b_split.character_states[vik.id].movement_plan.status != "paused_in_npc_party"

    # 4) Explicit OOC Disband clears party plan cleanly (does NOT copy [hub.id]) and unpauses member schedules (None if none prior)
    empty_repo.update_character_movement_plan(camp.id, nyx.id, clear=True, owner_id=user.id)
    b_moved = empty_repo.override_character_location(camp.id, nyx.id, alley.id, owner_id=user.id)
    assert b_moved.character_states[nyx.id].movement_plan is None
    b_npc2 = empty_repo.create_npc_party(
        camp.id,
        [nyx.id, vik.id],
        name="Pair2",
        movement_plan_spec={"target_location_ids": [hub.id]},
        owner_id=user.id,
    )
    pid2 = b_npc2.current_world_snapshot.parties[-1].id
    b_disbanded = empty_repo.disband_party(camp.id, pid2, owner_id=user.id)
    assert b_disbanded.current_world_snapshot.parties == []
    assert b_disbanded.character_states[nyx.id].movement_plan is None
    assert b_disbanded.character_states[vik.id].movement_plan is not None
    assert b_disbanded.character_states[vik.id].movement_plan.target_location_ids == [market.id]
    assert b_disbanded.character_states[vik.id].movement_plan.status != "paused_in_npc_party"

    # 5) Player OOC teleport onto a stationary moving solo NPC pauses it (paused_on_scene)
    empty_repo.update_character_movement_plan(camp.id, nyx.id, target_location_ids=[hub.id], owner_id=user.id)
    b_paused = empty_repo.override_campaign_location(camp.id, alley.id, owner_id=user.id)
    assert b_paused.character_states[nyx.id].movement_plan is not None
    assert b_paused.character_states[nyx.id].movement_plan.status == "paused_on_scene"


# ---------------------------------------------------------------------------
# 5. HTTP 403/422, CoW Revealed Edge Pairs, Server Masking, GM Talk/Tools & .zcc
# ---------------------------------------------------------------------------


async def test_api_spoiler_gating_cow_edges_masking_and_zcc_round_trip(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    client, empty_repo, _ = api_env
    headers, owner_id, _ = api_user_factory("mover_owner", role="admin")

    world = seed_world(
        empty_repo,
        owner_id=owner_id,
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Hub",
                summary="Main hub",
                description="Starting hub.",
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="street",
                name="Street",
                summary="Back street",
                description="Rainy street.",
            ),
            LocationNodeDraft(
                key="sanctum",
                name="SecretSanctum",
                summary="Hidden sanctum",
                description="Classified.",
            ),
        ],
        edges=[
            LocationEdgeDraft(from_key="hub", to_key="street", direction_label="East", compass_direction="E", distance_meters=350),
            LocationEdgeDraft(from_key="street", to_key="hub", direction_label="West", compass_direction="W", distance_meters=350),
            LocationEdgeDraft(from_key="street", to_key="sanctum", direction_label="Hidden", compass_direction="E", distance_meters=350, is_secret=True),
            LocationEdgeDraft(from_key="sanctum", to_key="street", direction_label="Hidden Back", compass_direction="W", distance_meters=350, is_secret=True),
        ],
    )
    hub, street, sanctum = world.locations
    sec_edge = next(e for e in world.edges if e.is_secret and e.from_location_id == street.id)
    kira = seed_character(empty_repo, owner_id=owner_id, world_id=world.id, name="Kira")
    solis = seed_character(empty_repo, owner_id=owner_id, world_id=world.id, name="Solis")

    camp = empty_repo.create_campaign(
        name="Secret Mask",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, solis.id],
        character_locations={kira.id: hub.id, solis.id: street.id},
        owner_id=owner_id,
    )

    # Player Mode (unlock_lore=False): targeting SecretSanctum returns 403
    res_403_target = client.patch(
        f"/api/campaigns/{camp.id}/characters/{solis.id}/movement-plan",
        headers=headers,
        json={"target_location_ids": [sanctum.id]},
    )
    assert res_403_target.status_code == 403

    # Player Mode: known_secret_links override returns 403
    res_403_ov = client.patch(
        f"/api/campaigns/{camp.id}/characters/{solis.id}/movement-plan",
        headers=headers,
        json={
            "target_location_ids": [hub.id],
            "known_secret_links": [{"from_location_id": street.id, "to_location_id": sanctum.id, "bidirectional": True}],
        },
    )
    assert res_403_ov.status_code == 403

    # Structural errors return 422
    res_422_unknown = client.patch(
        f"/api/campaigns/{camp.id}/characters/{solis.id}/movement-plan",
        headers=headers,
        json={"target_location_ids": ["nonexistent_loc"]},
    )
    assert res_422_unknown.status_code == 422

    res_422_loop = client.patch(
        f"/api/campaigns/{camp.id}/characters/{solis.id}/movement-plan",
        headers=headers,
        json={"target_location_ids": [hub.id, hub.id], "loop": True},
    )
    assert res_422_loop.status_code == 422

    # GM Mode creates secret route for Solis -> Street -> SecretSanctum, steps halfway into Street->SecretSanctum
    client.patch(
        f"/api/campaigns/{camp.id}/world-settings",
        headers=headers,
        json={"unlock_lore": True},
    )
    res_gm_set = client.patch(
        f"/api/campaigns/{camp.id}/characters/{solis.id}/movement-plan",
        headers=headers,
        json={
            "target_location_ids": [sanctum.id],
            "known_secret_links": [{"from_location_id": street.id, "to_location_id": sanctum.id, "bidirectional": True}],
        },
    )
    assert res_gm_set.status_code == 200

    # Simulate partial transit along Street -> SecretSanctum via bundle turn delta check
    b_gm = empty_repo.get_campaign_state_bundle(camp.id, owner_id=owner_id)
    solis_plan = b_gm.character_states[solis.id].movement_plan
    assert solis_plan is not None
    solis_transit_plan = solis_plan.model_copy(
        update={"in_transit": True, "leg_elapsed_minutes": 2.0, "waypoints": [street.id, sanctum.id]}
    )
    leaf = b_gm.active_branch_turns[-1]
    t_mid_id = "turn_secret_mid"
    from app.schemas.party import MovementEvent, PartyEventDelta

    empty_repo.save_turn_node(
        turn_id=t_mid_id,
        campaign_id=camp.id,
        parent_turn_id=leaf.id,
        depth_index=1,
        user_message="Looking around Hub.",
        actor_id=kira.id,
        raw_prose="All quiet.",
        cognition=CognitionBlock(feeling="Neutral", want="Watch", plan="Wait"),
        pre_turn=PreTurnAnalysis(active_speaker_id=kira.id, speaker_order=[kira.id]),
        world_snapshot=WorldStateSnapshot(
            turn_id=t_mid_id,
            world_timestamp=leaf.world_snapshot.world_timestamp,
            active_location_id=hub.id,
            scene_flags=[],
            campaign_elapsed_minutes=leaf.world_snapshot.campaign_elapsed_minutes + 2,
            visited_location_ids=leaf.world_snapshot.visited_location_ids,
            parties=[],
        ),
        character_state=leaf.character_states[kira.id].model_copy(update={"turn_id": t_mid_id}),
        extra_character_states=[
            leaf.character_states[solis.id].model_copy(
                update={"turn_id": t_mid_id, "movement_plan": solis_transit_plan}
            )
        ],
        recalled_items=[],
        post_turn=PostTurnStateDelta(
            elapsed_minutes=2,
            party_event_delta=PartyEventDelta(
                movement_events=[
                    MovementEvent(
                        unit_kind="solo",
                        unit_id=solis.id,
                        unit_name="Solis",
                        character_id=solis.id,
                        kind="in_transit",
                        from_location_id=street.id,
                        to_location_id=sanctum.id,
                        next_waypoint_id=sanctum.id,
                        progress_ratio=0.4,
                        note="Solis is in transit toward SecretSanctum.",
                    )
                ]
            ),
        ),
    )

    # Toggle back to Player Mode (unlock_lore=False): verify complete masking across bundle, delta, GM Talk & GM Tools
    client.patch(
        f"/api/campaigns/{camp.id}/world-settings",
        headers=headers,
        json={"unlock_lore": False},
    )
    masked_bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=owner_id)
    masked_solis_plan = masked_bundle.character_states[solis.id].movement_plan
    assert masked_solis_plan is not None
    assert masked_solis_plan.known_secret_links == []
    assert masked_solis_plan.waypoints == [street.id]  # SecretSanctum truncated!
    assert masked_solis_plan.in_transit is True

    masked_hist_ev = masked_bundle.active_branch_turns[-1].post_turn.party_event_delta.movement_events[0]
    assert masked_hist_ev.next_waypoint_id is None
    assert sanctum.id not in masked_hist_ev.to_location_id
    assert "SecretSanctum" not in masked_hist_ev.note

    masked_delta = empty_repo.get_campaign_turn_delta(camp.id, owner_id=owner_id)
    delta_ev = masked_delta.turn.post_turn.party_event_delta.movement_events[0]
    assert delta_ev.next_waypoint_id is None
    assert "SecretSanctum" not in delta_ev.note

    gm_ctx = await build_gm_context_and_messages(
        empty_repo,
        campaign_id=camp.id,
        owner_id=owner_id,
        user_message="Where is Solis?",
        mentions=[],
        working_memory_turns=8,
        context_size=8192,
        gm_max_tokens=512,
        resolved_prompts=dict(FACTORY_DEFAULT_PROMPTS),
    )
    assert gm_ctx.bundle is not None
    assert "SecretSanctum" not in gm_ctx.messages[0]["content"]
    tool_res, _, _ = await execute_gm_tool(
        empty_repo,
        bundle=gm_ctx.bundle,
        vis=_compute_branch_visibility(gm_ctx.bundle),
        base_world_ids={hub.id, street.id, sanctum.id},
        call=LlmToolCall(
            id="tc_solis",
            name="get_campaign_entity",
            arguments={"kind": "character", "query": solis.id},
        ),
        emitted_proposals=[],
    )
    assert tool_res["movement_plan"]["waypoints"] == [street.id]
    assert tool_res["movement_plan"]["known_secret_links"] == []

    # Reveal sec_edge in GM Mode, switch back to Player Mode, and verify CoW edge ID replacement
    # via revealed_edge_pairs + Player Mode target routing + .zcc round-trip ID remapping!
    client.patch(
        f"/api/campaigns/{camp.id}/world-settings",
        headers=headers,
        json={"unlock_lore": True},
    )
    empty_repo.toggle_campaign_edge_reveal(camp.id, sec_edge.id, revealed=True, owner_id=owner_id)
    client.patch(
        f"/api/campaigns/{camp.id}/world-settings",
        headers=headers,
        json={"unlock_lore": False},
    )

    rev_bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=owner_id)
    rev_ids = rev_bundle.current_world_snapshot.revealed_edge_ids
    rev_pairs = resolve_revealed_edge_pairs(rev_bundle.visible_edges, rev_ids)
    cow_edges = [
        e.model_copy(update={"id": f"cow_{i}_{e.id}"})
        for i, e in enumerate(rev_bundle.visible_edges)
    ]
    cow_reachable = compute_non_secret_reachable_location_ids(
        rev_bundle.visible_locations,
        cow_edges,
        start_location_id=hub.id,
        revealed_edge_ids=rev_ids,
        revealed_edge_pairs=rev_pairs,
    )
    assert sanctum.id in cow_reachable

    res_cow_ok = client.patch(
        f"/api/campaigns/{camp.id}/characters/{solis.id}/movement-plan",
        headers=headers,
        json={"target_location_ids": [sanctum.id]},
    )
    assert res_cow_ok.status_code == 200

    # .zcc export & re-import round-trip remaps IDs cleanly
    res_exp = client.post(
        f"/api/export/campaign/{camp.id}",
        headers=headers,
        json={"timeline_scope": "full", "strip_bookmark_comments": False},
    )
    assert res_exp.status_code == 200
    assert zipfile.is_zipfile(io.BytesIO(res_exp.content))

    res_ins = client.post(
        "/api/import/inspect",
        headers=headers,
        files={"file": ("campaign.zcc", res_exp.content, "application/octet-stream")},
    )
    assert res_ins.status_code == 200
    res_imp = client.post(
        "/api/import/commit",
        headers=headers,
        json={
            "staged_token": res_ins.json()["staged_token"],
            "import_campaign_assets_as_standalone": False,
        },
    )
    assert res_imp.status_code == 200
    imp_camps = [c for c in empty_repo.list_campaigns(owner_id=owner_id) if c.id != camp.id]
    assert len(imp_camps) == 1
    imp_camp_id = imp_camps[0].id
    imp_bundle = empty_repo.get_campaign_state_bundle(imp_camp_id, owner_id=owner_id)
    imp_solis = next(c for c in imp_bundle.character_records.values() if c.name == "Solis")
    imp_sanctum = next(l for l in imp_bundle.visible_locations if l.name == "SecretSanctum")
    imp_plan = imp_bundle.character_states[imp_solis.id].movement_plan
    assert imp_plan is not None
    assert imp_plan.target_location_ids == [imp_sanctum.id]
    imp_ev = imp_bundle.active_branch_turns[-1].post_turn.party_event_delta.movement_events[0]
    assert imp_ev.unit_kind == "solo"
    assert imp_ev.unit_id == imp_solis.id
    assert imp_ev.character_id == imp_solis.id


# ---------------------------------------------------------------------------
# 6. Adversarial Audit Hardening Regressions
# ---------------------------------------------------------------------------


def test_adversarial_masking_cycle_wrap_zone4_and_oracle_guards(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    client, empty_repo, _ = api_env
    headers, owner_id, _ = api_user_factory("adv_owner", role="admin")

    world = seed_world(
        empty_repo,
        owner_id=owner_id,
        locations=[
            LocationNodeDraft(key="hub", name="Hub", summary="Hub", description="Hub.", is_starting_location=True),
            LocationNodeDraft(key="street", name="Street", summary="Street", description="Street."),
            LocationNodeDraft(key="sec1", name="SecretWing1", summary="Wing 1", description="W1."),
            LocationNodeDraft(key="sec2", name="SecretWing2", summary="Wing 2", description="W2."),
        ],
        edges=[
            LocationEdgeDraft(from_key="hub", to_key="street", direction_label="E", compass_direction="E", distance_meters=140),
            LocationEdgeDraft(from_key="street", to_key="sec1", direction_label="S1", compass_direction="E", distance_meters=140, is_secret=True),
            LocationEdgeDraft(from_key="sec1", to_key="sec2", direction_label="S2", compass_direction="E", distance_meters=140, is_secret=False),
        ],
    )
    hub, street, sec1, sec2 = world.locations
    kira = seed_character(empty_repo, owner_id=owner_id, world_id=world.id, name="Kira")
    solis = seed_character(empty_repo, owner_id=owner_id, world_id=world.id, name="Solis")
    vega = seed_character(empty_repo, owner_id=owner_id, world_id=world.id, name="Vega")

    # 1. [A, B, A] cyclic wrap does not stall on duplicate stop index
    plan_aba = build_movement_plan(
        current_location_id=hub.id,
        target_location_ids=[hub.id, street.id, hub.id],
        edges=world.edges,
        valid_location_ids={l.id for l in world.locations},
        loop=True,
    )
    assert plan_aba.waypoints == [hub.id, street.id]

    # 2. Multi-hop moved event & intra-secret-wing plans are fully masked in Player Mode
    reachable = compute_non_secret_reachable_location_ids(
        world.locations,
        world.edges,
        start_location_id=hub.id,
        revealed_edge_ids=(),
    )
    raw_wing_plan = MovementPlan(
        target_location_ids=[street.id, sec2.id],
        waypoints=[sec1.id, sec2.id],
        known_secret_links=[MovementLinkOverride(from_location_id=street.id, to_location_id=sec1.id)],
        bypass_blocked_links=[MovementLinkOverride(from_location_id=sec1.id, to_location_id=sec2.id)],
        status="blocked",
        status_reason=f"Target location '{sec2.id}' no longer exists.",
    )
    masked_wing = mask_movement_plan_for_player(
        raw_wing_plan,
        edges=world.edges,
        revealed_edge_ids=(),
        non_secret_reachable_ids=reachable,
    )
    assert masked_wing is not None
    assert masked_wing.target_location_ids == [street.id]
    assert masked_wing.waypoints == []
    assert masked_wing.known_secret_links == []
    assert masked_wing.bypass_blocked_links == []
    assert masked_wing.status_reason == "Route currently blocked."

    multi_hop_ev = MovementEvent(
        unit_kind="solo",
        unit_id=solis.id,
        unit_name="Solis",
        character_id=solis.id,
        kind="moved",
        from_location_id=hub.id,
        to_location_id=sec2.id,
        note="Solis moved to SecretWing2.",
    )
    masked_evs = mask_movement_events_for_player(
        [multi_hop_ev],
        edges=world.edges,
        revealed_edge_ids=(),
        non_secret_reachable_ids=reachable,
    )
    assert masked_evs[0].to_location_id == hub.id
    assert "SecretWing2" not in masked_evs[0].note

    # 3. Zone 4 <active_parties> excludes in_transit NPC parties at active location
    transit_party = PartyRecord(
        id="p_transit",
        name="Outriders",
        member_ids=[solis.id, vega.id],
        leader_id=solis.id,
        location_id=hub.id,
        movement_plan=MovementPlan(
            target_location_ids=[street.id],
            waypoints=[hub.id, street.id],
            in_transit=True,
            leg_elapsed_minutes=1.0,
        ),
    )
    zone4_block = render_zone4_party_and_movement_blocks(
        active_location_id=hub.id,
        active_location_name=hub.name,
        active_parties=[transit_party],
        pre_turn=PreTurnAnalysis(active_speaker_id=kira.id, speaker_order=[kira.id]),
        present_characters=[kira],
        character_name_map={kira.id: "Kira", solis.id: "Solis", vega.id: "Vega"},
    )
    assert "Outriders" not in zone4_block

    # 4. Oracle guards, bookmark masking, override_character_location unpause & create_npc_party checks
    camp = empty_repo.create_campaign(
        name="Audit Guard Camp",
        world_id=world.id,
        character_id=kira.id,
        character_ids=[kira.id, solis.id, vega.id],
        character_locations={kira.id: hub.id, solis.id: street.id, vega.id: street.id},
        owner_id=owner_id,
    )

    # known_secret_links with nonexistent location ID returns 403 (not 422 oracle) in Player Mode
    res_no_oracle = client.patch(
        f"/api/campaigns/{camp.id}/characters/{solis.id}/movement-plan",
        headers=headers,
        json={
            "target_location_ids": [hub.id],
            "known_secret_links": [{"from_location_id": "fake_a", "to_location_id": "fake_b", "bidirectional": True}],
        },
    )
    assert res_no_oracle.status_code == 403

    # bypass_blocked_links referencing secret-gated room returns 403 in Player Mode
    res_bypass_secret = client.patch(
        f"/api/campaigns/{camp.id}/characters/{solis.id}/movement-plan",
        headers=headers,
        json={
            "target_location_ids": [hub.id],
            "bypass_blocked_links": [{"from_location_id": street.id, "to_location_id": sec1.id, "bidirectional": True}],
        },
    )
    assert res_bypass_secret.status_code == 403

    # Bookmark endpoint masks secret movement state in Player Mode
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": True})
    client.patch(
        f"/api/campaigns/{camp.id}/characters/{solis.id}/movement-plan",
        headers=headers,
        json={
            "target_location_ids": [sec1.id],
            "known_secret_links": [{"from_location_id": street.id, "to_location_id": sec1.id, "bidirectional": True}],
        },
    )
    leaf = empty_repo.get_campaign_state_bundle(camp.id, owner_id=owner_id).active_branch_turns[-1]
    t_bm_id = "turn_bm_mask"
    empty_repo.save_turn_node(
        turn_id=t_bm_id,
        campaign_id=camp.id,
        parent_turn_id=leaf.id,
        depth_index=1,
        user_message="Hold.",
        actor_id=kira.id,
        raw_prose="Waiting.",
        cognition=CognitionBlock(feeling="Calm", want="Wait", plan="Wait"),
        pre_turn=PreTurnAnalysis(active_speaker_id=kira.id, speaker_order=[kira.id]),
        world_snapshot=WorldStateSnapshot(
            turn_id=t_bm_id,
            world_timestamp=leaf.world_snapshot.world_timestamp,
            active_location_id=hub.id,
            scene_flags=[],
            campaign_elapsed_minutes=leaf.world_snapshot.campaign_elapsed_minutes,
            visited_location_ids=leaf.world_snapshot.visited_location_ids,
            parties=[],
        ),
        character_state=leaf.character_states[kira.id].model_copy(update={"turn_id": t_bm_id}),
        extra_character_states=[leaf.character_states[solis.id].model_copy(update={"turn_id": t_bm_id})],
        recalled_items=[],
    )
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": False})
    res_bm = client.patch(
        f"/api/campaigns/{camp.id}/turns/{t_bm_id}/bookmark",
        headers=headers,
        json={"is_bookmarked": True},
    )
    assert res_bm.status_code == 200
    bm_solis_plan = res_bm.json()["character_states"][solis.id]["movement_plan"]
    assert bm_solis_plan["known_secret_links"] == []
    assert bm_solis_plan["target_location_ids"] == []

    # 5. Player Mode cannot inherit a leader's secret route via POST /parties
    res_inherit_403 = client.post(
        f"/api/campaigns/{camp.id}/parties",
        headers=headers,
        json={"member_ids": [solis.id, vega.id], "inherit_leader_movement_plan": True},
    )
    assert res_inherit_403.status_code == 403

    # Clear secret route, set public route on Vega, and confirm create_npc_party elects plan holder
    client.patch(f"/api/campaigns/{camp.id}/characters/{solis.id}/movement-plan", headers=headers, json={"clear": True})
    client.patch(
        f"/api/campaigns/{camp.id}/characters/{vega.id}/movement-plan",
        headers=headers,
        json={"target_location_ids": [hub.id]},
    )
    res_inherit_ok = client.post(
        f"/api/campaigns/{camp.id}/parties",
        headers=headers,
        json={"member_ids": [solis.id, vega.id], "inherit_leader_movement_plan": True},
    )
    assert res_inherit_ok.status_code == 200
    party_created = next(p for p in res_inherit_ok.json()["current_world_snapshot"]["parties"] if USER_PARTY_MEMBER_ID not in p["member_ids"])
    assert party_created["leader_id"] == vega.id
    assert party_created["movement_plan"] is not None
    assert party_created["movement_plan"]["target_location_ids"] == [hub.id]

    # 6. override_character_location unpauses paused_in_player_party companion cleanly
    empty_repo.override_character_location(camp.id, solis.id, hub.id, owner_id=owner_id)
    empty_repo.update_character_movement_plan(camp.id, solis.id, target_location_ids=[street.id], owner_id=owner_id)
    with empty_repo._connect() as conn:
        solis_paused = empty_repo.get_campaign_state_bundle(camp.id, owner_id=owner_id).character_states[solis.id].movement_plan.model_copy(
            update={"status": "paused_in_player_party"}
        )
        cur_leaf = empty_repo.get_campaign(camp.id, owner_id=owner_id).active_leaf_turn_id
        conn.execute(
            "UPDATE character_states SET movement_plan_json = ? WHERE turn_id = ? AND character_id = ?",
            (solis_paused.model_dump_json(), cur_leaf, solis.id),
        )
        conn.commit()
    res_unpause = empty_repo.override_character_location(camp.id, solis.id, street.id, owner_id=owner_id)
    assert res_unpause.character_states[solis.id].movement_plan is not None
    assert res_unpause.character_states[solis.id].movement_plan.status in ("moving", "arrived")
