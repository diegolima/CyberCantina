"""Comprehensive regression tests for Feature #4: Narrative Routine Intent & Excused Departures."""

from __future__ import annotations

from collections.abc import Callable
import io
import json
import zipfile
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import ModelProfile, settings
from app.db.repository import CantinaRepository
from app.schemas.actor_identity import party_contains_controlled_actor
from app.engine.choices import (
    build_directed_cognition_schema,
    build_undirected_cognition_schema,
)
from app.engine.clerk import pipeline as clerk_pipeline
from app.engine.cognition.heuristics import PriorCognitionCue
from app.engine.cognition.runner import run_phase3_multi_cognition
from app.engine.context.zone2_episodic import TurnContextBundle
from app.engine.context.zone4_ephemeral import build_zone4_ephemeral_tail_frame
from app.engine.gm_talk import _compute_branch_visibility
from app.engine.gm_tools import (
    execute_gm_tool,
    mask_gm_movement_proposals_for_player,
)
from app.engine.llm_client import llm_client
from app.engine.movement import (
    advance_all_offscreen_movements,
    build_movement_plan,
    evaluate_routine_schedule_state,
    execute_excused_departure_step,
    mask_movement_events_for_player,
)
from app.engine.parties import (
    EXCUSED_DEPARTURE_MIN_LATE_MINUTES,
    render_zone4_party_and_movement_blocks,
    resolve_character_travel_intent_enum,
    resolve_phase5_spatial_and_parties,
)
from app.engine.phase4_prose import build_offline_simulated_prose
from app.engine.routine_extractor import (
    ExtractedMovementPlanLLMOutput,
    ExtractedRoutineStopSchema,
    extract_party_routine_from_turn,
    suggest_unit_movement_plan,
)
from app.schemas.character import BaselinePsyche, CharacterRecord, CognitionBlock
from app.schemas.gm import GmMovementPlanProposalDraft, GmMovementProposal
from app.schemas.llm_tools import LlmToolCall
from app.schemas.party import (
    SECRET_ROUTINE_LOCATION_SENTINEL,
    USER_PARTY_MEMBER_ID,
    MovementEvent,
    MovementLinkOverride,
    MovementPlan,
    PartyActionSpec,
    PartyEventDelta,
    PartyRecord,
    RoutineEntry,
)
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn import (
    CampaignWorldSettings,
    CharacterAgentDelta,
    CharacterStateSnapshot,
    ChoiceResolution,
    PreTurnAnalysis,
    WorldPostTurnDelta,
    WorldStateSnapshot,
)
from app.schemas.world import (
    LocationEdge,
    LocationEdgeDraft,
    LocationNode,
    LocationNodeDraft,
    WorldGlobalRules,
    WorldRecord,
    WorldUpdatePayload,
)
from app.services.zcc_campaign_io import _remap_gm_movement_proposals_json
from tests.factories import seed_character, seed_world


def _loc(
    lid: str,
    name: str | None = None,
    *,
    is_start: bool = False,
    is_char_start: bool = False,
) -> LocationNode:
    return LocationNode(
        id=lid,
        world_id="w1",
        name=name or lid,
        summary="Room",
        description="A room.",
        is_starting_location=is_start,
        is_character_starting_location=is_char_start,
    )


def _edge(
    eid: str,
    u: str,
    v: str,
    *,
    distance_meters: int = 700,
    speed_modifier: float = 1.0,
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
        obstacles=[],
        is_blocked=is_blocked,
        is_secret=is_secret,
    )


