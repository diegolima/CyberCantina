"""Tests for multi-hop static fast-travel routing, SSE execution, and fall-through."""

from __future__ import annotations

from collections.abc import Callable
import json
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.db.repository import CantinaRepository
from app.engine.fast_travel import simulate_fast_travel_turn
from app.engine.fast_travel_routing import (
    FastTravelValidationError,
    MAX_FAST_TRAVEL_HOPS,
    compute_fast_travel_shortest_path,
)
from app.engine.llm_client import llm_client
from app.engine.phase3_cognition import run_phase3_multi_cognition
from app.schemas.character import ItemInstance
from app.schemas.party import (
    AppointmentAttendee,
    AppointmentEntry,
    MovementPlan,
    PartyRecord,
    RouteStop,
    USER_PARTY_MEMBER_ID,
)
from app.schemas.persona import PersonaCreatePayload, PersonaItemInstance
from app.schemas.spatial_links import MovementLinkOverride
from app.schemas.turn import PostTurnStateDelta, TurnSubmitRequest
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft, WorldGlobalRules
from tests.factories import seed_character, seed_world


def _parse_sse_events(body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for chunk in body.split("\n\n"):
        lines = [ln for ln in chunk.splitlines() if ln.strip()]
        ev_name: str | None = None
        data_line: str | None = None
        for ln in lines:
            if ln.startswith("event:"):
                ev_name = ln.split(":", 1)[1].strip()
            elif ln.startswith("data:"):
                data_line = ln.split(":", 1)[1].strip()
        if ev_name and data_line:
            events.append((ev_name, json.loads(data_line)))
    return events


def _forbid_llm_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    async def _boom(*args: Any, **kwargs: Any) -> Any:
        calls.append("called")
        raise AssertionError("LLM should not be called during clean multi-hop fast travel")

    monkeypatch.setattr(llm_client, "complete_structured", _boom)
    monkeypatch.setattr(llm_client, "complete_text", _boom)
    monkeypatch.setattr(llm_client, "complete_with_tools", _boom)
    monkeypatch.setattr(llm_client, "stream_chat", _boom)
    return calls


def _seed_graph_campaign(
    repo: CantinaRepository,
    owner_id: str,
    *,
    num_chain_nodes: int = 4,
    extra_edges: list[LocationEdgeDraft] | None = None,
    persona_inventory: list[PersonaItemInstance] | None = None,
    companion_inventory: list[str | ItemInstance] | None = None,
    bystander_loc_idx: int | None = None,
) -> dict[str, Any]:
    persona = repo.create_persona(
        PersonaCreatePayload(name="Vex Mercer", inventory=persona_inventory or []),
        owner_id=owner_id,
    )
    loc_drafts = [
        LocationNodeDraft(
            key=f"n{i}",
            name=f"Room {i}",
            summary=f"Summary {i}.",
            description=f"Description {i}.",
            is_starting_location=(i == 0),
        )
        for i in range(num_chain_nodes)
    ]
    edge_drafts = [
        LocationEdgeDraft(
            from_key=f"n{i}",
            to_key=f"n{i + 1}",
            direction_label=f"Door {i}->{i + 1}",
            reverse_direction_label=f"Door {i + 1}->{i}",
            compass_direction="E",
            distance_meters=140,  # 2m
        )
        for i in range(num_chain_nodes - 1)
    ]
    if extra_edges:
        edge_drafts.extend(extra_edges)

    world = seed_world(
        repo,
        owner_id=owner_id,
        name="Transit Graph",
        locations=loc_drafts,
        edges=edge_drafts,
        global_rules=WorldGlobalRules(
            genre="Sci-Fi",
            tone="Grounded",
            setting_overview="Interconnected station.",
            tech_or_magic_rules="Standard.",
            starting_timestamp="2026-06-15 10:00",
        ),
    )
    locs = {loc.name: loc for loc in world.locations}
    ordered_locs = [locs[f"Room {i}"] for i in range(num_chain_nodes)]

    comp = seed_character(
        repo,
        owner_id=owner_id,
        world_id=world.id,
        name="Iris Vale",
        inventory=companion_inventory or [],
    )
    bystander = seed_character(
        repo,
        owner_id=owner_id,
        world_id=world.id,
        name="Julian Cross",
    )
    camp = repo.create_campaign(
        name="Station Trek",
        world_id=world.id,
        character_id=comp.id,
        character_ids=[comp.id, bystander.id],
        character_locations={
            comp.id: ordered_locs[0].id,
            bystander.id: (
                ordered_locs[bystander_loc_idx].id
                if bystander_loc_idx is not None
                else ordered_locs[-1].id
            ),
        },
        persona_id=persona.id,
        owner_id=owner_id,
    )
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=owner_id)
    assert bundle is not None and bundle.current_persona_turn_state is not None
    root = bundle.active_branch_turns[0]
    eff_player_id = camp.persona_character_id or USER_PARTY_MEMBER_ID
    visited_ids = [loc.id for loc in ordered_locs]
    snap = root.world_snapshot.model_copy(
        update={
            "visited_location_ids": visited_ids,
            "met_character_ids": [comp.id],
            "parties": [
                PartyRecord(
                    id="party_user",
                    name="Player Party",
                    member_ids=[eff_player_id, comp.id],
                    location_id=ordered_locs[0].id,
                )
            ],
        }
    )
    updated_cstates = dict(root.character_states)
    if camp.persona_character_id and camp.persona_character_id in updated_cstates:
        pstate_cs = updated_cstates[camp.persona_character_id]
        updated_cstates[camp.persona_character_id] = pstate_cs.model_copy(
            update={
                "discovered_state": pstate_cs.discovered_state.model_copy(
                    update={
                        "visited_location_ids": visited_ids,
                        "met_character_ids": [comp.id],
                    }
                )
            }
        )
    repo.update_turn_post_clerk(
        turn_id=root.id,
        post_turn=PostTurnStateDelta(),
        updated_world_snapshot=snap,
        updated_character_state=None,
        extra_character_states=list(updated_cstates.values()),
        updated_persona_turn_state=bundle.current_persona_turn_state,
    )
    return {
        "world": world,
        "campaign": camp,
        "locs": ordered_locs,
        "comp": comp,
        "bystander": bystander,
    }


