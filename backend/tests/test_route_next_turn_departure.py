"""Comprehensive regression tests for Opt-In Next-Turn Route Departure (`depart_next_turn`)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db.repository import CantinaRepository
from app.engine.gm_talk import _compute_branch_visibility
from app.engine.gm_tools import (
    execute_gm_tool,
    mask_gm_movement_proposals_for_player,
)
from app.engine.context.zone4_ephemeral import build_zone4_ephemeral_tail_frame
from app.engine.movement import (
    advance_all_offscreen_movements,
    build_movement_plan,
    execute_route_departure_step,
    mask_movement_events_for_player,
)
from app.engine.parties import (
    render_cognition_party_context,
    render_zone4_party_and_movement_blocks,
    resolve_phase5_spatial_and_parties,
)
from app.schemas.character import BaselinePsyche, CharacterRecord, CognitionBlock
from app.schemas.gm import GmMovementPlanProposalDraft, GmMovementProposal
from app.schemas.llm_tools import LlmToolCall
from app.schemas.party import (
    AppointmentEntry,
    MovementEvent,
    MovementLinkOverride,
    MovementPlan,
    PartyActionSpec,
    PartyRecord,
    RouteStop,
    pause_plan_in_party,
)
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn import (
    CharacterAgentDelta,
    CharacterStateSnapshot,
    PreTurnAnalysis,
    WorldStateSnapshot,
)
from app.schemas.world import (
    LocationEdge,
    LocationEdgeDraft,
    LocationNode,
    LocationNodeDraft,
    WorldGlobalRules,
    WorldRecord,
)
from tests.factories import seed_character, seed_world


def _loc(lid: str, name: str | None = None, *, is_start: bool = False) -> LocationNode:
    return LocationNode(
        id=lid,
        world_id="w1",
        name=name or lid,
        summary="Room",
        description="A room.",
        is_starting_location=is_start,
        is_character_starting_location=True,
    )


def _edge(
    eid: str,
    u: str,
    v: str,
    *,
    distance_meters: int = 700,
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
        is_blocked=is_blocked,
        is_secret=is_secret,
    )


def _map_hub_plaza_vault(*, long_hp: bool = False) -> tuple[list[LocationNode], list[LocationEdge]]:
    locs = [_loc("hub", "Station Hub", is_start=True), _loc("plaza", "Market Plaza"), _loc("vault", "Hidden Vault")]
    dist_hp = 1400 if long_hp else 700
    edges = [
        _edge("e_hp", "hub", "plaza", distance_meters=dist_hp),
        _edge("e_ph", "plaza", "hub", distance_meters=dist_hp),
        _edge("e_pv", "plaza", "vault", distance_meters=700, is_secret=True),
        _edge("e_vp", "vault", "plaza", distance_meters=700, is_secret=True),
    ]
    return locs, edges


def _snap(
    cid: str,
    loc_id: str,
    *,
    turn_id: str = "t0",
    plan: MovementPlan | None = None,
    physical_stance: str = "standing",
) -> CharacterStateSnapshot:
    return CharacterStateSnapshot(
        turn_id=turn_id,
        character_id=cid,
        current_location_id=loc_id,
        mood_label="Neutral",
        active_want="Hold",
        active_plan="Wait",
        movement_plan=plan,
        physical_stance=physical_stance,
    )


def _char_stub(cid: str, name: str) -> CharacterRecord:
    return CharacterRecord(
        id=cid,
        owner_id="u1",
        name=name,
        tagline="Runner",
        core_persona="An NPC.",
        age="30",
        height="1.75m",
        build="lean",
        occupation="Runner",
        baseline_psyche=BaselinePsyche(
            mood_label="Steady",
            core_drive="Survive",
            core_fear="Fail",
            default_want="Rest",
            default_plan="Wait",
        ),
        created_at="2026-01-01T00:00:00Z",
    )


def _seed_hub_plaza_vault_world(repo: CantinaRepository, owner_id: str) -> tuple[WorldRecord, str, str, str]:
    world = seed_world(
        repo,
        owner_id=owner_id,
        name="Sector 9",
        global_rules=WorldGlobalRules(
            genre="Sci-Fi",
            tone="Grounded",
            setting_overview="Station sector.",
            tech_or_magic_rules="Standard.",
            starting_timestamp="2084-06-15 08:00",
        ),
        locations=[
            LocationNodeDraft(key="hub", name="Neon Hub", summary="Hub", description="Hub.", is_starting_location=True, is_hub=True),
            LocationNodeDraft(key="plaza", name="Market Plaza", summary="Plaza", description="Plaza.", is_character_starting_location=True),
            LocationNodeDraft(key="vault", name="Secret Vault", summary="Vault", description="Vault.", is_character_starting_location=False),
        ],
        edges=[
            LocationEdgeDraft(from_key="hub", to_key="plaza", direction_label="East", compass_direction="E", distance_meters=1400),
            LocationEdgeDraft(from_key="plaza", to_key="hub", direction_label="West", compass_direction="W", distance_meters=1400),
            LocationEdgeDraft(from_key="plaza", to_key="vault", direction_label="North", compass_direction="N", distance_meters=700, is_secret=True),
            LocationEdgeDraft(from_key="vault", to_key="plaza", direction_label="South", compass_direction="S", distance_meters=700, is_secret=True),
        ],
    )
    ids = {loc.name: loc.id for loc in world.locations}
    return world, ids["Neon Hub"], ids["Market Plaza"], ids["Secret Vault"]


def test_default_paused_on_scene_and_eligibility_coercion() -> None:
    locs, edges = _map_hub_plaza_vault()
    valid_ids = {l.id for l in locs}

    # 1. Default depart_next_turn=False preserves paused_on_scene and does not move on stay turn
    unarmed = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=0)],
        edges=edges,
    )
    assert unarmed.status == "paused_on_scene"
    assert unarmed.depart_next_turn is False

    updated_solo: dict[str, MovementPlan | None] = {}
    _, end_locs, delta = resolve_phase5_spatial_and_parties(
        prior_parties=[],
        start_location_id="hub",
        new_player_location_id="hub",
        all_character_locations={"c1": "hub"},
        cognitions={},
        char_deltas={},
        valid_neighbor_ids={"plaza"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t1",
        name_map={"c1": "Vex"},
        prior_char_movement_plans={"c1": unarmed},
        updated_char_plans_out=updated_solo,
        edges=edges,
        valid_location_ids=valid_ids,
        location_names={l.id: l.name for l in locs},
    )
    assert end_locs["c1"] == "hub"
    assert updated_solo == {}
    assert delta is None

    # 2. Off-screen coercion -> depart_next_turn=False
    offscreen = build_movement_plan(
        mode="manual",
        current_location_id="plaza",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="hub", linger_minutes=0)],
        edges=edges,
        depart_next_turn=True,
    )
    assert offscreen.depart_next_turn is False

    # 3. Stop-0 linger at current room -> coerced False
    linger_stop0 = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[
            RouteStop(location_id="hub", linger_minutes=15),
            RouteStop(location_id="plaza", linger_minutes=0),
        ],
        edges=edges,
        depart_next_turn=True,
    )
    assert linger_stop0.depart_next_turn is False

    # 4. Already arrived (single stop == cur) or blocked edge -> False
    arrived = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="hub", linger_minutes=0)],
        edges=edges,
        depart_next_turn=True,
    )
    assert arrived.depart_next_turn is False

    blocked_edges = [_edge("e_hp_b", "hub", "plaza", is_blocked=True)]
    blocked_plan = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=0)],
        edges=blocked_edges,
        depart_next_turn=True,
    )
    assert blocked_plan.depart_next_turn is False

    # 5. paused_in_player_party / paused_in_npc_party normalization and pause_plan_in_party
    armed = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=0)],
        edges=edges,
        depart_next_turn=True,
    )
    assert armed.depart_next_turn is True
    for party_status in ("paused_in_player_party", "paused_in_npc_party"):
        paused_plan = pause_plan_in_party(armed, party_status)
        assert paused_plan is not None
        assert paused_plan.depart_next_turn is False
        revalidated = MovementPlan.model_validate(
            {**armed.model_dump(), "status": party_status, "depart_next_turn": True}
        )
        assert revalidated.depart_next_turn is False


def test_create_npc_party_explicit_vs_inherited_depart_next_turn(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    _, repo, _ = api_env
    _, user_id, _ = api_user_factory("npc_party_depart")
    persona = repo.create_persona(PersonaCreatePayload(name="Runner"), user_id)
    w, _, plaza_id, _ = _seed_hub_plaza_vault_world(repo, user_id)
    c1 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Mira")
    c2 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Rook")
    c3 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Sol")
    camp = repo.create_campaign(
        name="Party Creation Route",
        world_id=w.id,
        character_id=c1.id,
        character_ids=[c1.id, c2.id, c3.id],
        persona_id=persona.id,
        owner_id=user_id,
    )

    # Explicit movement_plan_spec with depart_next_turn=True arms the new NPC party
    bundle_explicit = repo.create_npc_party(
        camp.id,
        [c1.id, c2.id],
        name="Scouts",
        movement_plan_spec={
            "mode": "manual",
            "route_stops": [{"location_id": plaza_id, "linger_minutes": 0}],
            "depart_next_turn": True,
        },
        owner_id=user_id,
    )
    scouts = next(p for p in bundle_explicit.current_world_snapshot.parties if p.name == "Scouts")
    assert scouts.movement_plan is not None
    assert scouts.movement_plan.depart_next_turn is True

    # Disband Scouts, arm c1 and c3 individually, then create NPC party with inherit_leader_movement_plan=True
    repo.disband_party(camp.id, scouts.id, owner_id=user_id)
    for cid in (c1.id, c3.id):
        repo.update_character_movement_plan(
            camp.id,
            cid,
            mode="manual",
            route_stops=[RouteStop(location_id=plaza_id, linger_minutes=0)],
            depart_next_turn=True,
            owner_id=user_id,
        )
    bundle_inherited = repo.create_npc_party(
        camp.id,
        [c3.id, c1.id],
        name="Inherited Scouts",
        inherit_leader_movement_plan=True,
        owner_id=user_id,
    )
    inherited_party = next(
        p for p in bundle_inherited.current_world_snapshot.parties if p.name == "Inherited Scouts"
    )
    assert inherited_party.movement_plan is not None
    assert inherited_party.movement_plan.depart_next_turn is False


def test_real_travel_time_stepping_appointment_handoff_and_masking() -> None:
    locs, edges = _map_hub_plaza_vault(long_hp=True)
    valid_ids = {l.id for l in locs}
    loc_names = {l.id: l.name for l in locs}

    # 1. Long edge (1400m -> 20m at 70m/min) enters in_transit=True and clears depart_next_turn
    armed = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=0)],
        edges=edges,
        depart_next_turn=True,
    )
    new_loc, next_plan, evs = execute_route_departure_step(
        unit_kind="solo",
        unit_id="c1",
        unit_name="Vex",
        party_id=None,
        character_id="c1",
        current_location_id="hub",
        plan=armed,
        edges=edges,
        valid_location_ids=valid_ids,
        location_names=loc_names,
        turn_elapsed_minutes=5.0,
        player_location_id="hub",
        prev_world_timestamp="2084-06-15 08:00",
        new_world_timestamp="2084-06-15 08:05",
    )
    assert new_loc == "hub"
    assert next_plan is not None
    assert next_plan.in_transit is True
    assert next_plan.status == "moving"
    assert next_plan.depart_next_turn is False
    assert len(evs) == 1
    assert evs[0].kind == "route_departure"
    assert evs[0].next_waypoint_id == "plaza"

    # 2. Short edge completed within turn_elapsed_minutes hands off to Appointment or None
    short_edges = [_edge("e_short", "hub", "plaza", distance_meters=70), _edge("e_short_b", "plaza", "hub", distance_meters=70)]
    armed_no_fallback = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=0)],
        edges=short_edges,
        depart_next_turn=True,
    )
    end_loc_done, plan_done, evs_done = execute_route_departure_step(
        unit_kind="solo",
        unit_id="c1",
        unit_name="Vex",
        party_id=None,
        character_id="c1",
        current_location_id="hub",
        plan=armed_no_fallback,
        edges=short_edges,
        valid_location_ids=valid_ids,
        location_names=loc_names,
        turn_elapsed_minutes=5.0,
        player_location_id="hub",
        prev_world_timestamp="2084-06-15 08:00",
        new_world_timestamp="2084-06-15 08:05",
    )
    assert end_loc_done == "plaza"
    assert plan_done is not None
    assert plan_done.status == "arrived"
    assert plan_done.depart_next_turn is False
    assert evs_done and evs_done[0].kind == "route_departure"

    # Short edge completed with a sole expired Appointment hands back None cleanly
    armed_expired_appt = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=0)],
        appointments=[
            AppointmentEntry(
                scheduled_arrival_at="2084-06-15 07:00",
                location_id="plaza",
                label="Missed Meet",
                linger_minutes=15,
                grace_minutes=15,
            )
        ],
        edges=short_edges,
        world_timestamp="2084-06-15 08:00",
        depart_next_turn=True,
    )
    end_loc_none, plan_none, _ = execute_route_departure_step(
        unit_kind="solo",
        unit_id="c1",
        unit_name="Vex",
        party_id=None,
        character_id="c1",
        current_location_id="hub",
        plan=armed_expired_appt,
        edges=short_edges,
        valid_location_ids=valid_ids,
        location_names=loc_names,
        turn_elapsed_minutes=5.0,
        player_location_id="hub",
        prev_world_timestamp="2084-06-15 08:00",
        new_world_timestamp="2084-06-15 08:05",
    )
    assert end_loc_none == "plaza"
    assert plan_none is None

    armed_with_appt = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=0)],
        appointments=[
            AppointmentEntry(scheduled_arrival_at="2084-06-15 09:00", location_id="hub", label="Meeting", linger_minutes=15)
        ],
        edges=short_edges,
        world_timestamp="2084-06-15 08:00",
        depart_next_turn=True,
    )
    end_loc_appt, plan_appt, _ = execute_route_departure_step(
        unit_kind="solo",
        unit_id="c1",
        unit_name="Vex",
        party_id=None,
        character_id="c1",
        current_location_id="hub",
        plan=armed_with_appt,
        edges=short_edges,
        valid_location_ids=valid_ids,
        location_names=loc_names,
        turn_elapsed_minutes=5.0,
        player_location_id="hub",
        prev_world_timestamp="2084-06-15 08:00",
        new_world_timestamp="2084-06-15 08:05",
    )
    assert end_loc_appt == "plaza"
    assert plan_appt is not None
    assert plan_appt.mode == "routine"
    assert plan_appt.depart_next_turn is False
    assert len(plan_appt.appointments) == 1

    # 3. Masking hides secret destination on route_departure
    secret_ev = MovementEvent(
        unit_kind="solo",
        unit_id="c1",
        unit_name="Vex",
        kind="route_departure",
        from_location_id="plaza",
        to_location_id="vault",
        next_waypoint_id="vault",
        note="Vex departed from Market Plaza toward Hidden Vault.",
    )
    masked = mask_movement_events_for_player(
        [secret_ev],
        edges=edges,
        revealed_edge_ids={"e_hp", "e_ph"},
        non_secret_reachable_ids={"hub", "plaza"},
    )
    assert masked[0].note == "Vex departed."
    assert masked[0].to_location_id == "plaza"
    assert masked[0].next_waypoint_id is None


def test_phase3_and_zone4_route_departure_prompts_and_narrator_fallback_guard() -> None:
    locs, edges = _map_hub_plaza_vault()
    hub_loc = locs[0]
    loc_names = {l.id: l.name for l in locs}
    secret_route = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="vault", linger_minutes=0, label="Secret Vault")],
        edges=edges,
        known_secret_links=[MovementLinkOverride(from_location_id="plaza", to_location_id="vault", bidirectional=True)],
        depart_next_turn=True,
    )
    npc_party = PartyRecord(
        id="p_npc",
        name="Night Watch",
        leader_id="c_lead",
        member_ids=["c_lead", "c_fol"],
        location_id="hub",
        movement_plan=secret_route,
    )
    lead_state = _snap("c_lead", "hub", plan=None, physical_stance="standing")
    fol_state = _snap("c_fol", "hub", plan=None, physical_stance="standing")

    # Phase 3 directive shown for leader & follower when unrestrained; suppressed for follower when leader restrained
    ctx_leader = render_cognition_party_context(
        character_id="c_lead",
        character_name="Vex",
        active_parties=[npc_party],
        active_location_id="hub",
        pre_turn=PreTurnAnalysis(spatial_intent="stay"),
        character_name_map={"c_lead": "Vex", "c_fol": "Kael"},
        character_state=lead_state,
        all_character_states={"c_lead": lead_state, "c_fol": fol_state},
        world_edges=edges,
        location_names=loc_names,
        valid_location_ids={l.id for l in locs},
        non_secret_reachable_location_ids={"hub", "plaza"},
    )
    assert "<route_departure_directive>" in ctx_leader
    assert "Hidden Vault" not in ctx_leader

    ctx_fol_suppressed = render_cognition_party_context(
        character_id="c_fol",
        character_name="Kael",
        active_parties=[npc_party],
        active_location_id="hub",
        pre_turn=PreTurnAnalysis(spatial_intent="stay"),
        character_name_map={"c_lead": "Vex", "c_fol": "Kael"},
        character_state=fol_state,
        all_character_states={"c_lead": lead_state.model_copy(update={"physical_stance": "restrained"}), "c_fol": fol_state},
        world_edges=edges,
        location_names=loc_names,
        valid_location_ids={l.id for l in locs},
        non_secret_reachable_location_ids={"hub", "plaza"},
    )
    assert "<route_departure_directive>" not in ctx_fol_suppressed

    # /party invite targeting NPC-party leader suppresses follower's <route_departure_directive>
    ctx_fol_leader_invited = render_cognition_party_context(
        character_id="c_fol",
        character_name="Kael",
        active_parties=[npc_party],
        active_location_id="hub",
        pre_turn=PreTurnAnalysis(
            spatial_intent="stay",
            party_action=PartyActionSpec(kind="invite", target_character_ids=["c_lead"]),
        ),
        character_name_map={"c_lead": "Vex", "c_fol": "Kael"},
        character_state=fol_state,
        all_character_states={"c_lead": lead_state, "c_fol": fol_state},
        world_edges=edges,
        location_names=loc_names,
        valid_location_ids={l.id for l in locs},
        non_secret_reachable_location_ids={"hub", "plaza"},
    )
    assert "<route_departure_directive>" not in ctx_fol_leader_invited

    # Phase 4 Zone 4 emits <route_departure> on both character turns and is_narrator=True turns, redacting secrets & escaping names
    for is_narrator in (False, True):
        z4 = render_zone4_party_and_movement_blocks(
            active_parties=[npc_party],
            active_location_id="hub",
            active_location_name="Station Hub",
            present_characters=[_char_stub("c_lead", "Vex"), _char_stub("c_fol", "Kael")],
            pre_turn=PreTurnAnalysis(spatial_intent="stay"),
            character_name_map={"c_lead": "Vex <Prime>", "c_fol": "Kael & Co"},
            character_states={"c_lead": lead_state, "c_fol": fol_state},
            world_edges=edges,
            location_names=loc_names,
            non_secret_reachable_location_ids={"hub", "plaza"},
            is_narrator=is_narrator,
        )
        assert "<route_departure>" in z4
        assert "Vex &lt;Prime&gt;, Kael &amp; Co" in z4
        assert "Hidden Vault" not in z4
        assert "<character_schedule_context>" not in z4

    # Empty-room Narrator turn where fallback character is off-screen with armed plan does NOT emit <route_departure>
    offscreen_armed = build_movement_plan(
        mode="manual",
        current_location_id="plaza",
        player_location_id="plaza",
        route_stops=[RouteStop(location_id="hub", linger_minutes=0)],
        edges=edges,
        depart_next_turn=True,
    )
    frame = build_zone4_ephemeral_tail_frame(
        user_message="Look around.",
        character=_char_stub("c_off", "Offscreen"),
        world_snapshot=WorldStateSnapshot(turn_id="t0", active_location_id="hub", world_timestamp="2084-06-15 08:00", parties=[]),
        character_state=_snap("c_off", "plaza", plan=offscreen_armed),
        active_location=hub_loc,
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(spatial_intent="stay"),
        present_characters=[],
        all_character_states={"c_off": _snap("c_off", "plaza", plan=offscreen_armed)},
        character_name_map={"c_off": "Offscreen"},
        is_narrator=True,
        world=type("W", (), {"locations": locs, "edges": edges, "containers": []})(),
        non_secret_reachable_location_ids={"hub", "plaza"},
    )
    assert "<route_departure>" not in frame


def test_suppression_disarm_and_party_follower_splits() -> None:
    locs, edges = _map_hub_plaza_vault(long_hp=True)
    valid_ids = {l.id for l in locs}
    loc_names = {l.id: l.name for l in locs}
    armed = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=0)],
        edges=edges,
        depart_next_turn=True,
    )

    # 1. Restrained / incapacitated / /party invite / /choice suppress & disarm solo
    for reason in ("restrained", "incapacitated", "invite", "choice"):
        updated_solo: dict[str, MovementPlan | None] = {}
        stance = reason if reason in ("restrained", "incapacitated") else "standing"
        party_action = (
            PartyActionSpec(kind="invite", target_character_ids=["c1"])
            if reason == "invite"
            else None
        )
        choice_ids = {"c1"} if reason == "choice" else set()
        _, end_locs, delta = resolve_phase5_spatial_and_parties(
            prior_parties=[],
            start_location_id="hub",
            new_player_location_id="hub",
            all_character_locations={"c1": "hub"},
            cognitions={},
            char_deltas={},
            valid_neighbor_ids={"plaza"},
            is_narrator_turn=False,
            party_action=party_action,
            turn_id="t1",
            name_map={"c1": "Vex"},
            prior_char_movement_plans={"c1": armed},
            updated_char_plans_out=updated_solo,
            edges=edges,
            valid_location_ids=valid_ids,
            prev_physical_stances={"c1": stance},
            location_names=loc_names,
            choice_target_ids=choice_ids,
        )
        assert end_locs["c1"] == "hub"
        assert updated_solo["c1"] is not None
        assert updated_solo["c1"].depart_next_turn is False
        assert delta is None or not any(e.kind == "route_departure" for e in delta.movement_events)

    # 2. Restrained NPC-party leader disarms entire party in place
    npc_3 = PartyRecord(id="p3", name="Trio", leader_id="c1", member_ids=["c1", "c2", "c3"], location_id="hub", movement_plan=armed)
    parties_out_lead_sup, _, _ = resolve_phase5_spatial_and_parties(
        prior_parties=[npc_3],
        start_location_id="hub",
        new_player_location_id="hub",
        all_character_locations={"c1": "hub", "c2": "hub", "c3": "hub"},
        cognitions={},
        char_deltas={},
        valid_neighbor_ids={"plaza"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t1",
        name_map={"c1": "A", "c2": "B", "c3": "C"},
        edges=edges,
        valid_location_ids=valid_ids,
        prev_physical_stances={"c1": "restrained", "c2": "standing", "c3": "standing"},
        location_names=loc_names,
    )
    p3_after = next(p for p in parties_out_lead_sup if p.id == "p3")
    assert p3_after.location_id == "hub"
    assert p3_after.movement_plan is not None and p3_after.movement_plan.depart_next_turn is False

    # 3. 3-member NPC party with restrained follower -> 2 depart as party, 1 splits behind
    dep_parties: set[str] = set()
    dep_chars: set[str] = set()
    in_tr_chars: set[str] = set()
    parties_3, locs_3, delta_3 = resolve_phase5_spatial_and_parties(
        prior_parties=[npc_3],
        start_location_id="hub",
        new_player_location_id="hub",
        all_character_locations={"c1": "hub", "c2": "hub", "c3": "hub"},
        cognitions={},
        char_deltas={},
        valid_neighbor_ids={"plaza"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t1",
        name_map={"c1": "A", "c2": "B", "c3": "C"},
        edges=edges,
        valid_location_ids=valid_ids,
        prev_physical_stances={"c1": "standing", "c2": "standing", "c3": "restrained"},
        location_names=loc_names,
        excused_departed_party_ids_out=dep_parties,
        excused_departed_char_ids_out=dep_chars,
        excused_in_transit_char_ids_out=in_tr_chars,
    )
    p3_dep = next(p for p in parties_3 if p.id == "p3")
    assert p3_dep.member_ids == ["c1", "c2"]
    assert p3_dep.movement_plan is not None and p3_dep.movement_plan.in_transit is True
    assert p3_dep.movement_plan.depart_next_turn is False
    assert "c1" in in_tr_chars and "c2" in in_tr_chars and "c3" not in dep_chars
    assert locs_3["c3"] == "hub"
    assert delta_3 is not None and any(e.kind == "route_departure" for e in delta_3.movement_events)

    # 4. 2-member NPC party with restrained follower -> departing leader receives stepped plan via updated_char_plans_out
    npc_2 = PartyRecord(id="p2", name="Duo", leader_id="c1", member_ids=["c1", "c2"], location_id="hub", movement_plan=armed)
    updated_solo_2: dict[str, MovementPlan | None] = {}
    dep_chars_2: set[str] = set()
    in_tr_2: set[str] = set()
    parties_2, _, _ = resolve_phase5_spatial_and_parties(
        prior_parties=[npc_2],
        start_location_id="hub",
        new_player_location_id="hub",
        all_character_locations={"c1": "hub", "c2": "hub"},
        cognitions={},
        char_deltas={},
        valid_neighbor_ids={"plaza"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t1",
        name_map={"c1": "A", "c2": "B"},
        updated_char_plans_out=updated_solo_2,
        edges=edges,
        valid_location_ids=valid_ids,
        prev_physical_stances={"c1": "standing", "c2": "restrained"},
        location_names=loc_names,
        excused_departed_char_ids_out=dep_chars_2,
        excused_in_transit_char_ids_out=in_tr_2,
    )
    assert all(p.id != "p2" for p in parties_2)
    assert updated_solo_2.get("c1") is not None and updated_solo_2["c1"].in_transit is True
    assert "c1" in dep_chars_2 and "c1" in in_tr_2


def test_player_exit_mode1_unpause_follow_player_precedence_and_narrator_no_double_tick() -> None:
    locs, edges = _map_hub_plaza_vault(long_hp=True)
    valid_ids = {l.id for l in locs}
    loc_names = {l.id: l.name for l in locs}

    # 1. Unarmed Mode 1 paused_on_scene unpauses immediately on player exit (dwell=0 vs dwell>0 preserved)
    unarmed_no_dwell = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=0)],
        edges=edges,
        depart_next_turn=False,
    )
    unarmed_with_dwell = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="hub", linger_minutes=15), RouteStop(location_id="plaza", linger_minutes=0)],
        edges=edges,
        depart_next_turn=False,
    )
    assert unarmed_no_dwell.status == "paused_on_scene"
    assert unarmed_with_dwell.status == "paused_on_scene" and unarmed_with_dwell.dwell_remaining_minutes == 15.0

    _, tick_plans, _, tick_evs = advance_all_offscreen_movements(
        parties=[],
        character_states={
            "c_move": _snap("c_move", "hub", plan=unarmed_no_dwell),
            "c_dwell": _snap("c_dwell", "hub", plan=unarmed_with_dwell),
        },
        character_names={"c_move": "Mover", "c_dwell": "Dweller"},
        edges=edges,
        locations=locs,
        start_player_location_id="hub",
        new_player_location_id="plaza",
        elapsed_minutes=5.0,
        skip_character_ids={"c_move", "c_dwell"},
        prev_world_timestamp="2084-06-15 08:00",
        new_world_timestamp="2084-06-15 08:05",
    )
    assert tick_plans["c_move"] is not None
    assert tick_plans["c_move"].status == "moving"
    assert tick_plans["c_move"].depart_next_turn is False
    assert tick_plans["c_dwell"] is not None
    assert tick_plans["c_dwell"].status == "dwelling"
    assert tick_plans["c_dwell"].dwell_remaining_minutes == pytest.approx(15.0)
    assert tick_evs == []

    # 2. Armed solo choosing follow_player disarms depart_next_turn and follows player; NPC party leader departs while follower follows player
    armed = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=0)],
        edges=edges,
        depart_next_turn=True,
    )
    solo_follow_updates: dict[str, MovementPlan | None] = {}
    _, follow_locs, _ = resolve_phase5_spatial_and_parties(
        prior_parties=[],
        start_location_id="hub",
        new_player_location_id="plaza",
        all_character_locations={"c_fol": "hub"},
        cognitions={
            "c_fol": CognitionBlock(
                character_id="c_fol",
                feeling="Loyal",
                want="Follow",
                thought="Follow",
                plan="Follow",
                travel_intent="follow_player",
            )
        },
        char_deltas={},
        valid_neighbor_ids={"plaza"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t1",
        name_map={"c_fol": "Folo"},
        prior_char_movement_plans={"c_fol": armed},
        updated_char_plans_out=solo_follow_updates,
        edges=edges,
        valid_location_ids=valid_ids,
        location_names=loc_names,
    )
    assert follow_locs["c_fol"] == "plaza"
    assert solo_follow_updates["c_fol"] is not None and solo_follow_updates["c_fol"].depart_next_turn is False

    # NPC party where leader departs on armed Route while follower chooses follow_player
    npc_2 = PartyRecord(id="p_split", name="Split", leader_id="c1", member_ids=["c1", "c2"], location_id="hub", movement_plan=armed)
    split_solo_updates: dict[str, MovementPlan | None] = {}
    split_dep_chars: set[str] = set()
    split_in_tr: set[str] = set()
    parties_split, locs_split, delta_split = resolve_phase5_spatial_and_parties(
        prior_parties=[npc_2],
        start_location_id="hub",
        new_player_location_id="plaza",
        all_character_locations={"c1": "hub", "c2": "hub"},
        cognitions={
            "c2": CognitionBlock(
                character_id="c2",
                feeling="Loyal",
                want="Follow",
                thought="Follow",
                plan="Follow",
                travel_intent="follow_player",
            )
        },
        char_deltas={},
        valid_neighbor_ids={"plaza"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t1",
        name_map={"c1": "Lead", "c2": "Fol"},
        updated_char_plans_out=split_solo_updates,
        edges=edges,
        valid_location_ids=valid_ids,
        location_names=loc_names,
        excused_departed_char_ids_out=split_dep_chars,
        excused_in_transit_char_ids_out=split_in_tr,
    )
    assert locs_split["c2"] == "plaza"
    assert "c1" in split_dep_chars and "c1" in split_in_tr
    assert split_solo_updates["c1"] is not None and split_solo_updates["c1"].in_transit is True
    assert delta_split is not None and any(e.kind == "route_departure" for e in delta_split.movement_events)
    assert all(p.id != "p_split" for p in parties_split)

    # 3. Narrator turn armed departure populates out sets & skips double-tick in Stage 4B
    nar_dep_parties: set[str] = set()
    nar_dep_chars: set[str] = set()
    nar_in_tr: set[str] = set()
    nar_updates: dict[str, MovementPlan | None] = {}
    _, nar_locs, nar_delta = resolve_phase5_spatial_and_parties(
        prior_parties=[],
        start_location_id="hub",
        new_player_location_id="hub",
        all_character_locations={"c1": "hub"},
        cognitions={},
        char_deltas={},
        valid_neighbor_ids={"plaza"},
        is_narrator_turn=True,
        party_action=None,
        turn_id="t2",
        name_map={"c1": "Vex"},
        prior_char_movement_plans={"c1": armed},
        updated_char_plans_out=nar_updates,
        edges=edges,
        valid_location_ids=valid_ids,
        turn_elapsed_minutes=5.0,
        location_names=loc_names,
        excused_departed_party_ids_out=nar_dep_parties,
        excused_departed_char_ids_out=nar_dep_chars,
        excused_in_transit_char_ids_out=nar_in_tr,
    )
    assert "c1" in nar_dep_chars and "c1" in nar_in_tr
    assert nar_delta is not None and any(e.kind == "route_departure" for e in nar_delta.movement_events)
    _, double_plans, _, double_evs = advance_all_offscreen_movements(
        parties=[],
        character_states={"c1": _snap("c1", nar_locs["c1"], plan=nar_updates["c1"])},
        character_names={"c1": "Vex"},
        edges=edges,
        locations=locs,
        start_player_location_id="hub",
        new_player_location_id="hub",
        elapsed_minutes=5.0,
        skip_party_ids=nar_dep_parties,
        skip_character_ids=nar_dep_chars,
    )
    assert double_plans == {} and double_evs == []


@pytest.mark.asyncio
async def test_gm_talk_propose_masking_and_confirm_roundtrip(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("gm_depart")
    persona = repo.create_persona(PersonaCreatePayload(name="Runner"), user_id)
    w, hub_id, plaza_id, _ = _seed_hub_plaza_vault_world(repo, user_id)
    c1 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Mira")
    c_buddy = seed_character(repo, owner_id=user_id, world_id=w.id, name="Buddy")
    c_off = seed_character(repo, owner_id=user_id, world_id=w.id, name="Offscreen")
    camp = repo.create_campaign(
        name="GM Depart Test",
        world_id=w.id,
        character_id=c1.id,
        character_ids=[c1.id, c_buddy.id, c_off.id],
        persona_id=persona.id,
        owner_id=user_id,
    )
    repo.override_character_location(camp.id, c_off.id, plaza_id, owner_id=user_id)
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    vis = _compute_branch_visibility(bundle)

    # 1. Eligible on-scene Route arms depart_next_turn=True; off-screen coerces False
    res_ok, _, prop_ok = await execute_gm_tool(
        repo,
        bundle=bundle,
        vis=vis,
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc_ok",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": "Mira",
                "action": "set",
                "mode": "manual",
                "route_stops": [{"location_id": plaza_id, "linger_minutes": 0}],
                "depart_next_turn": True,
                "rationale": "Mira leaves right away.",
            },
        ),
        emitted_proposals=[],
    )
    assert res_ok["status"] == "proposal_ready"
    assert prop_ok is not None
    assert prop_ok.draft.depart_next_turn is True

    _, _, prop_offscreen = await execute_gm_tool(
        repo,
        bundle=bundle,
        vis=vis,
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc_off",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": "Offscreen",
                "action": "set",
                "mode": "manual",
                "route_stops": [{"location_id": hub_id, "linger_minutes": 0}],
                "depart_next_turn": True,
                "rationale": "Offscreen return.",
            },
        ),
        emitted_proposals=[],
    )
    assert prop_offscreen is not None and prop_offscreen.draft.depart_next_turn is False

    # 2. Stop-0 linger at current room coerces depart_next_turn=False
    _, _, prop_linger = await execute_gm_tool(
        repo,
        bundle=bundle,
        vis=vis,
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc_linger",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": "Mira",
                "action": "set",
                "mode": "manual",
                "route_stops": [
                    {"location_id": hub_id, "linger_minutes": 10},
                    {"location_id": plaza_id, "linger_minutes": 0},
                ],
                "depart_next_turn": True,
                "rationale": "Wait then leave.",
            },
        ),
        emitted_proposals=[],
    )
    assert prop_linger is not None and prop_linger.draft.depart_next_turn is False

    # 3. mask_gm_movement_proposals_for_player clears depart_next_turn on clear / clear_route
    for clr_action in ("clear", "clear_route"):
        dirty_clear = GmMovementProposal(
            id=f"m_{clr_action}",
            status="pending",
            has_hidden_secret_stops=True,
            draft=GmMovementPlanProposalDraft(
                unit_kind="character",
                unit_id=c1.id,
                unit_name="Mira",
                action=clr_action,
                mode="manual",
                depart_next_turn=True,
                rationale="Clear it.",
            ),
        )
        masked = mask_gm_movement_proposals_for_player(
            [dirty_clear],
            unlock_lore=False,
            edges=w.edges,
            revealed_edge_ids=set(),
            revealed_edge_pairs=set(),
            non_secret_reachable_ids={hub_id, plaza_id},
        )
        assert masked[0].draft.depart_next_turn is False

    # 4. Persist via GM chat & confirm via /gm/movement-proposals/{id}/confirm persists depart_next_turn=True
    async def _fake_stream(*args, **kwargs):
        yield ("movement_proposals", [prop_ok])
        yield ("final_text", "Staged departure.")

    monkeypatch.setattr("app.routers.campaign_routes.gm_routes.run_gm_tool_loop", _fake_stream)
    monkeypatch.setattr(settings, "gm_tools_enabled", True)
    res_sse = client.post(
        f"/api/campaigns/{camp.id}/gm/chat",
        headers=headers,
        json={"message": "Send Mira away next turn.", "mentions": []},
    )
    assert res_sse.status_code == 200
    res_confirm = client.post(
        f"/api/campaigns/{camp.id}/gm/movement-proposals/{prop_ok.id}/confirm",
        headers=headers,
        json={"draft": prop_ok.draft.model_dump()},
    )
    assert res_confirm.status_code == 200
    bundle_after = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    mira_plan = bundle_after.character_states[c1.id].movement_plan
    assert mira_plan is not None and mira_plan.depart_next_turn is True

    # 5. Partial update (appointments only) preserves depart_next_turn=True; replacing stops resets False; clear_route clears False
    repo.update_character_movement_plan(
        camp.id,
        c1.id,
        appointments=[AppointmentEntry(scheduled_arrival_at="2084-06-15 12:00", location_id=hub_id, label="Later", linger_minutes=15)],
        owner_id=user_id,
    )
    mira_appt = repo.get_campaign_state_bundle(camp.id, owner_id=user_id).character_states[c1.id].movement_plan
    assert mira_appt is not None and mira_appt.depart_next_turn is True

    repo.update_character_movement_plan(
        camp.id,
        c1.id,
        mode="manual",
        route_stops=[RouteStop(location_id=plaza_id, linger_minutes=0)],
        owner_id=user_id,
    )
    mira_replaced = repo.get_campaign_state_bundle(camp.id, owner_id=user_id).character_states[c1.id].movement_plan
    assert mira_replaced is not None and mira_replaced.depart_next_turn is False

    # Re-arm then clear_route
    repo.update_character_movement_plan(
        camp.id,
        c1.id,
        mode="manual",
        route_stops=[RouteStop(location_id=plaza_id, linger_minutes=0)],
        depart_next_turn=True,
        owner_id=user_id,
    )
    repo.update_character_movement_plan(camp.id, c1.id, clear_route=True, owner_id=user_id)
    mira_cleared = repo.get_campaign_state_bundle(camp.id, owner_id=user_id).character_states[c1.id].movement_plan
    assert mira_cleared is not None and mira_cleared.depart_next_turn is False

    # 6. GM Talk coercion when in_party, in_transit, or blocked edge
    party_bundle = repo.create_npc_party(camp.id, [c1.id, c_buddy.id], name="Duo", owner_id=user_id)
    vis_p = _compute_branch_visibility(party_bundle)
    _, _, prop_in_party = await execute_gm_tool(
        repo,
        bundle=party_bundle,
        vis=vis_p,
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc_in_party",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": "Mira",
                "action": "set",
                "mode": "manual",
                "route_stops": [{"location_id": plaza_id, "linger_minutes": 0}],
                "depart_next_turn": True,
                "rationale": "In party coerced.",
            },
        ),
        emitted_proposals=[],
    )
    assert prop_in_party is not None and prop_in_party.draft.depart_next_turn is False

    # Coerce when in_transit=True in SQLite leaf turn or next hop blocked
    import json as _json
    duo_id = next(p.id for p in party_bundle.current_world_snapshot.parties if p.name == "Duo")
    repo.disband_party(camp.id, duo_id, owner_id=user_id)
    in_transit_plan = build_movement_plan(
        mode="manual",
        current_location_id=hub_id,
        player_location_id=plaza_id,
        route_stops=[RouteStop(location_id=plaza_id, linger_minutes=0)],
        edges=w.edges,
    ).model_copy(update={"in_transit": True, "waypoints": [hub_id, plaza_id]})
    bundle_t = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    with repo._connect() as conn:
        conn.execute(
            "UPDATE character_states SET movement_plan_json = ? WHERE turn_id = ? AND character_id = ?",
            (_json.dumps(in_transit_plan.model_dump()), bundle_t.active_branch_turns[-1].id, c1.id),
        )
        conn.commit()
    _, _, prop_transit = await execute_gm_tool(
        repo,
        bundle=repo.get_campaign_state_bundle(camp.id, owner_id=user_id),
        vis=_compute_branch_visibility(bundle_t),
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc_transit",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": "Mira",
                "action": "set",
                "mode": "manual",
                "route_stops": [{"location_id": plaza_id, "linger_minutes": 0}],
                "depart_next_turn": True,
                "rationale": "Transit coerced.",
            },
        ),
        emitted_proposals=[],
    )
    assert prop_transit is not None and prop_transit.draft.depart_next_turn is False

    from app.engine.gm_tools.movement_proposals import _build_validated_set_draft
    draft_blk, _ = _build_validated_set_draft(
        {"route_stops": [{"location_id": plaza_id, "linger_minutes": 0}]},
        unit_kind="character",
        unit_id=c_buddy.id,
        unit_name="Buddy",
        eff_mode="manual",
        clock_parseable=True,
        speed=1.0,
        dwell=0,
        loop=False,
        depart_next_turn=True,
        rationale="Blocked.",
        allowed_locs={l.id: l for l in w.locations},
        edges=[e.model_copy(update={"is_blocked": True}) for e in w.edges],
        active_loc_id=hub_id,
        unit_location_id=hub_id,
        is_in_party=False,
        is_in_transit=False,
    )
    assert draft_blk is not None and draft_blk.depart_next_turn is False


def test_audit_negative_cases_party_unpause_stay_behind_narrator_dedup_and_leader_neighbor() -> None:
    locs, edges = _map_hub_plaza_vault(long_hp=True)
    valid_ids = {l.id for l in locs}
    loc_names = {l.id: l.name for l in locs}

    # 1. Mode 1 player-exit unpause on NPC parties (dwell=0 vs dwell>0)
    p_move_plan = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=0)],
        edges=edges,
        depart_next_turn=False,
    )
    p_dwell_plan = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="hub", linger_minutes=12), RouteStop(location_id="plaza", linger_minutes=0)],
        edges=edges,
        depart_next_turn=False,
    )
    p_move = PartyRecord(id="pm", name="Movers", leader_id="c1", member_ids=["c1", "c2"], location_id="hub", movement_plan=p_move_plan)
    p_dwell = PartyRecord(id="pd", name="Dwellers", leader_id="c3", member_ids=["c3", "c4"], location_id="hub", movement_plan=p_dwell_plan)
    out_parties, _, _, _ = advance_all_offscreen_movements(
        parties=[p_move, p_dwell],
        character_states={},
        character_names={"c1": "A", "c2": "B", "c3": "C", "c4": "D"},
        edges=edges,
        locations=locs,
        start_player_location_id="hub",
        new_player_location_id="plaza",
        elapsed_minutes=5.0,
        skip_party_ids={"pm", "pd"},
        prev_world_timestamp="2084-06-15 08:00",
        new_world_timestamp="2084-06-15 08:05",
    )
    by_id = {p.id: p for p in out_parties}
    assert by_id["pm"].movement_plan is not None and by_id["pm"].movement_plan.status == "moving"
    assert by_id["pd"].movement_plan is not None and by_id["pd"].movement_plan.status == "dwelling"
    assert by_id["pd"].movement_plan.dwell_remaining_minutes == pytest.approx(12.0)

    # 2. Armed solo staying behind on player_moved=True executes route departure immediately
    armed = build_movement_plan(
        mode="manual",
        current_location_id="hub",
        player_location_id="hub",
        route_stops=[RouteStop(location_id="plaza", linger_minutes=0)],
        edges=edges,
        depart_next_turn=True,
    )
    stay_updates: dict[str, MovementPlan | None] = {}
    stay_dep_chars: set[str] = set()
    _, stay_locs, stay_delta = resolve_phase5_spatial_and_parties(
        prior_parties=[],
        start_location_id="hub",
        new_player_location_id="plaza",
        all_character_locations={"c1": "hub"},
        cognitions={},
        char_deltas={},
        valid_neighbor_ids={"plaza"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t_stay",
        name_map={"c1": "Vex"},
        prior_char_movement_plans={"c1": armed},
        updated_char_plans_out=stay_updates,
        edges=edges,
        valid_location_ids=valid_ids,
        turn_elapsed_minutes=5.0,
        location_names=loc_names,
        excused_departed_char_ids_out=stay_dep_chars,
    )
    assert stay_locs["c1"] == "hub"
    assert "c1" in stay_dep_chars
    assert stay_updates["c1"] is not None and stay_updates["c1"].in_transit is True
    assert stay_delta is not None and any(e.kind == "route_departure" for e in stay_delta.movement_events)

    # 3. Narrator player_moved=True: accompanying follower has zero duplicate in followed_player_ids,
    #    and accompanying armed leader disarms party's depart_next_turn
    p_narr_split = PartyRecord(id="pns", name="Split", leader_id="c1", member_ids=["c1", "c2"], location_id="hub", movement_plan=armed)
    _, _, narr_split_delta = resolve_phase5_spatial_and_parties(
        prior_parties=[p_narr_split],
        start_location_id="hub",
        new_player_location_id="plaza",
        all_character_locations={"c1": "hub", "c2": "hub"},
        cognitions={},
        char_deltas={},
        valid_neighbor_ids={"plaza"},
        is_narrator_turn=True,
        party_action=None,
        turn_id="t_nar_split",
        name_map={"c1": "Lead", "c2": "Fol"},
        edges=edges,
        valid_location_ids=valid_ids,
        location_names=loc_names,
        world_accompanying_char_ids={"c2"},
    )
    assert narr_split_delta is not None
    assert narr_split_delta.followed_player_ids == ["c2"]

    p_narr_lead_fol = PartyRecord(id="pnl", name="LeadFol", leader_id="c1", member_ids=["c1", "c2"], location_id="hub", movement_plan=armed)
    parties_nl, _, _ = resolve_phase5_spatial_and_parties(
        prior_parties=[p_narr_lead_fol],
        start_location_id="hub",
        new_player_location_id="plaza",
        all_character_locations={"c1": "hub", "c2": "hub"},
        cognitions={},
        char_deltas={},
        valid_neighbor_ids={"plaza"},
        is_narrator_turn=True,
        party_action=None,
        turn_id="t_nar_lead",
        name_map={"c1": "Lead", "c2": "Fol"},
        edges=edges,
        valid_location_ids=valid_ids,
        location_names=loc_names,
        world_accompanying_char_ids={"c1"},
    )
    stay_cluster = next((p for p in parties_nl if p.id == "pnl"), None)
    assert stay_cluster is None or stay_cluster.movement_plan is None or stay_cluster.movement_plan.depart_next_turn is False

    # 4. 3-member armed NPC party where leader moves_to_neighbor on stay turn: staying 2-member cluster has depart_next_turn=False
    p3_nbr = PartyRecord(id="p3n", name="Trio", leader_id="c1", member_ids=["c1", "c2", "c3"], location_id="hub", movement_plan=armed)
    parties_3n, locs_3n, _ = resolve_phase5_spatial_and_parties(
        prior_parties=[p3_nbr],
        start_location_id="hub",
        new_player_location_id="hub",
        all_character_locations={"c1": "hub", "c2": "hub", "c3": "hub"},
        cognitions={},
        char_deltas={
            "c1": CharacterAgentDelta(
                mood_label="Steady",
                location_transition="move_to_neighbor",
                target_location_id="plaza",
            )
        },
        valid_neighbor_ids={"plaza"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t_nbr",
        name_map={"c1": "A", "c2": "B", "c3": "C"},
        edges=edges,
        valid_location_ids=valid_ids,
        location_names=loc_names,
    )
    assert locs_3n["c1"] == "plaza"
    for rp in parties_3n:
        if rp.location_id == "hub" and rp.movement_plan is not None:
            assert rp.movement_plan.depart_next_turn is False