def _map_hub_plaza_vault() -> tuple[list[LocationNode], list[LocationEdge]]:
    locs = [
        _loc("hub", "Station Hub", is_start=True),
        _loc("plaza", "Market Plaza", is_char_start=True),
        _loc("vault", "Hidden Vault", is_char_start=False),
    ]
    edges = [
        _edge("e_hp", "hub", "plaza", distance_meters=700),
        _edge("e_ph", "plaza", "hub", distance_meters=700),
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


def _seed_hub_plaza_vault_world(
    repo: CantinaRepository,
    owner_id: str,
    *,
    name: str = "Sector 9",
    starting_timestamp: str = "2084-06-15 08:00",
) -> tuple[WorldRecord, str, str, str]:
    world = seed_world(
        repo,
        owner_id=owner_id,
        name=name,
        locations=[
            LocationNodeDraft(
                key="hub",
                name="Neon Hub",
                summary="Main hub",
                description="Hub.",
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="plaza",
                name="Market Plaza",
                summary="Public plaza",
                description="Plaza.",
                is_character_starting_location=True,
            ),
            LocationNodeDraft(
                key="vault",
                name="Secret Vault",
                summary="Hidden bunker",
                description="Bunker.",
                is_character_starting_location=False,
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hub",
                to_key="plaza",
                direction_label="East",
                distance_meters=700,
            ),
            LocationEdgeDraft(
                from_key="plaza",
                to_key="vault",
                direction_label="Hatch",
                distance_meters=700,
                is_locked_or_hidden=True,
            ),
        ],
        global_rules=WorldGlobalRules(
            setting_overview="High-tech orbital station.",
            starting_timestamp=starting_timestamp,
        ),
    )
    hub_id = next(l.id for l in world.locations if l.name == "Neon Hub")
    plaza_id = next(l.id for l in world.locations if l.name == "Market Plaza")
    vault_id = next(l.id for l in world.locations if l.name == "Secret Vault")
    updated_edges = [
        e.model_copy(update={"is_secret": True})
        if vault_id in (e.from_location_id, e.to_location_id)
        else e
        for e in world.edges
    ]
    world = repo.update_world(
        world.id,
        WorldUpdatePayload(
            name=world.name,
            global_rules=world.global_rules,
            containers=world.containers,
            locations=world.locations,
            edges=updated_edges,
            lore_nodes=world.lore_nodes,
        ),
        owner_id=owner_id,
    )
    assert world is not None
    return world, hub_id, plaza_id, vault_id


def _parse_sse_events(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.split("\n\n"):
        if not block.strip():
            continue
        ev_name = "message"
        data_str = ""
        for line in block.split("\n"):
            if line.startswith("event:"):
                ev_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_str += line.split(":", 1)[1].strip()
        if data_str:
            events.append((ev_name, json.loads(data_str)))
    return events


# ---------------------------------------------------------------------------
# 1. Phase 3 Enum Gating & Dynamic Choice Schemas
# ---------------------------------------------------------------------------


def test_excuse_self_enum_gating_and_dynamic_schema() -> None:
    locs, edges = _map_hub_plaza_vault()
    valid_ids = {l.id for l in locs}
    overdue_plan = build_movement_plan(
        mode="routine",
        current_location_id="hub",
        routine_entries=[RoutineEntry(target_time="08:00", location_id="plaza", label="Shift")],
        edges=edges,
        world_timestamp="2084-06-15 07:40",
    )
    snap_solo = _snap("c_solo", "hub", plan=overdue_plan, physical_stance="standing")

    # 15m late (08:05 vs 07:50 depart for 08:00 arrival via 10m walk) -> unlocked
    assert (
        resolve_character_travel_intent_enum(
            "c_solo",
            [],
            "hub",
            player_moving=False,
            character_state=snap_solo,
            world_timestamp="2084-06-15 08:05",
            world_edges=edges,
            valid_location_ids=valid_ids,
        )
        == ["default", "excuse_self"]
    )
    assert EXCUSED_DEPARTURE_MIN_LATE_MINUTES == 15

    # 14m late (08:04 vs 07:50) -> locked
    assert (
        resolve_character_travel_intent_enum(
            "c_solo",
            [],
            "hub",
            player_moving=False,
            character_state=snap_solo,
            world_timestamp="2084-06-15 08:04",
            world_edges=edges,
            valid_location_ids=valid_ids,
        )
        is None
    )

    # Restrained / incapacitated suppressed
    for blocked_stance in ("restrained", "incapacitated"):
        assert (
            resolve_character_travel_intent_enum(
                "c_solo",
                [],
                "hub",
                player_moving=False,
                character_state=snap_solo.model_copy(update={"physical_stance": blocked_stance}),
                world_timestamp="2084-06-15 08:05",
                world_edges=edges,
                valid_location_ids=valid_ids,
            )
            is None
        )

    # Narrator, /choice target, /party invite target, player moving, player party suppressed
    assert (
        resolve_character_travel_intent_enum(
            "c_solo",
            [],
            "hub",
            player_moving=False,
            is_narrator=True,
            character_state=snap_solo,
            world_timestamp="2084-06-15 08:05",
            world_edges=edges,
            valid_location_ids=valid_ids,
        )
        is None
    )
    assert (
        resolve_character_travel_intent_enum(
            "c_solo",
            [],
            "hub",
            player_moving=False,
            choice_resolution=ChoiceResolution(
                character_id="c_solo",
                status="mandatory",
                allowed=["wait"],
            ),
            character_state=snap_solo,
            world_timestamp="2084-06-15 08:05",
            world_edges=edges,
            valid_location_ids=valid_ids,
        )
        is None
    )
    assert (
        resolve_character_travel_intent_enum(
            "c_solo",
            [],
            "hub",
            player_moving=False,
            pre_turn=PreTurnAnalysis(
                spatial_intent="stay",
                party_action=PartyActionSpec(kind="invite", target_character_ids=["c_solo"]),
            ),
            character_state=snap_solo,
            world_timestamp="2084-06-15 08:05",
            world_edges=edges,
            valid_location_ids=valid_ids,
        )
        is None
    )
    assert (
        resolve_character_travel_intent_enum(
            "c_solo",
            [],
            "hub",
            player_moving=True,
            character_state=snap_solo,
            world_timestamp="2084-06-15 08:05",
            world_edges=edges,
            valid_location_ids=valid_ids,
        )
        == ["default", "follow_player"]
    )
    player_party = PartyRecord(
        id="p_user",
        leader_id=USER_PARTY_MEMBER_ID,
        member_ids=[USER_PARTY_MEMBER_ID, "c_solo"],
        location_id="hub",
    )
    assert (
        resolve_character_travel_intent_enum(
            "c_solo",
            [player_party],
            "hub",
            player_moving=False,
            character_state=snap_solo,
            world_timestamp="2084-06-15 08:05",
            world_edges=edges,
            valid_location_ids=valid_ids,
        )
        is None
    )

    # NPC party leader vs follower
    npc_party = PartyRecord(
        id="p_npc",
        leader_id="c_lead",
        member_ids=["c_lead", "c_follow"],
        location_id="hub",
        movement_plan=overdue_plan,
    )
    assert (
        resolve_character_travel_intent_enum(
            "c_lead",
            [npc_party],
            "hub",
            player_moving=False,
            character_state=_snap("c_lead", "hub"),
            world_timestamp="2084-06-15 08:05",
            world_edges=edges,
            valid_location_ids=valid_ids,
        )
        == ["default", "excuse_self"]
    )
    assert (
        resolve_character_travel_intent_enum(
            "c_follow",
            [npc_party],
            "hub",
            player_moving=False,
            character_state=_snap("c_follow", "hub"),
            world_timestamp="2084-06-15 08:05",
            world_edges=edges,
            valid_location_ids=valid_ids,
            leader_excusing_self=True,
        )
        == ["default", "stay_behind"]
    )
    assert (
        resolve_character_travel_intent_enum(
            "c_follow",
            [npc_party],
            "hub",
            player_moving=False,
            character_state=_snap("c_follow", "hub"),
            world_timestamp="2084-06-15 08:05",
            world_edges=edges,
            valid_location_ids=valid_ids,
            leader_excusing_self=False,
            leader_excuse_eligible=False,
        )
        is None
    )

    # choices.py dynamic schema description
    undir = build_undirected_cognition_schema(
        travel_intent_enum=["default", "excuse_self"],
    )
    ti_desc = undir["properties"]["travel_intent"]["description"]
    assert "excuse_self" in ti_desc

    dir_schema = build_directed_cognition_schema(
        ChoiceResolution(character_id="c_follow", status="constrained", allowed=["Stay"]),
        travel_intent_enum=["default", "stay_behind"],
    )
    dir_desc = dir_schema["properties"]["travel_intent"]["description"]
    assert "stay_behind" in dir_desc


# ---------------------------------------------------------------------------
# 2. Multi-Char Cognition Ordering, Zone 4 & Phase 5 Excused Departures
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_phase3_leader_ordered_before_follower_and_prior_cue_propagated(
    monkeypatch: pytest.MonkeyPatch,
    empty_repo: CantinaRepository,
) -> None:
    repo = empty_repo
    user = repo.create_user(username="alice", display_name="Alice", password_hash="test_hash")
    w, hub_id, plaza_id, _vault_id = _seed_hub_plaza_vault_world(
        repo, user.id, name="City", starting_timestamp="2084-06-15 08:05"
    )
    c_follow = seed_character(repo, owner_id=user.id, world_id=w.id, name="Follower")
    c_lead = seed_character(repo, owner_id=user.id, world_id=w.id, name="Leader")
    persona = repo.create_persona(PersonaCreatePayload(name="Player"), user.id)
    camp = repo.create_campaign(
        name="Order Camp",
        world_id=w.id,
        character_id=c_follow.id,
        character_ids=[c_follow.id, c_lead.id],
        persona_id=persona.id,
        owner_id=user.id,
    )
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    leaf = bundle.active_branch_turns[-1]

    overdue_plan = build_movement_plan(
        mode="routine",
        current_location_id=hub_id,
        routine_entries=[RoutineEntry(target_time="08:00", location_id=plaza_id, label="Shift")],
        edges=w.edges,
        world_timestamp="2084-06-15 07:40",
    )
    npc_party = PartyRecord(
        id="p_npc",
        name="Patrol",
        leader_id=c_lead.id,
        member_ids=[c_lead.id, c_follow.id],
        location_id=hub_id,
        movement_plan=overdue_plan,
    )

    seen_order: list[tuple[str, str]] = []

    async def _fake_complete_structured(
        messages: list[dict[str, str]], schema_cls: Any, **kwargs: Any
    ):
        sys_txt = "\n".join(m["content"] for m in messages if m["role"] == "system")
        usr_txt = "\n".join(m["content"] for m in messages if m["role"] == "user")
        if f"You are {c_lead.name}" in sys_txt or c_lead.name in sys_txt.splitlines()[0]:
            cid = c_lead.id
        else:
            cid = c_follow.id
        seen_order.append((cid, usr_txt))
        if cid == c_lead.id:
            return schema_cls(
                feeling="Pressured",
                want="Leave for shift",
                thought="Time to go.",
                plan="Excuse self.",
                travel_intent="excuse_self",
            )
        return schema_cls(
            feeling="Calm",
            want="Stay behind",
            thought="Let leader go.",
            plan="Hold here.",
            travel_intent="stay_behind",
        )

    monkeypatch.setattr(llm_client, "complete_structured", _fake_complete_structured)

    cue_sample = PriorCognitionCue(
        character_id=c_lead.id,
        character_name=c_lead.name,
        feeling_summary="Pressured",
        want_summary="Leave",
        observable_action_hint="glances at chronometer",
        travel_intent="excuse_self",
    )
    assert cue_sample.travel_intent == "excuse_self"

    hub_loc = next(l for l in w.locations if l.id == hub_id)
    world_snap = leaf.world_snapshot.model_copy(
        update={
            "active_location_id": hub_id,
            "world_timestamp": "2084-06-15 08:05",
            "parties": [npc_party],
        }
    )
    leaf_mod = leaf.model_copy(update={"world_snapshot": world_snap})
    # Deliberately place follower FIRST in present_characters
    ctx = TurnContextBundle(
        world=w,
        branch_turns=[leaf_mod],
        leaf_turn=leaf_mod,
        active_location=hub_loc,
        neighbors=[],
        present_characters=[c_follow, c_lead],
        pre_turn=PreTurnAnalysis(spatial_intent="stay", active_speaker_id=c_follow.id),
        user_message="Good morning both of you.",
        episodic_chunks=[],
        shared_scene_items=[],
        per_character_recalled_items={},
        all_character_states={
            c_follow.id: _snap(c_follow.id, hub_id, turn_id=leaf.id),
            c_lead.id: _snap(c_lead.id, hub_id, turn_id=leaf.id),
        },
        character_name_map={c_follow.id: c_follow.name, c_lead.id: c_lead.name},
        active_parties=[npc_party],
    )
    prof = ModelProfile(provider="local", model="test", max_tokens=512)
    cogs = await run_phase3_multi_cognition(context=ctx, profile=prof, dispatch_mode="sequential")

    assert [cid for cid, _ in seen_order] == [c_lead.id, c_follow.id]
    assert cogs[c_lead.id].travel_intent == "excuse_self"
    assert cogs[c_follow.id].travel_intent == "stay_behind"
    assert "excusing themselves" in seen_order[1][1].lower()


def test_zone4_excused_departure_and_phase5_execution() -> None:
    locs, edges = _map_hub_plaza_vault()
    hub_loc = locs[0]

    # Secret target redacted in Player Mode Zone 4, hold suppressed
    secret_plan = build_movement_plan(
        mode="routine",
        current_location_id="hub",
        routine_entries=[RoutineEntry(target_time="08:00", location_id="vault", label="Secret Lab")],
        edges=edges,
        known_secret_links=[
            MovementLinkOverride(from_location_id="plaza", to_location_id="vault", bidirectional=True)
        ],
        world_timestamp="2084-06-15 07:30",
    )
    lead_state = _snap("c_lead", "hub", plan=secret_plan)
    z4 = render_zone4_party_and_movement_blocks(
        active_parties=[],
        active_location_id="hub",
        active_location_name="Station Hub",
        present_characters=[_char_stub("c_lead", "Vex")],
        pre_turn=PreTurnAnalysis(spatial_intent="stay"),
        established_cognitions={
            "c_lead": CognitionBlock(
                character_id="c_lead",
                feeling="Pressured",
                want="Go",
                thought="Must run",
                plan="Leave",
                travel_intent="excuse_self",
            )
        },
        character_name_map={"c_lead": "Vex"},
        persona_name="Player",
        character_states={"c_lead": lead_state},
        world_timestamp="2084-06-15 08:05",
        world_edges=edges,
        location_names={l.id: l.name for l in locs},
        non_secret_reachable_location_ids={"hub", "plaza"},
    )
    assert "<excused_departure>" in z4
    assert "<schedule_pressure>" not in z4
    assert "Hidden Vault" not in z4
    assert "urgent engagement" in z4.lower() or "scheduled destination" in z4.lower()

    # Single-char Zone 4 ephemeral normalization
    frame = build_zone4_ephemeral_tail_frame(
        user_message="See you later.",
        active_location=hub_loc,
        neighbors=[],
        recalled_items=[],
        character=_char_stub("c_lead", "Vex"),
        character_state=lead_state,
        world_snapshot=WorldStateSnapshot(
            turn_id="t0",
            active_location_id="hub",
            world_timestamp="2084-06-15 08:05",
            parties=[],
        ),
        pre_turn=PreTurnAnalysis(spatial_intent="stay"),
        established_cognition=CognitionBlock(
            character_id="c_lead",
            feeling="Pressured",
            want="Go",
            thought="Run",
            plan="Leave",
            travel_intent="excuse_self",
        ),
        world=type("W", (), {"locations": locs, "edges": edges, "containers": []})(),
        non_secret_reachable_location_ids={"hub", "plaza"},
    )
    assert "<excused_departure>" in frame

    # Offline prose fallback
    prose = build_offline_simulated_prose(
        user_message="Gotta run?",
        character=_char_stub("c_lead", "Vex"),
        previous_state=lead_state,
        active_location=hub_loc,
        neighbors=[],
        recalled_items=[],
        pre_turn=PreTurnAnalysis(spatial_intent="stay"),
        established_cognition=CognitionBlock(
            character_id="c_lead",
            feeling="Busy",
            want="Go",
            thought="Leave",
            plan="Leave",
            travel_intent="excuse_self",
        ),
    )
    assert "excuse myself" in prose.lower() or "excuses themselves" in prose.lower()

    # Phase 5 0-minute turn vacates Hub cleanly + skips double-advance
    plaza_plan = build_movement_plan(
        mode="routine",
        current_location_id="hub",
        routine_entries=[RoutineEntry(target_time="08:00", location_id="plaza", label="Shift")],
        edges=edges,
        world_timestamp="2084-06-15 07:40",
    )
    updated_solo: dict[str, MovementPlan | None] = {}
    departed_parties: set[str] = set()
    departed_chars: set[str] = set()
    excused_in_transit: set[str] = set()
    _res_parties_1, res_locs, party_delta_1 = resolve_phase5_spatial_and_parties(
        prior_parties=[],
        start_location_id="hub",
        new_player_location_id="hub",
        all_character_locations={"c_lead": "hub"},
        cognitions={
            "c_lead": CognitionBlock(
                character_id="c_lead",
                feeling="Pressured",
                want="Go",
                thought="Go",
                plan="Go",
                travel_intent="excuse_self",
            )
        },
        char_deltas={},
        valid_neighbor_ids={"plaza"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t1",
        name_map={"c_lead": "Vex"},
        prior_char_movement_plans={"c_lead": plaza_plan},
        updated_char_plans_out=updated_solo,
        edges=edges,
        valid_location_ids={l.id for l in locs},
        world_timestamp="2084-06-15 08:05",
        prev_world_timestamp="2084-06-15 08:05",
        turn_elapsed_minutes=0.0,
        prev_physical_stances={"c_lead": "sitting"},
        location_names={l.id: l.name for l in locs},
        excused_departed_party_ids_out=departed_parties,
        excused_departed_char_ids_out=departed_chars,
        excused_in_transit_char_ids_out=excused_in_transit,
    )
    assert "c_lead" in departed_chars
    assert "c_lead" in excused_in_transit
    assert updated_solo["c_lead"] is not None and updated_solo["c_lead"].in_transit is True
    assert party_delta_1 is not None
    assert any(ev.kind == "excused_departure" for ev in party_delta_1.movement_events)

    # Masking removes destination leakage for secret targets
    secret_ev = MovementEvent(
        unit_kind="solo",
        unit_id="c_lead",
        unit_name="Vex",
        kind="excused_departure",
        from_location_id="hub",
        to_location_id="vault",
        next_waypoint_id="vault",
        note="Vex excused themselves and set out toward Hidden Vault.",
    )
    masked = mask_movement_events_for_player(
        [secret_ev],
        edges=edges,
        revealed_edge_ids=set(),
        non_secret_reachable_ids={"hub", "plaza"},
    )
    assert masked[0].note == "Vex excused themselves and left."
    assert masked[0].to_location_id == "hub"
    assert masked[0].next_waypoint_id is None

    # Double advance is skipped via skip_character_ids=departed_chars
    _tp, tick_solo, _tl, tick_evs = advance_all_offscreen_movements(
        parties=[],
        character_states={"c_lead": _snap("c_lead", res_locs["c_lead"], plan=updated_solo["c_lead"])},
        character_names={"c_lead": "Vex"},
        edges=edges,
        locations=locs,
        start_player_location_id="hub",
        new_player_location_id="hub",
        elapsed_minutes=10.0,
        skip_character_ids=departed_chars,
        prev_world_timestamp="2084-06-15 08:05",
        new_world_timestamp="2084-06-15 08:15",
    )
    assert tick_evs == []
    assert tick_solo == {}


def test_phase5_node_anchored_in_transit_split_with_restrained_follower() -> None:
    locs, edges = _map_hub_plaza_vault()
    plaza_plan = build_movement_plan(
        mode="routine",
        current_location_id="hub",
        routine_entries=[RoutineEntry(target_time="08:00", location_id="plaza", label="Shift")],
        edges=edges,
        world_timestamp="2084-06-15 07:40",
    )
    npc_party = PartyRecord(
        id="p_patrol",
        name="Patrol",
        leader_id="c_lead",
        member_ids=["c_lead", "c_f1", "c_restrained"],
        location_id="hub",
        movement_plan=plaza_plan,
    )
    departed_parties: set[str] = set()
    departed_chars: set[str] = set()
    excused_in_transit: set[str] = set()
    updated_solo: dict[str, MovementPlan | None] = {}
    delta = PartyEventDelta(
        invite_outcomes=[],
        formed_party_ids=[],
        updated_party_ids=[],
        disbanded_party_ids=[],
        departed_member_ids=[],
        stayed_behind_ids=[],
        followed_player_ids=[],
        notes=[],
    )

    res_parties, res_locs, _delta_out = resolve_phase5_spatial_and_parties(
        prior_parties=[npc_party],
        start_location_id="hub",
        new_player_location_id="hub",
        all_character_locations={"c_lead": "hub", "c_f1": "hub", "c_restrained": "hub"},
        cognitions={
            "c_lead": CognitionBlock(
                character_id="c_lead",
                feeling="Late",
                want="Go",
                thought="Run",
                plan="Leave",
                travel_intent="excuse_self",
            ),
            "c_f1": CognitionBlock(
                character_id="c_f1",
                feeling="Loyal",
                want="Follow leader",
                thought="Follow",
                plan="Follow",
                travel_intent="default",
            ),
            "c_restrained": CognitionBlock(
                character_id="c_restrained",
                feeling="Pinned",
                want="Go",
                thought="Stuck",
                plan="Cant move",
                travel_intent="default",
            ),
        },
        char_deltas={
            "c_lead": CharacterAgentDelta(),
            "c_f1": CharacterAgentDelta(),
            "c_restrained": CharacterAgentDelta(physical_stance="restrained"),
        },
        valid_neighbor_ids={"plaza"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t1",
        name_map={"c_lead": "Lead", "c_f1": "Scout", "c_restrained": "Guard"},
        updated_char_plans_out=updated_solo,
        edges=edges,
        valid_location_ids={l.id for l in locs},
        world_timestamp="2084-06-15 08:10",
        prev_world_timestamp="2084-06-15 08:05",
        turn_elapsed_minutes=5.0,
        prev_physical_stances={"c_lead": "standing", "c_f1": "standing", "c_restrained": "restrained"},
        location_names={l.id: l.name for l in locs},
        excused_departed_party_ids_out=departed_parties,
        excused_departed_char_ids_out=departed_chars,
        excused_in_transit_char_ids_out=excused_in_transit,
    )

    # Party stays active with departing 2 members in_transit; restrained follower stays behind solo
    assert len(res_parties) == 1
    assert set(res_parties[0].member_ids) == {"c_lead", "c_f1"}
    assert res_parties[0].movement_plan is not None and res_parties[0].movement_plan.in_transit is True
    assert "c_lead" in excused_in_transit and "c_f1" in excused_in_transit
    assert "c_restrained" not in excused_in_transit
    assert res_locs["c_restrained"] == "hub"
    assert updated_solo.get("c_restrained") is None


# ---------------------------------------------------------------------------
# 3. GM Talk Movement Tools, Reload Masking, Confirm/Cancel & .zcc Roundtrip
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gm_movement_tools_masking_confirm_and_zcc_roundtrip(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("gmuser")
    persona = repo.create_persona(PersonaCreatePayload(name="Runner"), user_id)
    w, hub_id, plaza_id, vault_id = _seed_hub_plaza_vault_world(repo, user_id)
    c1 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Mira")
    c2 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Rook")
    camp = repo.create_campaign(
        name="GM Movement Test",
        world_id=w.id,
        character_id=c1.id,
        character_ids=[c1.id, c2.id],
        persona_id=persona.id,
        owner_id=user_id,
    )

    # Seed secret stop with GM mode briefly enabled, then restore Player Mode
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": True})
    res_patch = client.patch(
        f"/api/campaigns/{camp.id}/characters/{c1.id}/movement-plan",
        headers=headers,
        json={
            "mode": "routine",
            "routine_entries": [{"target_time": "09:00", "location_id": vault_id, "label": "Secret Vault Meet"}],
        },
    )
    assert res_patch.status_code == 200
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": False})

    # Verify get_movement_plans masks vault in Player Mode
    bundle_player = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    vis_player = _compute_branch_visibility(bundle_player)
    emitted_tools: list[Any] = []
    res_dict, _, prop = await execute_gm_tool(
        repo,
        bundle=bundle_player,
        vis=vis_player,
        base_world_ids=set(),
        call=LlmToolCall(id="tc1", name="get_movement_plans", arguments={"unit_id_or_name": "Mira"}),
        emitted_proposals=emitted_tools,
    )
    res_json = json.dumps(res_dict)
    assert prop is None
    assert SECRET_ROUTINE_LOCATION_SENTINEL in res_json
    assert "Secret Vault" not in res_json

    # Propose in Player Mode (visible stop while prior unmasked plan had Vault -> has_hidden_secret_stops=True)
    _, _, player_mprop = await execute_gm_tool(
        repo,
        bundle=bundle_player,
        vis=vis_player,
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc2",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": "Mira",
                "action": "set",
                "mode": "routine",
                "routine_entries": [
                    {"target_time": "12:00", "location_id": plaza_id, "label": "Lunch"},
                ],
                "rationale": "Moves Mira from Market Plaza.",
            },
        ),
        emitted_proposals=emitted_tools,
    )
    assert player_mprop is not None and player_mprop.has_hidden_secret_stops is True

    # Also test a GM-authored proposal including Vault, then switching to Player Mode for redaction & 403 confirm
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": True})
    bundle_gm = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    vis_gm = _compute_branch_visibility(bundle_gm)
    _, _, mprop = await execute_gm_tool(
        repo,
        bundle=bundle_gm,
        vis=vis_gm,
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc3",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": "Mira",
                "action": "set",
                "mode": "routine",
                "routine_entries": [
                    {"target_time": "10:00", "location_id": vault_id, "label": "Drop"},
                    {"target_time": "12:00", "location_id": plaza_id, "label": "Lunch"},
                ],
                "rationale": "Moves Mira from the Secret Vault to Market Plaza.",
            },
        ),
        emitted_proposals=[],
    )
    assert mprop is not None
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": False})

    masked_props = mask_gm_movement_proposals_for_player(
        [mprop],
        unlock_lore=False,
        edges=w.edges,
        revealed_edge_ids=set(),
        revealed_edge_pairs=set(),
        non_secret_reachable_ids={hub_id, plaza_id},
    )
    assert masked_props[0].draft.routine_entries[0].location_id == SECRET_ROUTINE_LOCATION_SENTINEL
    assert "Secret Vault" not in masked_props[0].draft.rationale

    # Persist assistant message with movement_proposal via empty-text SSE stream
    async def _fake_run_gm_tool_loop(*args, **kwargs):
        yield ("movement_proposals", [mprop])
        yield ("final_text", "")

    monkeypatch.setattr("app.routers.campaign_routes.gm_routes.run_gm_tool_loop", _fake_run_gm_tool_loop)
    monkeypatch.setattr(settings, "gm_tools_enabled", True)

    res_sse = client.post(
        f"/api/campaigns/{camp.id}/gm/chat",
        headers=headers,
        json={"message": "Update Mira's plan", "mentions": []},
    )
    assert res_sse.status_code == 200
    events = _parse_sse_events(res_sse.text)
    ev_names = [e[0] for e in events]
    assert "movement_proposal" in ev_names
    assert "done" in ev_names

    # Reload GET /gm/messages in Player Mode masks secret stops and rationale; GM Mode reveals them
    msgs_player = client.get(f"/api/campaigns/{camp.id}/gm/messages", headers=headers).json()["messages"]
    persisted_prop = next(m for m in msgs_player if m.get("movement_proposals"))["movement_proposals"][0]
    assert persisted_prop["draft"]["routine_entries"][0]["location_id"] == SECRET_ROUTINE_LOCATION_SENTINEL
    assert "Secret Vault" not in persisted_prop["draft"]["rationale"]

    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": True})
    msgs_gm = client.get(f"/api/campaigns/{camp.id}/gm/messages", headers=headers).json()["messages"]
    persisted_gm = next(m for m in msgs_gm if m.get("movement_proposals"))["movement_proposals"][0]
    assert persisted_gm["draft"]["routine_entries"][0]["location_id"] == vault_id
    assert "Secret Vault" in persisted_gm["draft"]["rationale"]
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": False})

    # Confirm in Player Mode rejects __secret__ sentinel with 403
    bad_confirm = client.post(
        f"/api/campaigns/{camp.id}/gm/movement-proposals/{persisted_prop['id']}/confirm",
        headers=headers,
        json={"draft": persisted_prop["draft"]},
    )
    assert bad_confirm.status_code == 403

    # Confirm with visible Plaza stop succeeds and returns bundle + confirmed status
    clean_draft = dict(persisted_prop["draft"])
    clean_draft["routine_entries"] = [{"target_time": "12:00", "location_id": plaza_id, "label": "Lunch"}]
    ok_confirm = client.post(
        f"/api/campaigns/{camp.id}/gm/movement-proposals/{persisted_prop['id']}/confirm",
        headers=headers,
        json={"draft": clean_draft},
    )
    assert ok_confirm.status_code == 200
    assert ok_confirm.json()["proposal"]["status"] == "confirmed"

    # Re-confirming already confirmed proposal returns 409
    dup_confirm = client.post(
        f"/api/campaigns/{camp.id}/gm/movement-proposals/{persisted_prop['id']}/confirm",
        headers=headers,
        json={"draft": clean_draft},
    )
    assert dup_confirm.status_code == 409

    # .zcc unit remapping preserves party unit_id and remaps character unit_id & location IDs
    raw_json = json.dumps(
        [
            {
                "id": "mp_c",
                "status": "pending",
                "draft": {
                    "unit_kind": "character",
                    "unit_id": c1.id,
                    "unit_name": "Mira",
                    "action": "set",
                    "mode": "routine",
                    "routine_entries": [{"target_time": "09:00", "location_id": plaza_id, "label": "Work"}],
                    "target_location_ids": [],
                },
            },
            {
                "id": "mp_p",
                "status": "pending",
                "draft": {
                    "unit_kind": "party",
                    "unit_id": "party_1",
                    "unit_name": "Guards",
                    "action": "set",
                    "mode": "manual",
                    "target_location_ids": [hub_id, plaza_id],
                    "routine_entries": [],
                },
            },
        ]
    )
    remapped = json.loads(
        _remap_gm_movement_proposals_json(
            raw_json,
            id_remap={c1.id: "new_c1", hub_id: "new_hub", plaza_id: "new_plaza"},
        )
    )
    assert remapped[0]["draft"]["unit_id"] == "new_c1"
    assert remapped[0]["draft"]["routine_entries"][0]["location_id"] == "new_plaza"
    assert remapped[1]["draft"]["unit_id"] == "party_1"
    assert remapped[1]["draft"]["target_location_ids"] == ["new_hub", "new_plaza"]

    # Full .zcc export produces valid archive containing GM movement proposals
    exp = client.post(f"/api/export/campaign/{camp.id}", headers=headers, json={"timeline_scope": "full"})
    assert exp.status_code == 200
    assert zipfile.is_zipfile(io.BytesIO(exp.content))


# ---------------------------------------------------------------------------
# 4. Magic Wand Suggest Endpoints & Routine Extractor Filtering
# ---------------------------------------------------------------------------


def test_suggest_movement_plan_campaign_and_world_endpoints(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, repo, _ = api_env
    hdr_owner, owner_id, _ = api_user_factory("owner1")
    hdr_other, other_id, _ = api_user_factory("other2")
    persona = repo.create_persona(PersonaCreatePayload(name="P"), owner_id)
    w, hub_id, plaza_id, vault_id = _seed_hub_plaza_vault_world(repo, owner_id, name="District")
    c1 = seed_character(repo, owner_id=owner_id, world_id=w.id, name="Mira")
    other_char = seed_character(repo, owner_id=other_id, name="Intruder")
    camp = repo.create_campaign(
        name="Camp",
        world_id=w.id,
        character_id=c1.id,
        character_ids=[c1.id],
        persona_id=persona.id,
        owner_id=owner_id,
    )

    async def _fake_complete_structured(*args, **kwargs):
        return ExtractedMovementPlanLLMOutput(
            has_routine=True,
            mode="routine",
            routine_entries=[
                ExtractedRoutineStopSchema(target_time="bad-time", location_id=plaza_id, label="Bad"),
                ExtractedRoutineStopSchema(target_time="11:00", location_id="loc_does_not_exist", label="Ghost"),
                ExtractedRoutineStopSchema(target_time="09:00", location_id=vault_id, label="Vault Visit"),
                ExtractedRoutineStopSchema(target_time="14:00", location_id=plaza_id, label="Market Round"),
                ExtractedRoutineStopSchema(target_time="07:00", location_id=hub_id, label="Briefing"),
            ],
            waypoint_location_ids=["loc_does_not_exist", vault_id, plaza_id],
            loop=True,
            dwell_minutes=15,
            unit_speed_modifier=1.2,
            rationale="Grounded test plan.",
        )

    monkeypatch.setattr(llm_client, "complete_structured", _fake_complete_structured)

    # Campaign suggest in Player Mode excludes vault_id & hallucinated ID, sorts chronological HH:MM
    res_player = client.post(
        f"/api/campaigns/{camp.id}/movement-plan/suggest",
        headers=hdr_owner,
        json={"unit_kind": "character", "unit_id": c1.id, "preferred_mode": "routine"},
    )
    assert res_player.status_code == 200
    body_p = res_player.json()
    assert body_p["mode"] == "routine"
    locs_p = [e["location_id"] for e in body_p["routine_entries"]]
    assert vault_id not in locs_p and "loc_does_not_exist" not in locs_p
    assert locs_p == [hub_id, plaza_id]
    assert [e["target_time"] for e in body_p["routine_entries"]] == ["07:00", "14:00"]

    # World suggest strictly filters to spawn pool + enforces owner_id on world and member_ids
    res_world = client.post(
        f"/api/worlds/{w.id}/movement-plan/suggest",
        headers=hdr_owner,
        json={"unit_kind": "character", "member_ids": [c1.id], "preferred_mode": "routine"},
    )
    assert res_world.status_code == 200
    assert all(e["location_id"] in {hub_id, plaza_id} for e in res_world.json()["routine_entries"])

    # Cross-user character IDOR rejected across both unit_id and member_ids (character & party)
    for idor_payload in (
        {"unit_kind": "character", "member_ids": [other_char.id], "preferred_mode": "routine"},
        {"unit_kind": "character", "unit_id": other_char.id, "preferred_mode": "routine"},
        {"unit_kind": "party", "member_ids": [c1.id, other_char.id], "preferred_mode": "routine"},
    ):
        res_idor_char = client.post(
            f"/api/worlds/{w.id}/movement-plan/suggest",
            headers=hdr_owner,
            json=idor_payload,
        )
        assert res_idor_char.status_code in (403, 404)

    # Cross-user world IDOR rejected
    res_idor_world = client.post(
        f"/api/worlds/{w.id}/movement-plan/suggest",
        headers=hdr_other,
        json={"unit_kind": "character", "preferred_mode": "routine"},
    )
    assert res_idor_world.status_code in (403, 404)

    # Custom-calendar world returns 422 on world suggest
    w_custom = seed_world(
        repo,
        owner_id=owner_id,
        name="CustomClockWorld",
        locations=[
            LocationNodeDraft(key="a", name="A", summary="A", description="A", is_starting_location=True),
            LocationNodeDraft(
                key="b",
                name="B",
                summary="B",
                description="B",
                is_character_starting_location=True,
            ),
        ],
        global_rules=WorldGlobalRules(
            setting_overview="Custom clock sector.",
            starting_timestamp="Day 3, Dusk",
        ),
    )
    res_422 = client.post(
        f"/api/worlds/{w_custom.id}/movement-plan/suggest",
        headers=hdr_owner,
        json={"unit_kind": "character", "preferred_mode": "routine"},
    )
    assert res_422.status_code == 422


# ---------------------------------------------------------------------------
# 5. Opt-In Phase 5 Clerk Routine Extraction (`auto_extract_party_routines`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_auto_extract_party_routines_opt_in_and_boundaries(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = empty_repo
    user = repo.create_user(username="u1", display_name="User 1", password_hash="test_hash")
    w, hub_id, plaza_id, _vault_id = _seed_hub_plaza_vault_world(repo, user.id, name="Town")
    c1 = seed_character(repo, owner_id=user.id, world_id=w.id, name="Alice")
    c2 = seed_character(repo, owner_id=user.id, world_id=w.id, name="Bob")
    persona = repo.create_persona(PersonaCreatePayload(name="Player"), user.id)
    camp = repo.create_campaign(
        name="OptIn Camp",
        world_id=w.id,
        character_id=c1.id,
        character_ids=[c1.id, c2.id],
        persona_id=persona.id,
        owner_id=user.id,
    )

    extract_calls = 0

    async def _fake_extract_party_routine_from_turn(**kwargs):
        nonlocal extract_calls
        extract_calls += 1
        from app.engine.routine_extractor import ExtractedRoutineResult

        allowed = {l.id for l in kwargs["allowed_locations"]}
        assert all(loc.name != "Secret Vault" for loc in kwargs["allowed_locations"])
        target = plaza_id if plaza_id in allowed else hub_id
        return ExtractedRoutineResult(
            has_routine=True,
            mode="routine",
            routine_entries=[RoutineEntry(target_time="10:00", location_id=target, label="Watch")],
            rationale="Auto extracted.",
        )

    monkeypatch.setattr(
        clerk_pipeline,
        "extract_party_routine_from_turn",
        _fake_extract_party_routine_from_turn,
    )

    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    leaf = bundle.active_branch_turns[-1]
    hub_loc = next(l for l in w.locations if l.id == hub_id)

    async def _fake_phase5_llm(
        messages: list[dict[str, str]], schema_cls: Any, **kwargs: Any
    ):
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=10, transition_type="move_to_neighbor")
        if schema_cls is CharacterAgentDelta:
            return CharacterAgentDelta(mood_label="Steady")
        raise AssertionError(schema_cls)

    monkeypatch.setattr(llm_client, "complete_structured", _fake_phase5_llm)

    # Case A: Default auto_extract_party_routines=False triggers 0 calls on player-party conversion
    t1_id = "turn_split_disabled"
    player_party_initial = PartyRecord(
        id="p_shared",
        name="Shared Team",
        leader_id=USER_PARTY_MEMBER_ID,
        member_ids=[USER_PARTY_MEMBER_ID, c1.id, c2.id],
        location_id=hub_id,
    )
    turn1 = repo.save_turn_node(
        turn_id=t1_id,
        campaign_id=camp.id,
        parent_turn_id=leaf.id,
        depth_index=1,
        user_message="I'm heading to the Plaza alone; you two take a shift at the Hub.",
        actor_id=c1.id,
        raw_prose="Alice and Bob nod while the player heads out toward Market Plaza.",
        cognition=CognitionBlock(feeling="Focused", want="Watch Hub", plan="Hold"),
        cognitions={
            c1.id: CognitionBlock(
                character_id=c1.id,
                feeling="Focused",
                want="Watch Hub",
                plan="Hold",
                travel_intent="stay_behind",
            ),
            c2.id: CognitionBlock(
                character_id=c2.id,
                feeling="Focused",
                want="Watch Hub",
                plan="Hold",
                travel_intent="stay_behind",
            ),
        },
        pre_turn=PreTurnAnalysis(
            spatial_intent="move_known",
            target_location_id=plaza_id,
            active_speaker_id=c1.id,
            speaker_order=[c1.id, c2.id],
        ),
        world_snapshot=leaf.world_snapshot.model_copy(
            update={
                "turn_id": t1_id,
                "active_location_id": hub_id,
                "parties": [player_party_initial],
            }
        ),
        character_state=leaf.character_states[c1.id].model_copy(update={"turn_id": t1_id}),
        extra_character_states=[leaf.character_states[c2.id].model_copy(update={"turn_id": t1_id})],
        recalled_items=[],
    )
    await clerk_pipeline.run_phase5_post_turn_clerk(
        repo=repo,
        campaign_id=camp.id,
        world_id=w.id,
        completed_turn=turn1,
        character=c1,
        active_location=hub_loc,
        neighbors=bundle.neighbor_locations,
        all_participants=[c1, c2],
        present_characters=[c1, c2],
    )
    assert extract_calls == 0

    # Case B: Enable opt-in auto_extract_party_routines -> triggers cleanly when new NPC party forms/converts
    assert camp.world_settings.auto_extract_party_routines is False
    updated_camp = repo.update_campaign_world_settings(
        camp.id,
        CampaignWorldSettings(
            describe_on_first_visit=True,
            unlock_lore=False,
            auto_spawn_props_on_search_crit=False,
            auto_extract_party_routines=True,
        ),
        owner_id=user.id,
    )
    assert updated_camp is not None and updated_camp.campaign.world_settings.auto_extract_party_routines is True

    t2_id = "turn_split_enabled"
    turn2 = repo.save_turn_node(
        turn_id=t2_id,
        campaign_id=camp.id,
        parent_turn_id=leaf.id,
        depth_index=1,
        user_message="You two patrol the Plaza at 10:00 while I scout.",
        actor_id=c1.id,
        raw_prose="Alice and Bob nod and agree to split off for patrol.",
        cognition=CognitionBlock(feeling="Focused", want="Patrol", plan="Patrol"),
        cognitions={
            c1.id: CognitionBlock(
                character_id=c1.id,
                feeling="Focused",
                want="Patrol",
                plan="Patrol",
                travel_intent="stay_behind",
            ),
            c2.id: CognitionBlock(
                character_id=c2.id,
                feeling="Focused",
                want="Patrol",
                plan="Patrol",
                travel_intent="stay_behind",
            ),
        },
        pre_turn=PreTurnAnalysis(
            spatial_intent="move_known",
            target_location_id=plaza_id,
            active_speaker_id=c1.id,
            speaker_order=[c1.id, c2.id],
        ),
        world_snapshot=leaf.world_snapshot.model_copy(
            update={
                "turn_id": t2_id,
                "active_location_id": hub_id,
                "parties": [player_party_initial],
            }
        ),
        character_state=leaf.character_states[c1.id].model_copy(update={"turn_id": t2_id}),
        extra_character_states=[leaf.character_states[c2.id].model_copy(update={"turn_id": t2_id})],
        recalled_items=[],
    )
    await clerk_pipeline.run_phase5_post_turn_clerk(
        repo=repo,
        campaign_id=camp.id,
        world_id=w.id,
        completed_turn=turn2,
        character=c1,
        active_location=hub_loc,
        neighbors=bundle.neighbor_locations,
        all_participants=[c1, c2],
        present_characters=[c1, c2],
    )
    assert extract_calls == 1
    b_after = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    converted_npc_parties = [
        p for p in (b_after.current_world_snapshot.parties or []) if USER_PARTY_MEMBER_ID not in p.member_ids
    ]
    assert len(converted_npc_parties) == 1
    assert converted_npc_parties[0].movement_plan is not None
    assert converted_npc_parties[0].movement_plan.mode == "routine"
    saved_t2 = b_after.active_branch_turns[-1]
    ext_evs = [
        ev
        for ev in (
            saved_t2.post_turn.party_event_delta.movement_events
            if saved_t2.post_turn and saved_t2.post_turn.party_event_delta
            else []
        )
        if ev.kind == "auto_extracted_routine"
    ]
    assert len(ext_evs) == 1
    assert "Plaza" not in ext_evs[0].note

    # Direct extractor filtering & custom-clock fallback checks
    async def _fake_extract_llm(*args, **kwargs):
        return ExtractedMovementPlanLLMOutput(
            has_routine=True,
            mode="routine",
            routine_entries=[ExtractedRoutineStopSchema(target_time="10:00", location_id=plaza_id, label="Patrol")],
            waypoint_location_ids=[],
            loop=False,
            dwell_minutes=0,
            unit_speed_modifier=1.0,
            rationale="Patrol plaza.",
        )

    monkeypatch.setattr(llm_client, "complete_structured", _fake_extract_llm)
    direct = await extract_party_routine_from_turn(
        party_name="Scouts",
        member_names=["Alice", "Bob"],
        party_location_id=hub_id,
        shared_goal="Guard Plaza",
        user_message="Patrol Plaza at 10:00",
        turn_prose="Alice and Bob take the 10:00 shift.",
        allowed_locations=[l for l in w.locations if l.name != "Secret Vault"],
        edges=w.edges,
        world_timestamp="2084-06-15 08:10",
        clerk_profile=ModelProfile(provider="local", model="test", max_tokens=256),
    )
    assert direct.has_routine is True
    assert direct.routine_entries[0].location_id == plaza_id

    res_suggest = await suggest_unit_movement_plan(
        unit_kind="character",
        unit_name="Alice",
        character_summaries=["Alice: Vigilant scout"],
        start_location_id=hub_id,
        allowed_locations=[l for l in w.locations if l.name != "Secret Vault"],
        edges=w.edges,
        world_timestamp="Day 4, Dawn",
        preferred_mode="routine",
        clerk_profile=ModelProfile(provider="local", model="test", max_tokens=256),
    )
    assert res_suggest.mode == "manual"


@pytest.mark.asyncio
async def test_adversarial_audit_regression_fixes(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify security, masking, validation, and multi-hop fixes from the adversarial audit."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("audituser")
    persona = repo.create_persona(PersonaCreatePayload(name="Player"), user_id)
    w, hub_id, plaza_id, vault_id = _seed_hub_plaza_vault_world(repo, user_id)
    c_party_mate = seed_character(repo, owner_id=user_id, world_id=w.id, name="Lyra")
    c_solo = seed_character(repo, owner_id=user_id, world_id=w.id, name="Vex")
    camp = repo.create_campaign(
        name="Audit Regression Campaign",
        world_id=w.id,
        character_id=c_party_mate.id,
        character_ids=[c_party_mate.id, c_solo.id],
        persona_id=persona.id,
        start_in_party_character_ids=[c_party_mate.id],
        owner_id=user_id,
    )

    # 1. mask_gm_movement_proposals_for_player handles action="clear" & empty routine drafts without HTTP 500
    clear_prop = GmMovementProposal(
        id="mprop_clear_1",
        status="pending",
        has_hidden_secret_stops=True,
        draft=GmMovementPlanProposalDraft(
            unit_kind="character",
            unit_id=c_solo.id,
            unit_name="Vex",
            action="clear",
            mode="routine",
            routine_entries=[],
            target_location_ids=[],
            rationale="Clearing Vex's secret Secret Vault schedule.",
        ),
    )
    masked_clear = mask_gm_movement_proposals_for_player(
        [clear_prop],
        unlock_lore=False,
        edges=w.edges,
        revealed_edge_ids=set(),
        revealed_edge_pairs=set(),
        non_secret_reachable_ids={hub_id, plaza_id},
    )
    assert len(masked_clear) == 1
    assert masked_clear[0].draft.action == "clear"
    assert masked_clear[0].draft.rationale == ""

    # Persist an assistant message with both a clear proposal (secret-flagged) and a set proposal with Vault
    set_vault_prop = GmMovementProposal(
        id="mprop_vault_1",
        status="pending",
        has_hidden_secret_stops=True,
        draft=GmMovementPlanProposalDraft(
            unit_kind="character",
            unit_id=c_solo.id,
            unit_name="Vex",
            action="set",
            mode="routine",
            routine_entries=[
                RoutineEntry(target_time="11:00", location_id=vault_id, label="Stash"),
                RoutineEntry(target_time="15:00", location_id=plaza_id, label="Patrol"),
            ],
            target_location_ids=[],
            rationale="Sends Vex to Secret Vault.",
        ),
    )

    async def _fake_stream(*args, **kwargs):
        yield ("movement_proposals", [clear_prop, set_vault_prop])
        yield ("final_text", "Proposed updates.")

    monkeypatch.setattr("app.routers.campaign_routes.gm_routes.run_gm_tool_loop", _fake_stream)
    monkeypatch.setattr(settings, "gm_tools_enabled", True)
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": True})
    res_sse = client.post(
        f"/api/campaigns/{camp.id}/gm/chat",
        headers=headers,
        json={"message": "Stage proposals", "mentions": []},
    )
    assert res_sse.status_code == 200

    # Switch back to Player Mode and verify GET /gm/messages does not 500 on action="clear" & masks Vault
    client.patch(f"/api/campaigns/{camp.id}/world-settings", headers=headers, json={"unlock_lore": False})
    res_msgs = client.get(f"/api/campaigns/{camp.id}/gm/messages", headers=headers)
    assert res_msgs.status_code == 200
    assert vault_id not in res_msgs.text
    assert "Secret Vault" not in res_msgs.text

    # 2. PATCH cancel masks secret stops/rationale in Player Mode & 409s on replay
    res_cancel = client.patch(
        f"/api/campaigns/{camp.id}/gm/movement-proposals/mprop_vault_1",
        headers=headers,
        json={"status": "cancelled"},
    )
    assert res_cancel.status_code == 200
    assert res_cancel.json()["proposal"]["status"] == "cancelled"
    assert vault_id not in res_cancel.text
    assert "Secret Vault" not in res_cancel.text
    assert res_cancel.json()["proposal"]["draft"]["rationale"] == ""

    res_cancel_again = client.patch(
        f"/api/campaigns/{camp.id}/gm/movement-proposals/mprop_vault_1",
        headers=headers,
        json={"status": "cancelled"},
    )
    assert res_cancel_again.status_code == 409

    # 3. propose_movement_plan warns (paused) for player-party members while unknown/player-party suggest still 404/422
    bundle_now = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    vis_now = _compute_branch_visibility(bundle_now)
    player_party = next(
        p
        for p in bundle_now.current_world_snapshot.parties
        if party_contains_controlled_actor(
            p.member_ids,
            persona_character_id=bundle_now.campaign.persona_character_id,
            active_pov_actor_id=bundle_now.campaign.active_pov_actor_id,
        )
    )
    ok_dict, _, paused_prop = await execute_gm_tool(
        repo,
        bundle=bundle_now,
        vis=vis_now,
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc_pp",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": "Lyra",
                "action": "set",
                "mode": "manual",
                "target_location_ids": [plaza_id],
            },
        ),
        emitted_proposals=[],
    )
    assert paused_prop is not None
    assert ok_dict["status"] == "proposal_ready"
    assert paused_prop.validation_warning is not None
    assert "paused" in paused_prop.validation_warning.lower()

    res_unk_party = client.post(
        f"/api/campaigns/{camp.id}/movement-plan/suggest",
        headers=headers,
        json={"unit_kind": "party", "unit_id": "nonexistent_party", "preferred_mode": "routine"},
    )
    assert res_unk_party.status_code == 404

    res_player_party = client.post(
        f"/api/campaigns/{camp.id}/movement-plan/suggest",
        headers=headers,
        json={"unit_kind": "party", "unit_id": player_party.id, "preferred_mode": "routine"},
    )
    assert res_player_party.status_code == 422

    # 4. evaluate_routine_schedule_state redacts secret target on unparseable clock and missing target blocked_reason
    secret_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="10:00", location_id="ghost_vault", label="Secret Lab")],
        waypoints=["hub"],
    )
    cue_unparseable = evaluate_routine_schedule_state(
        secret_plan,
        current_location_id="hub",
        world_timestamp="Custom Era, Day 1",
        edges=w.edges,
        valid_location_ids={hub_id, plaza_id},
        non_secret_reachable_ids={hub_id, plaza_id},
    )
    assert cue_unparseable.is_secret_target is True
    assert cue_unparseable.target_location_id is None
    assert cue_unparseable.label is None

    cue_missing_secret = evaluate_routine_schedule_state(
        secret_plan,
        current_location_id="hub",
        world_timestamp="2084-06-15 09:00",
        edges=w.edges,
        valid_location_ids={hub_id, plaza_id},
        non_secret_reachable_ids={hub_id, plaza_id},
    )
    assert cue_missing_secret.is_secret_target is True
    assert cue_missing_secret.blocked_reason is not None
    assert "ghost_vault" not in cue_missing_secret.blocked_reason

    # 5. execute_excused_departure_step emits strict 1-hop to_location_id & next_waypoint_id=None once hop 1 finishes
    chain_locs = [_loc("hub", "Hub", is_start=True), _loc("mid", "Midway"), _loc("end", "Endpoint")]
    chain_edges = [
        _edge("e1", "hub", "mid", distance_meters=700),  # 10 min
        _edge("e2", "mid", "hub", distance_meters=700),
        _edge("e3", "mid", "end", distance_meters=700),  # 10 min
        _edge("e4", "end", "mid", distance_meters=700),
    ]
    chain_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="08:00", location_id="end", label="Shift")],
        waypoints=["hub"],
        scheduled_arrival_at="2084-06-15 08:00",
    )
    stepped_loc, stepped_plan, step_events = execute_excused_departure_step(
        unit_kind="solo",
        unit_id="vex",
        unit_name="Vex",
        party_id=None,
        character_id="vex",
        current_location_id="hub",
        plan=chain_plan,
        edges=chain_edges,
        valid_location_ids={"hub", "mid", "end"},
        location_names={l.id: l.name for l in chain_locs},
        turn_elapsed_minutes=15.0,
        player_location_id="hub",
        prev_world_timestamp="2084-06-15 08:10",
        new_world_timestamp="2084-06-15 08:25",
    )
    assert stepped_loc == "mid"
    assert stepped_plan.in_transit is True
    dep_ev = next(ev for ev in step_events if ev.kind == "excused_departure")
    assert dep_ev.from_location_id == "hub"
    assert dep_ev.to_location_id == "mid"
    assert dep_ev.next_waypoint_id is None
    assert "Midway" in dep_ev.note

    # 6. _remap_gm_movement_proposals_json drops unmapped characters/locations and preserves __secret__
    raw_remap_input = json.dumps(
        [
            {
                "id": "old_drop",
                "draft": {
                    "unit_kind": "character",
                    "unit_id": "unmapped_char",
                    "unit_name": "Ghost",
                    "action": "set",
                    "mode": "routine",
                    "routine_entries": [],
                    "target_location_ids": [],
                },
            },
            {
                "id": "old_keep",
                "draft": {
                    "unit_kind": "character",
                    "unit_id": "old_c1",
                    "unit_name": "Vex",
                    "action": "set",
                    "mode": "routine",
                    "routine_entries": [
                        {"target_time": "09:00", "location_id": "old_loc1", "label": "Ok"},
                        {"target_time": "10:00", "location_id": "unmapped_loc", "label": "Drop"},
                        {"target_time": "11:00", "location_id": "__secret__", "label": None},
                    ],
                    "target_location_ids": ["old_loc1", "unmapped_loc", "__secret__"],
                },
            },
        ]
    )
    remapped_parsed = json.loads(
        _remap_gm_movement_proposals_json(raw_remap_input, {"old_c1": "new_c1", "old_loc1": "new_loc1"})
    )
    assert len(remapped_parsed) == 1
    assert remapped_parsed[0]["draft"]["unit_id"] == "new_c1"
    assert [e["location_id"] for e in remapped_parsed[0]["draft"]["routine_entries"]] == ["new_loc1", "__secret__"]
    assert remapped_parsed[0]["draft"]["target_location_ids"] == ["new_loc1", "__secret__"]

    # 7. extract_party_routine_from_turn rejects stationary Mode 2 routine (all stops == party_location_id)
    async def _fake_stationary_llm(*args, **kwargs):
        return ExtractedMovementPlanLLMOutput(
            has_routine=True,
            mode="routine",
            routine_entries=[ExtractedRoutineStopSchema(target_time="10:00", location_id=hub_id, label="Idle")],
            waypoint_location_ids=[],
            loop=False,
            dwell_minutes=0,
            unit_speed_modifier=1.0,
            rationale="Stay at hub.",
        )

    monkeypatch.setattr(llm_client, "complete_structured", _fake_stationary_llm)
    stationary_res = await extract_party_routine_from_turn(
        party_name="Scouts",
        member_names=["Lyra", "Vex"],
        party_location_id=hub_id,
        shared_goal="Hold",
        user_message="Stay at hub",
        turn_prose="They stay in the hub all day.",
        allowed_locations=[l for l in w.locations if l.name != "Secret Vault"],
        edges=w.edges,
        world_timestamp="2084-06-15 08:10",
        clerk_profile=ModelProfile(provider="local", model="test", max_tokens=256),
    )
    assert stationary_res.has_routine is False