def _mutate_root_state(
    repo: CantinaRepository,
    camp_id: str,
    owner_id: str,
    *,
    mutate_snap: Callable[[Any], Any] | None = None,
    mutate_char_states: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    mutate_player_state: Callable[[Any], Any] | None = None,
) -> None:
    bundle = repo.get_campaign_state_bundle(camp_id, owner_id=owner_id)
    assert bundle is not None and bundle.current_persona_turn_state is not None
    root = bundle.active_branch_turns[-1]
    snap = mutate_snap(root.world_snapshot) if mutate_snap else root.world_snapshot
    cstates = (
        mutate_char_states(dict(root.character_states))
        if mutate_char_states
        else dict(root.character_states)
    )
    pov_id = bundle.campaign.active_pov_actor_id or bundle.campaign.persona_character_id
    if mutate_snap and pov_id and pov_id in cstates:
        pov_cs = cstates[pov_id]
        cstates[pov_id] = pov_cs.model_copy(
            update={
                "discovered_state": pov_cs.discovered_state.model_copy(
                    update={
                        "visited_location_ids": list(snap.visited_location_ids),
                        "revealed_edge_ids": list(snap.revealed_edge_ids),
                        "revealed_prop_ids": list(snap.revealed_prop_ids),
                        "met_character_ids": list(snap.met_character_ids),
                    }
                )
            }
        )
    pstate = (
        mutate_player_state(bundle.current_persona_turn_state)
        if mutate_player_state
        else bundle.current_persona_turn_state
    )
    repo.update_turn_post_clerk(
        turn_id=root.id,
        post_turn=PostTurnStateDelta(),
        updated_world_snapshot=snap,
        updated_character_state=None,
        extra_character_states=list(cstates.values()),
        updated_persona_turn_state=pstate,
    )


def test_shortest_path_metric_static_filters_and_hop_cap(
    empty_repo: CantinaRepository,
) -> None:
    """Routing optimizes travel time then hop count, obeys static rules, and enforces 32-hop cap."""
    from tests.factories import seed_user

    uid = seed_user(empty_repo, role="admin").id
    # Build 0 -> 1 -> 2 -> 3 (6m walk total) plus a fast rail 0 -> 4 -> 3 (2m rail total, 2 hops),
    # and a locked shortcut 0 -> 3 (requires escort/key) + obstacle-laden direct 0 -> 3.
    extra = [
        LocationNodeDraft(key="n4", name="Rail Hub", summary="Hub.", description="Rail."),
    ]
    persona = empty_repo.create_persona(PersonaCreatePayload(name="Tester"), owner_id=uid)
    world = seed_world(
        empty_repo,
        owner_id=uid,
        name="Routing World",
        locations=[
            LocationNodeDraft(key="n0", name="Start", summary="S", description="S", is_starting_location=True),
            LocationNodeDraft(key="n1", name="Walk1", summary="W", description="W"),
            LocationNodeDraft(key="n2", name="Walk2", summary="W", description="W"),
            LocationNodeDraft(key="n3", name="End", summary="E", description="E"),
            *extra,
            LocationNodeDraft(key="n5", name="SecretRoom", summary="Sec", description="Sec"),
            LocationNodeDraft(key="n6", name="LockedDest", summary="Lk", description="Lk"),
            LocationNodeDraft(key="n7", name="ObsRoom", summary="Obs", description="Obs"),
        ],
        edges=[
            LocationEdgeDraft(from_key="n0", to_key="n1", direction_label="E", reverse_direction_label="W", distance_meters=140),
            LocationEdgeDraft(from_key="n1", to_key="n2", direction_label="E", reverse_direction_label="W", distance_meters=140),
            LocationEdgeDraft(from_key="n2", to_key="n3", direction_label="E", reverse_direction_label="W", distance_meters=140),
            LocationEdgeDraft(from_key="n0", to_key="n4", direction_label="Rail", reverse_direction_label="Back", distance_meters=700, speed_modifier=10.0),
            LocationEdgeDraft(from_key="n4", to_key="n3", direction_label="Rail", reverse_direction_label="Back", distance_meters=700, speed_modifier=10.0),
            LocationEdgeDraft(from_key="n0", to_key="n7", direction_label="Slippery", reverse_direction_label="Back", distance_meters=70, obstacles=["slippery_stone"]),
            LocationEdgeDraft(from_key="n0", to_key="n1", direction_label="Cluttered", reverse_direction_label="Back", distance_meters=140, obstacles=["Live wire"]),
            LocationEdgeDraft(from_key="n0", to_key="n5", direction_label="Secret", reverse_direction_label="Back", distance_meters=14, is_secret=True),
            LocationEdgeDraft(from_key="n0", to_key="n6", direction_label="Gate", reverse_direction_label="Back", distance_meters=14, is_blocked=True, obstacles=["Keycard Door"]),
        ],
        global_rules=WorldGlobalRules(
            genre="Sci-Fi", tone="Terse", setting_overview="Test", tech_or_magic_rules="Std",
            starting_timestamp="2026-06-15 10:00",
        ),
    )
    by_name = {loc.name: loc for loc in world.locations}
    comp = seed_character(
        empty_repo,
        owner_id=uid,
        world_id=world.id,
        name="Escort",
        inventory=[
            ItemInstance(
                name="Master Keycard",
                unlocks_links=[
                    MovementLinkOverride(
                        from_location_id=by_name["Start"].id,
                        to_location_id=by_name["LockedDest"].id,
                        bidirectional=True,
                    )
                ],
            )
        ],
    )
    camp = empty_repo.create_campaign(
        name="C",
        world_id=world.id,
        character_id=comp.id,
        character_ids=[comp.id],
        character_locations={comp.id: by_name["Start"].id},
        persona_id=persona.id,
        owner_id=uid,
    )
    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert bundle is not None and bundle.current_persona_turn_state is not None
    visited = [by_name["Start"].id, by_name["Walk1"].id, by_name["Walk2"].id, by_name["End"].id, by_name["Rail Hub"].id, by_name["SecretRoom"].id, by_name["LockedDest"].id, by_name["ObsRoom"].id]
    snap = bundle.current_world_snapshot.model_copy(
        update={
            "visited_location_ids": visited,
            "parties": [
                PartyRecord(
                    id="party_user",
                    name="P",
                    member_ids=[USER_PARTY_MEMBER_ID, comp.id],
                    location_id=by_name["Start"].id,
                )
            ],
        }
    )

    # 1) Faster 2-hop rail route beats 3-hop walk
    route = compute_fast_travel_shortest_path(
        origin_location_id=by_name["Start"].id,
        target_location_id=by_name["End"].id,
        world=world,
        world_snapshot=snap,
        player_state=bundle.current_persona_turn_state,
        char_states=bundle.character_states,
    )
    assert [loc.id for loc in route.destinations] == [by_name["Rail Hub"].id, by_name["End"].id]
    assert route.hops == 2

    # 1b) Open passage with obstacle tags IS traversable, and equal-distance clean edge beats obstacle edge (+15% weight)
    route_obs = compute_fast_travel_shortest_path(
        origin_location_id=by_name["Start"].id,
        target_location_id=by_name["ObsRoom"].id,
        world=world,
        world_snapshot=snap,
        player_state=bundle.current_persona_turn_state,
        char_states=bundle.character_states,
    )
    assert route_obs.hops == 1
    assert route_obs.edges[0].obstacles == ["slippery_stone"]

    route_clean_pref = compute_fast_travel_shortest_path(
        origin_location_id=by_name["Start"].id,
        target_location_id=by_name["Walk1"].id,
        world=world,
        world_snapshot=snap,
        player_state=bundle.current_persona_turn_state,
        char_states=bundle.character_states,
    )
    assert route_clean_pref.edges[0].obstacles == []

    # 2) Unvisited intermediate blocks rail route -> falls back to visited walk (3 hops)
    snap_unvis_hub = snap.model_copy(
        update={"visited_location_ids": [i for i in visited if i != by_name["Rail Hub"].id]}
    )
    route_walk = compute_fast_travel_shortest_path(
        origin_location_id=by_name["Start"].id,
        target_location_id=by_name["End"].id,
        world=world,
        world_snapshot=snap_unvis_hub,
        player_state=bundle.current_persona_turn_state,
        char_states=bundle.character_states,
    )
    assert route_walk.hops == 3

    # 3) Unrevealed secret edge stays blocked statically
    with pytest.raises(FastTravelValidationError, match="No unlocked fast-travel route"):
        compute_fast_travel_shortest_path(
            origin_location_id=by_name["Start"].id,
            target_location_id=by_name["SecretRoom"].id,
            world=world,
            world_snapshot=snap,
            player_state=bundle.current_persona_turn_state,
            char_states=bundle.character_states,
        )

    # 4) Escort keycard satisfies blocked gate statically
    route_escort = compute_fast_travel_shortest_path(
        origin_location_id=by_name["Start"].id,
        target_location_id=by_name["LockedDest"].id,
        world=world,
        world_snapshot=snap,
        player_state=bundle.current_persona_turn_state,
        char_states=bundle.character_states,
    )
    assert route_escort.hops == 1

    # 5) Anti-radar: NPC occupying Rail Hub & End does NOT affect static route calculation
    occ_states = {
        **bundle.character_states,
        comp.id: bundle.character_states[comp.id].model_copy(
            update={"current_location_id": by_name["End"].id}
        ),
    }
    route_radar_free = compute_fast_travel_shortest_path(
        origin_location_id=by_name["Start"].id,
        target_location_id=by_name["End"].id,
        world=world,
        world_snapshot=snap,
        player_state=bundle.current_persona_turn_state,
        char_states=occ_states,
    )
    assert [loc.id for loc in route_radar_free.destinations] == [by_name["Rail Hub"].id, by_name["End"].id]


def test_hop_cap_32_and_pareto_feasible_alternate_branch(
    empty_repo: CantinaRepository,
) -> None:
    """Routes over 32 hops reject cleanly, while Pareto pruning preserves valid <=32-hop alternatives."""
    from tests.factories import seed_user

    uid = seed_user(empty_repo, role="admin").id
    # Build 34-node fast chain n0 -> ... -> n33 (33 hops, 1m/hop) PLUS:
    # - slow 2-hop alt n0 -> n35 -> n33 (100m/hop), so n33 uses Pareto 2-hop alt despite 33-hop chain;
    # - separate 33rd hop n32 -> n34 (not reachable via n33) which has ONLY a 33-hop route (> 32 hops).
    persona = empty_repo.create_persona(PersonaCreatePayload(name="Tester"), owner_id=uid)
    loc_drafts = [
        LocationNodeDraft(
            key=f"n{i}",
            name=f"Room {i}",
            summary=f"Summary {i}.",
            description=f"Description {i}.",
            is_starting_location=(i == 0),
        )
        for i in range(36)
    ]
    edge_drafts = [
        LocationEdgeDraft(
            from_key=f"n{i}",
            to_key=f"n{i + 1}",
            direction_label=f"Door {i}->{i + 1}",
            reverse_direction_label=f"Door {i + 1}->{i}",
            compass_direction="E",
            distance_meters=70,  # 1m
        )
        for i in range(33)
    ] + [
        LocationEdgeDraft(
            from_key="n32",
            to_key="n34",
            direction_label="DeadEnd33",
            reverse_direction_label="Back",
            distance_meters=70,  # only reachable via n0..n32->n34 = 33 hops
        ),
        LocationEdgeDraft(
            from_key="n0",
            to_key="n35",
            direction_label="Slow Detour",
            reverse_direction_label="Back",
            distance_meters=7000,  # 100m
        ),
        LocationEdgeDraft(
            from_key="n35",
            to_key="n33",
            direction_label="Detour End",
            reverse_direction_label="Back",
            distance_meters=7000,  # 100m
        ),
    ]
    world = seed_world(
        empty_repo,
        owner_id=uid,
        name="Pareto World",
        locations=loc_drafts,
        edges=edge_drafts,
        global_rules=WorldGlobalRules(
            genre="Sci-Fi",
            tone="Grounded",
            setting_overview="Long corridor.",
            tech_or_magic_rules="Standard.",
            starting_timestamp="2026-06-15 10:00",
        ),
    )
    locs = {loc.name: loc for loc in world.locations}
    ordered_locs = [locs[f"Room {i}"] for i in range(36)]
    comp = seed_character(empty_repo, owner_id=uid, world_id=world.id, name="Companion")
    camp = empty_repo.create_campaign(
        name="Pareto Trek",
        world_id=world.id,
        character_id=comp.id,
        character_ids=[comp.id],
        character_locations={comp.id: ordered_locs[0].id},
        persona_id=persona.id,
        owner_id=uid,
    )
    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert bundle is not None and bundle.current_persona_turn_state is not None
    visited = [loc.id for loc in ordered_locs]
    snap = bundle.current_world_snapshot.model_copy(
        update={"visited_location_ids": visited}
    )

    # Filter out the reverse n33 -> n32 edge so the 33rd hop n32 -> n33 is one-way and
    # n34 remains strictly 33 hops away rather than reachable backwards through n33.
    directed_world = world.model_copy(
        update={
            "edges": [
                e
                for e in world.edges
                if not (
                    e.from_location_id == ordered_locs[33].id
                    and e.to_location_id == ordered_locs[32].id
                )
            ]
        }
    )

    # n0 -> ... -> n32 succeeds (exactly 32 hops)
    r32 = compute_fast_travel_shortest_path(
        origin_location_id=ordered_locs[0].id,
        target_location_id=ordered_locs[MAX_FAST_TRAVEL_HOPS].id,
        world=directed_world,
        world_snapshot=snap,
        player_state=bundle.current_persona_turn_state,
        char_states=bundle.character_states,
    )
    assert r32.hops == MAX_FAST_TRAVEL_HOPS

    # n33 fast chain exceeds 32 hops, so Pareto search falls back to slower 2-hop alt [n35, n33]
    r_pareto = compute_fast_travel_shortest_path(
        origin_location_id=ordered_locs[0].id,
        target_location_id=ordered_locs[33].id,
        world=directed_world,
        world_snapshot=snap,
        player_state=bundle.current_persona_turn_state,
        char_states=bundle.character_states,
    )
    assert [loc.id for loc in r_pareto.destinations] == [
        ordered_locs[35].id,
        ordered_locs[33].id,
    ]
    assert r_pareto.hops == 2

    # n34 has no <=32-hop path at all -> rejects cleanly with 32-hop limit error
    with pytest.raises(FastTravelValidationError, match="32-hop"):
        compute_fast_travel_shortest_path(
            origin_location_id=ordered_locs[0].id,
            target_location_id=ordered_locs[34].id,
            world=directed_world,
            world_snapshot=snap,
            player_state=bundle.current_persona_turn_state,
            char_states=bundle.character_states,
        )


def test_equal_time_tie_breakers_and_float_sum_quantization(
    empty_repo: CantinaRepository,
) -> None:
    """Equal-time routes prefer fewer hops then smallest edge.id, even across IEEE-754 sums."""
    from tests.factories import seed_user

    uid = seed_user(empty_repo, role="admin").id
    persona = empty_repo.create_persona(PersonaCreatePayload(name="Tie"), owner_id=uid)
    world = seed_world(
        empty_repo,
        owner_id=uid,
        name="Tie World",
        locations=[
            LocationNodeDraft(key="n0", name="Start", summary="S", description="S", is_starting_location=True),
            LocationNodeDraft(key="n1", name="MidFloat", summary="M", description="M"),
            LocationNodeDraft(key="n2", name="FloatGoal", summary="G", description="G"),
            LocationNodeDraft(key="n3", name="TieA", summary="A", description="A"),
            LocationNodeDraft(key="n4", name="TieB", summary="B", description="B"),
            LocationNodeDraft(key="n5", name="EdgeIdGoal", summary="E", description="E"),
        ],
        edges=[
            # 10/70 + 60/70 == 0.9999999999999999 < 70/70 == 1.0 in IEEE-754 float arithmetic;
            # quantized comparison must tie these at 1.0m and choose the 1-hop direct edge n0->n2.
            LocationEdgeDraft(from_key="n0", to_key="n1", direction_label="F1", reverse_direction_label="B1", distance_meters=10),
            LocationEdgeDraft(from_key="n1", to_key="n2", direction_label="F2", reverse_direction_label="B2", distance_meters=60),
            LocationEdgeDraft(from_key="n0", to_key="n2", direction_label="Direct", reverse_direction_label="Back", distance_meters=70),
            # Equal time (280m = 4m total) and equal hops (2) via TieA vs TieB -> smaller edge.id wins
            LocationEdgeDraft(from_key="n0", to_key="n3", direction_label="A1", reverse_direction_label="BA1", distance_meters=140),
            LocationEdgeDraft(from_key="n3", to_key="n5", direction_label="A2", reverse_direction_label="BA2", distance_meters=140),
            LocationEdgeDraft(from_key="n0", to_key="n4", direction_label="B1", reverse_direction_label="BB1", distance_meters=140),
            LocationEdgeDraft(from_key="n4", to_key="n5", direction_label="B2", reverse_direction_label="BB2", distance_meters=140),
        ],
        global_rules=WorldGlobalRules(
            genre="Sci-Fi", tone="Grounded", setting_overview="Tie", tech_or_magic_rules="Std",
            starting_timestamp="2026-06-15 10:00",
        ),
    )
    by_name = {loc.name: loc for loc in world.locations}
    comp = seed_character(empty_repo, owner_id=uid, world_id=world.id, name="Buddy")
    camp = empty_repo.create_campaign(
        name="TieC",
        world_id=world.id,
        character_id=comp.id,
        character_ids=[comp.id],
        character_locations={comp.id: by_name["Start"].id},
        persona_id=persona.id,
        owner_id=uid,
    )
    bundle = empty_repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert bundle is not None and bundle.current_persona_turn_state is not None
    snap = bundle.current_world_snapshot.model_copy(
        update={"visited_location_ids": [loc.id for loc in world.locations]}
    )

    r_float = compute_fast_travel_shortest_path(
        origin_location_id=by_name["Start"].id,
        target_location_id=by_name["FloatGoal"].id,
        world=world,
        world_snapshot=snap,
        player_state=bundle.current_persona_turn_state,
        char_states=bundle.character_states,
    )
    assert r_float.hops == 1
    assert [loc.id for loc in r_float.destinations] == [by_name["FloatGoal"].id]

    r_tie = compute_fast_travel_shortest_path(
        origin_location_id=by_name["Start"].id,
        target_location_id=by_name["EdgeIdGoal"].id,
        world=world,
        world_snapshot=snap,
        player_state=bundle.current_persona_turn_state,
        char_states=bundle.character_states,
    )
    edge_a1 = next(
        e
        for e in world.edges
        if e.from_location_id == by_name["Start"].id and e.to_location_id == by_name["TieA"].id
    )
    edge_b1 = next(
        e
        for e in world.edges
        if e.from_location_id == by_name["Start"].id and e.to_location_id == by_name["TieB"].id
    )
    expected_mid = by_name["TieA"].id if edge_a1.id < edge_b1.id else by_name["TieB"].id
    assert r_tie.hops == 2
    assert r_tie.destinations[0].id == expected_mid


def test_multi_hop_sse_sync_blank_message_and_undo(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Clean 3-hop SSE and sync /turns persist 3 __fast_travel__ nodes with 0 LLM calls; Undo reverts 1 hop."""
    client, repo, _ = api_env
    headers, uid, _ = api_user_factory("ft_multi_clean")
    llm_calls = _forbid_llm_calls(monkeypatch)
    # 5 nodes (0..4): bystander parked at Room 4 so Room 0..3 are empty for clean 3-hop trek
    ctx = _seed_graph_campaign(repo, uid, num_chain_nodes=5, bystander_loc_idx=4)
    camp = ctx["campaign"]
    locs = ctx["locs"]

    # SSE 3-hop with blank user_message (API compatibility)
    res = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=headers,
        json={"user_message": "", "fast_travel_target_location_id": locs[3].id},
    )
    assert res.status_code == 200
    events = _parse_sse_events(res.text)
    assert [n for n, _ in events] == [
        "fast_travel_hop",
        "fast_travel_hop",
        "turn_saved",
        "phase5_complete",
    ]
    assert llm_calls == []

    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert bundle is not None
    assert bundle.active_location.id == locs[3].id
    assert bundle.current_world_snapshot.world_timestamp == "2026-06-15 10:06"
    ft_turns = [t for t in bundle.active_branch_turns if t.actor_id == "__fast_travel__"]
    assert len(ft_turns) == 3

    # Undo latest turn reverts only 1 hop (back to Room 2)
    del_res = client.delete(f"/api/campaigns/{camp.id}/turns/last", headers=headers)
    assert del_res.status_code == 200
    after_undo = repo.get_campaign_state_bundle(camp.id, owner_id=uid)
    assert after_undo is not None
    assert after_undo.active_location.id == locs[2].id

    # Sync POST /turns completes remaining hop back to Room 3
    sync_res = client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=headers,
        json={"user_message": "", "fast_travel_target_location_id": locs[3].id},
    )
    assert sync_res.status_code == 200
    sync_data = sync_res.json()
    assert sync_data["active_location"]["id"] == locs[3].id


def test_curated_validation_errors_and_no_raw_trace_leak(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Origin occupied, appointment, conflicts, and unreachable targets return curated 422/SSE errors."""
    client, repo, _ = api_env
    headers, uid, _ = api_user_factory("ft_multi_err")
    llm_calls = _forbid_llm_calls(monkeypatch)
    ctx = _seed_graph_campaign(repo, uid, num_chain_nodes=4)
    camp = ctx["campaign"]
    locs = ctx["locs"]

    # 1) Conflicting fast_travel_edge_id + target -> 422 & SSE curated error
    edge_01 = next(e for e in ctx["world"].edges if e.from_location_id == locs[0].id)
    r_both = client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=headers,
        json={
            "user_message": "",
            "fast_travel_edge_id": edge_01.id,
            "fast_travel_target_location_id": locs[3].id,
        },
    )
    assert r_both.status_code == 422
    assert r_both.json()["detail"] == (
        "Specify either a connected exit edge or a fast-travel destination, not both."
    )

    # 2) Origin occupied -> 422 on sync + error event on SSE
    _mutate_root_state(
        repo,
        camp.id,
        uid,
        mutate_char_states=lambda cs: {
            **cs,
            ctx["bystander"].id: cs[ctx["bystander"].id].model_copy(
                update={"current_location_id": locs[0].id}
            ),
        },
    )
    r_occ_sync = client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=headers,
        json={"user_message": "", "fast_travel_target_location_id": locs[3].id},
    )
    assert r_occ_sync.status_code == 422
    assert (
        r_occ_sync.json()["detail"]
        == "Cannot fast travel while characters or parties are active in this location."
    )

    r_occ_sse = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=headers,
        json={"user_message": "", "fast_travel_target_location_id": locs[3].id},
    )
    assert r_occ_sse.status_code == 200
    ev_occ = _parse_sse_events(r_occ_sse.text)
    assert ev_occ == [
        (
            "error",
            {
                "error": "Cannot fast travel while characters or parties are active in this location."
            },
        )
    ]

    # 3) Ongoing appointment at origin -> curated appointment error
    _mutate_root_state(
        repo,
        camp.id,
        uid,
        mutate_char_states=lambda cs: {
            **cs,
            ctx["bystander"].id: cs[ctx["bystander"].id].model_copy(
                update={"current_location_id": locs[3].id}
            ),
        },
        mutate_snap=lambda s: s.model_copy(
            update={
                "parties": [
                    PartyRecord(
                        id="party_user",
                        name="Player Party",
                        member_ids=[USER_PARTY_MEMBER_ID, ctx["comp"].id],
                        location_id=locs[0].id,
                        movement_plan=MovementPlan(
                            appointments=[
                                AppointmentEntry(
                                    id="appt_now",
                                    location_id=locs[0].id,
                                    scheduled_arrival_at="2026-06-15 10:00",
                                    status="ongoing",
                                )
                            ]
                        ),
                    )
                ]
            }
        ),
    )
    r_appt = client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=headers,
        json={"user_message": "", "fast_travel_target_location_id": locs[3].id},
    )
    assert r_appt.status_code == 422
    assert r_appt.json()["detail"] == "Cannot fast travel while an appointment is ongoing here."

    # 4) Distant NPC party with ongoing_partial appointment elsewhere does NOT block origin fast travel
    _mutate_root_state(
        repo,
        camp.id,
        uid,
        mutate_char_states=lambda cs: {
            **cs,
            ctx["bystander"].id: cs[ctx["bystander"].id].model_copy(
                update={"current_location_id": locs[3].id}
            ),
        },
        mutate_snap=lambda s: s.model_copy(
            update={
                "parties": [
                    PartyRecord(
                        id="party_user",
                        name="Player Party",
                        member_ids=[USER_PARTY_MEMBER_ID, ctx["comp"].id],
                        location_id=locs[0].id,
                    ),
                    PartyRecord(
                        id="party_npc_remote",
                        name="Remote NPC Party",
                        member_ids=[ctx["bystander"].id, "char_escort_peer"],
                        location_id=locs[3].id,
                        movement_plan=MovementPlan(
                            appointments=[
                                AppointmentEntry(
                                    id="appt_remote",
                                    location_id=locs[3].id,
                                    scheduled_arrival_at="2026-06-15 10:00",
                                    status="ongoing_partial",
                                    meeting_with=[AppointmentAttendee(kind="player", id="user")],
                                )
                            ]
                        ),
                    ),
                ]
            }
        ),
    )
    # Moving Room 0 -> Room 1 must succeed despite remote NPC party's ongoing_partial at Room 3
    r_remote_ok = client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=headers,
        json={"user_message": "", "fast_travel_target_location_id": locs[1].id},
    )
    assert r_remote_ok.status_code == 200
    assert r_remote_ok.json()["active_location"]["id"] == locs[1].id
    # Rewind 1 turn so locs[0] is origin again for conflict tests
    assert client.delete(f"/api/campaigns/{camp.id}/turns/last", headers=headers).status_code == 200
    assert llm_calls == []

    # 5) Request purity conflicts (override, prose_guidance, forced dice, narrative_mode, whispers, /party text)
    # and unvisited destination return curated 422 messages with zero traceback leaks
    conflict_cases: list[tuple[dict[str, Any], str]] = [
        (
            {"user_message": "", "fast_travel_target_location_id": locs[2].id, "override_location_id": locs[1].id},
            "Fast travel cannot be combined with a map location override.",
        ),
        (
            {"user_message": "", "fast_travel_target_location_id": locs[2].id, "prose_guidance": "Moody shadows"},
            "Fast travel cannot be combined with narrator guidance or directives.",
        ),
        (
            {"user_message": "", "fast_travel_target_location_id": locs[2].id, "dice_mode": "forced", "manual_dice_override": 15},
            "Fast travel cannot use forced dice rolls.",
        ),
        (
            {"user_message": "", "fast_travel_target_location_id": locs[2].id, "narrative_mode": "describe"},
            "Fast travel is not available in narrator modes.",
        ),
        (
            {"user_message": "", "fast_travel_target_location_id": locs[2].id, "whispers": [{"character_id": ctx["comp"].id, "character_name": ctx["comp"].name, "text": "psst"}]},
            "Fast travel cannot include character whispers.",
        ),
        (
            {"user_message": "/party disband", "fast_travel_target_location_id": locs[2].id},
            "Fast travel cannot be combined with party commands.",
        ),
    ]
    for payload, expected_detail in conflict_cases:
        resp = client.post(f"/api/campaigns/{camp.id}/turns", headers=headers, json=payload)
        assert resp.status_code == 422
        assert resp.json()["detail"] == expected_detail
        assert "Traceback" not in resp.text and 'File "' not in resp.text

    # Unvisited target -> curated 422 + SSE error without leaks
    _mutate_root_state(
        repo,
        camp.id,
        uid,
        mutate_snap=lambda s: s.model_copy(
            update={"visited_location_ids": [locs[0].id, locs[1].id]}
        ),
    )
    r_unvis = client.post(
        f"/api/campaigns/{camp.id}/turns",
        headers=headers,
        json={"user_message": "", "fast_travel_target_location_id": locs[2].id},
    )
    assert r_unvis.status_code == 422
    assert r_unvis.json()["detail"] == "Destination must be visited before fast travel."
    r_unvis_sse = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=headers,
        json={"user_message": "", "fast_travel_target_location_id": locs[2].id},
    )
    assert r_unvis_sse.status_code == 200
    assert _parse_sse_events(r_unvis_sse.text) == [
        ("error", {"error": "Destination must be visited before fast travel."})
    ]

    # GM Mode (unlock_lore=True) still rejects unrevealed secret-only routes over HTTP 422
    secret_world = seed_world(
        repo,
        owner_id=uid,
        name="Secret GM World",
        locations=[
            LocationNodeDraft(key="s0", name="Entry", summary="E", description="E", is_starting_location=True),
            LocationNodeDraft(key="s1", name="Sanctum", summary="S", description="S"),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="s0",
                to_key="s1",
                direction_label="Hidden Hatch",
                reverse_direction_label="Back",
                distance_meters=70,
                is_secret=True,
            )
        ],
        global_rules=WorldGlobalRules(
            genre="Mystery",
            tone="Terse",
            setting_overview="Hidden passages.",
            tech_or_magic_rules="None.",
            starting_timestamp="2026-06-15 10:00",
        ),
    )
    s_locs = {loc.name: loc for loc in secret_world.locations}
    s_comp = seed_character(repo, owner_id=uid, world_id=secret_world.id, name="Scout")
    s_camp = repo.create_campaign(
        name="Secret Trek",
        world_id=secret_world.id,
        character_id=s_comp.id,
        character_ids=[s_comp.id],
        character_locations={s_comp.id: s_locs["Sanctum"].id},
        persona_id=ctx["campaign"].persona_id,
        actor_id="__narrator__",
        start_focus="world",
        owner_id=uid,
    )
    _mutate_root_state(
        repo,
        s_camp.id,
        uid,
        mutate_snap=lambda s: s.model_copy(
            update={"visited_location_ids": [s_locs["Entry"].id, s_locs["Sanctum"].id]}
        ),
    )
    assert (
        client.patch(
            f"/api/campaigns/{s_camp.id}/world-settings",
            headers=headers,
            json={"unlock_lore": True},
        ).status_code
        == 200
    )
    r_gm_sec = client.post(
        f"/api/campaigns/{s_camp.id}/turns",
        headers=headers,
        json={"user_message": "", "fast_travel_target_location_id": s_locs["Sanctum"].id},
    )
    assert r_gm_sec.status_code == 422
    assert r_gm_sec.json()["detail"] == (
        "No unlocked fast-travel route reaches that destination."
    )
    assert llm_calls == []
    assert llm_calls == []


async def test_mid_route_encounter_and_post_tick_appointment_fallthrough(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mid-route NPC encounter preserves clean hops and streams Phase 1-5 with <recent_transit>; post-tick appointment also falls through."""
    client, repo, _ = api_env
    headers, uid, _ = api_user_factory("ft_fallthrough")
    monkeypatch.setattr(settings, "allow_offline_fallback", True)

    ctx = _seed_graph_campaign(repo, uid, num_chain_nodes=4, bystander_loc_idx=2)
    camp = ctx["campaign"]
    locs = ctx["locs"]
    seen_recent_transits: list[str] = []

    orig_phase3 = run_phase3_multi_cognition

    async def _spy_phase3(*args: Any, **kwargs: Any) -> Any:
        context_bundle = kwargs.get("context")
        cue = (getattr(context_bundle, "recent_arrivals_cue", None) or "")
        if "<recent_transit>" in cue:
            seen_recent_transits.append(cue)
        return await orig_phase3(*args, **kwargs)

    monkeypatch.setattr(
        "app.routers.campaign_routes.turn_streaming.run_phase3_multi_cognition",
        _spy_phase3,
    )

    # Trek Room 0 -> Room 1 -> Room 2 -> Room 3 where Julian awaits at Room 2
    res = client.post(
        f"/api/campaigns/{camp.id}/turns/stream",
        headers=headers,
        json={"user_message": "", "fast_travel_target_location_id": locs[3].id},
    )
    assert res.status_code == 200
    events = _parse_sse_events(res.text)
    names = [n for n, _ in events]
    assert names[0] == "fast_travel_hop"
    assert events[0][1]["turn"]["world_snapshot"]["active_location_id"] == locs[1].id
    assert "fast_travel_fallthrough" in names
    ft_fall = next(d for n, d in events if n == "fast_travel_fallthrough")
    assert ft_fall["from_location_id"] == locs[1].id
    assert ft_fall["to_location_id"] == locs[2].id
    assert ft_fall["completed_hops"] == 1
    assert "turn_saved" in names
    saved = next(d for n, d in events if n == "turn_saved")
    assert saved["actor_id"] != "__fast_travel__"
    assert any("Room 0 -> Room 1" in cue for cue in seen_recent_transits)

    # Also verify post-tick destination appointment guard directly in simulate_fast_travel_turn:
    # A dormant world_bundled NPC in Room 1 has a pending 10:02 appointment with the player;
    # dormant bundled locals alone do not block fast-track, but the post-tick appointment check catches it!
    ctx_appt = _seed_graph_campaign(repo, uid, num_chain_nodes=3, bystander_loc_idx=1)
    with repo._connect() as conn:
        conn.execute(
            "UPDATE characters SET character_scope = 'world_bundled' WHERE id = ?",
            (ctx_appt["bystander"].id,),
        )
        conn.commit()
    _mutate_root_state(
        repo,
        ctx_appt["campaign"].id,
        uid,
        mutate_char_states=lambda cs: {
            **cs,
            ctx_appt["bystander"].id: cs[ctx_appt["bystander"].id].model_copy(
                update={
                    "current_location_id": ctx_appt["locs"][1].id,
                    "movement_plan": MovementPlan(
                        mode="routine",
                        status="dwelling",
                        appointments=[
                            AppointmentEntry(
                                id="appt_arrive",
                                location_id=ctx_appt["locs"][1].id,
                                scheduled_arrival_at="2026-06-15 10:02",
                                status="pending",
                                linger_minutes=15,
                                meeting_with=[
                                    AppointmentAttendee(kind="player", id="user")
                                ],
                            )
                        ],
                    ),
                }
            ),
        },
    )
    b_appt = repo.get_campaign_state_bundle(ctx_appt["campaign"].id, owner_id=uid)
    assert b_appt is not None and b_appt.current_persona_turn_state is not None
    bystander_bundled = repo.get_character(ctx_appt["bystander"].id, owner_id=uid)
    e01 = next(
        e
        for e in ctx_appt["world"].edges
        if e.from_location_id == ctx_appt["locs"][0].id
        and e.to_location_id == ctx_appt["locs"][1].id
    )
    res_appt = simulate_fast_travel_turn(
        req=TurnSubmitRequest(user_message="Move", fast_travel_edge_id=e01.id),
        effective_prose_guidance=None,
        turn_id="t_dest_appt",
        next_depth=1,
        parent_turn=b_appt.active_branch_turns[-1],
        world=ctx_appt["world"],
        active_location=ctx_appt["locs"][0],
        participants=[ctx_appt["comp"], bystander_bundled],
        persona_snapshot=b_appt.campaign.persona_snapshot,
        player_state=b_appt.current_persona_turn_state,
        gm_unlocked_spatial=False,
    )
    assert not res_appt.eligible
    assert res_appt.fallback_reason == "destination_appointment"

    # Mid-route destination_arrival SSE fall-through: Room 0 -> Room 1 (2m, clear) -> Room 2 (4m)
    # while off-screen NPC starts in transit on a 4m leg with 1m elapsed (so still in transit after hop 0,
    # then arrives at Room 2 during hop 1, triggering destination_arrival fall-through!).
    ctx_arr = _seed_graph_campaign(
        repo,
        uid,
        num_chain_nodes=3,
        bystander_loc_idx=0,
    )
    arr_locs = ctx_arr["locs"]
    with repo._connect() as conn:
        conn.execute(
            "UPDATE location_edges SET distance_meters = 280 WHERE from_location_id = ? AND to_location_id = ?",
            (arr_locs[1].id, arr_locs[2].id),
        )
        conn.commit()
    _mutate_root_state(
        repo,
        ctx_arr["campaign"].id,
        uid,
        mutate_snap=lambda s: s.model_copy(
            update={
                "parties": [
                    PartyRecord(
                        id="party_user",
                        name="Player Party",
                        member_ids=[USER_PARTY_MEMBER_ID, ctx_arr["comp"].id],
                        location_id=arr_locs[0].id,
                    ),
                ]
            }
        ),
        mutate_char_states=lambda cs: {
            **cs,
            ctx_arr["bystander"].id: cs[ctx_arr["bystander"].id].model_copy(
                update={
                    "current_location_id": arr_locs[1].id,
                    "movement_plan": MovementPlan(
                        mode="manual",
                        status="moving",
                        in_transit=True,
                        target_location_ids=[arr_locs[2].id],
                        route_stops=[RouteStop(location_id=arr_locs[2].id)],
                        waypoints=[arr_locs[1].id, arr_locs[2].id],
                        leg_elapsed_minutes=1.0,
                    ),
                }
            ),
        },
    )
    res_arr = client.post(
        f"/api/campaigns/{ctx_arr['campaign'].id}/turns/stream",
        headers=headers,
        json={"user_message": "", "fast_travel_target_location_id": arr_locs[2].id},
    )
    assert res_arr.status_code == 200
    arr_events = _parse_sse_events(res_arr.text)
    arr_names = [n for n, _ in arr_events]
    assert arr_names[0] == "fast_travel_hop"
    assert "fast_travel_fallthrough" in arr_names
    arr_fall = next(d for n, d in arr_events if n == "fast_travel_fallthrough")
    assert arr_fall["completed_hops"] == 1
    assert arr_fall["to_location_id"] == arr_locs[2].id
