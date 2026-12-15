"""End-to-end and unit test suite for Bidirectional Threshold Interactions (Directions A & B)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from types import SimpleNamespace
from typing import Any

import pytest

from app.config import settings
from app.db.repository import CantinaRepository
from app.db.turn_verbatim import _parse_verbatim_turn_metadata
from app.engine.appointment_outcome_effects import compute_appointment_outcome_effects
from app.engine.bundled_activation import filter_eligible_mention_characters
from app.engine.clerk.context import ClerkTurnContext
from app.engine.clerk.remote_comms import _apply_uncovered_remote_whisper_fallback
from app.engine.clerk.threshold import (
    apply_threshold_spatial_override_before_stage1,
    reconcile_threshold_characters,
    reconcile_threshold_post_turn,
)
from app.engine.cognition.runner import run_phase3_multi_cognition
from app.engine.cognition.threshold import (
    build_threshold_cognition_schema,
    build_threshold_cognition_user_prompt,
    execute_threshold_cognition_entry,
)
from app.engine.cognition.xml_parser import parse_cognition_xml
from app.engine.context.lore_scope import (
    did_character_witness_turn,
    did_character_witness_turn_physically,
)
from app.engine.context.threshold import (
    build_zone4_threshold_block,
    can_npc_open_threshold_edge,
    format_threshold_visitors_cue,
)
from app.engine.mentions import decompose_user_message
from app.engine.movement import (
    advance_all_offscreen_movements,
    advance_all_offscreen_movements_with_appointments,
    build_movement_plan,
    find_threshold_approach_path,
    mask_movement_events_for_player,
    mask_movement_plan_for_player,
    preview_wait_interruption,
)
from app.engine.movement.appointment_trace import normalize_plan_after_archive
from app.engine.phase1_pre.threshold import (
    MAX_THRESHOLD_TARGETS_PER_TURN,
    collect_adjacent_threshold_character_ids,
    collect_waiting_visitor_targets,
    detect_threshold_target_heuristic,
    get_blocked_visible_neighbors,
    parse_knock_slash_command,
    resolve_phase1_threshold_targets,
)
from app.engine.phase2_context import assemble_four_zone_messages
from app.engine.phase4_prose import build_offline_simulated_prose, stream_phase4_prose
from app.engine.phase5_clerk import run_phase5_post_turn_clerk
from app.engine.spatial_access import (
    clamp_door_decision_for_capability,
    resolve_multi_occupant_door_outcome,
)
from app.routers.campaign_routes.turn_exec.context_setup import _resolve_deterministic_wait
from app.schemas.character import CharacterStateSnapshot, CognitionBlock, ItemInstance
from app.schemas.party import (
    AppointmentAttendee,
    AppointmentEntry,
    MovementEvent,
    MovementLinkOverride,
    MovementPlan,
    PartyRecord,
    RouteStop,
    RoutineEntry,
    pause_plan_in_party,
)
from app.schemas.persona import PersonaRecord
from app.schemas.turn import (
    CharacterAgentDelta,
    Phase3ProgressEvent,
    Phase3RosterEntry,
    PreTurnAnalysis,
    TurnNodeRecord,
    TurnSubmitRequest,
    WorldPostTurnDelta,
    WorldStateSnapshot,
)
from app.schemas.world import (
    LocationEdgeDraft,
    LocationNode,
    LocationNodeDraft,
    NeighborLocationView,
    WorldGlobalRules,
    WorldRecord,
)
from tests.factories import seed_character, seed_user, seed_world


def _build_threshold_world(repo: CantinaRepository) -> tuple[Any, WorldRecord, dict[str, LocationNode]]:
    user = seed_user(repo)
    world = seed_world(
        repo,
        owner_id=user.id,
        name="Threshold Station",
        global_rules=WorldGlobalRules(
            genre="Sci-Fi Noir",
            tone="Tense",
            setting_overview="Orbital deck with locked compartments.",
            tech_or_magic_rules="Physical bulkheads and keycards.",
            starting_timestamp="2094-11-14 10:00",
            remote_comms_enabled=False,
        ),
        locations=[
            LocationNodeDraft(
                key="lobby", name="Dock Lobby", summary="Main concourse.",
                description="Rain patters across skylights.", environmental_tags=["bench"],
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="hall", name="Corridor 2B", summary="Narrow crew hall.",
                description="Metal deckplates echo footsteps.", environmental_tags=["bulkhead"],
            ),
            LocationNodeDraft(
                key="quarters", name="Player Quarters", summary="Private bunk.",
                description="A reinforced cabin with heavy deadbolt.", environmental_tags=["bunk"],
            ),
            LocationNodeDraft(
                key="office", name="Captain Office", summary="Locked command room.",
                description="Steel desk and keypad hatch.", environmental_tags=["desk"],
            ),
            LocationNodeDraft(
                key="secret", name="Secret Alcove", summary="Hidden maintenance void.",
                description="Dusty relay panel.", environmental_tags=["panel"],
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="lobby", to_key="hall",
                direction_label="Walk north to Corridor 2B",
                reverse_direction_label="Walk south to Dock Lobby",
                compass_direction="N", distance_meters=1050,  # 15m at 70 m/min
            ),
            LocationEdgeDraft(
                from_key="hall", to_key="quarters",
                direction_label="Heavy oak door to Player Quarters",
                reverse_direction_label="Oak door out to Corridor 2B",
                compass_direction="W", distance_meters=70,
                obstacles=["Heavy deadbolt"], is_blocked=True,
            ),
            LocationEdgeDraft(
                from_key="hall", to_key="office",
                direction_label="Armored hatch to Captain Office",
                reverse_direction_label="Hatch out to Corridor 2B",
                compass_direction="E", distance_meters=70,
                obstacles=["Keypad lock"], is_blocked=True,
            ),
            LocationEdgeDraft(
                from_key="hall", to_key="secret",
                direction_label="Hidden crawlway",
                reverse_direction_label="Hidden crawlway out",
                compass_direction="N", distance_meters=70,
                is_blocked=True, is_secret=True,
            ),
        ],
    )
    return user, world, {loc.name: loc for loc in world.locations}


def _persona(owner_id: str) -> PersonaRecord:
    return PersonaRecord(
        id="persona_1",
        owner_id=owner_id,
        name="Alex",
        created_at="2094-11-14T10:00:00Z",
        updated_at="2094-11-14T10:00:00Z",
    )


def _snapshot(
    cid: str, loc_id: str, plan: MovementPlan | None = None, *, equipped: Sequence[ItemInstance] = ()
) -> CharacterStateSnapshot:
    return CharacterStateSnapshot(
        turn_id="t0",
        character_id=cid,
        current_location_id=loc_id,
        mood_label="Composed",
        valence=0.1,
        arousal=0.3,
        active_want="Maintain watch",
        active_plan="Hold steady",
        equipped=list(equipped),
        movement_plan=plan,
    )


def _apply_offscreen_result(
    states: Mapping[str, CharacterStateSnapshot],
    res: Any,
) -> dict[str, CharacterStateSnapshot]:
    updated: dict[str, CharacterStateSnapshot] = {}
    for cid, st in states.items():
        next_loc = res.moved_char_locations.get(cid, st.current_location_id)
        next_plan = res.char_plans.get(cid, st.movement_plan)
        updated[cid] = st.model_copy(update={"current_location_id": next_loc, "movement_plan": next_plan})
    return updated


def _neighbors_from_world(
    world: WorldRecord, from_loc_id: str, locs_by_id: dict[str, LocationNode], *, include_secret: bool = False
) -> list[NeighborLocationView]:
    out: list[NeighborLocationView] = []
    for e in world.edges:
        if e.from_location_id != from_loc_id or (e.is_secret and not include_secret):
            continue
        out.append(
            NeighborLocationView(
                edge_id=e.id, direction_label=e.direction_label, compass_direction=e.compass_direction,
                distance_meters=e.distance_meters, speed_modifier=e.speed_modifier,
                travel_mode=e.travel_mode, obstacles=list(e.obstacles),
                is_blocked=e.is_blocked, is_secret=e.is_secret, destination=locs_by_id[e.to_location_id],
            )
        )
    return out


class TestDirectionAThresholdApproaches:
    """Direction A: NPC -> locked player room staging, persistence, patience, /wait clamp & admission."""

    def test_approach_to_threshold_across_routes_appointments_and_routines(
        self, empty_repo: CantinaRepository
    ) -> None:
        user, world, locs = _build_threshold_world(empty_repo)
        hall, quarters, lobby = locs["Corridor 2B"], locs["Player Quarters"], locs["Dock Lobby"]
        anchor_char = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Primary Anchor")

        route_plan = build_movement_plan(
            current_location_id=lobby.id,
            target_location_ids=[quarters.id],
            route_stops=[RouteStop(location_id=quarters.id, linger_minutes=15)],
            edges=world.edges,
        )
        routine_plan = MovementPlan(
            mode="routine",
            routine_entries=[RoutineEntry(target_time="10:05", location_id=quarters.id, label="Check quarters")],
        )
        appt_plan = MovementPlan(
            mode="routine",
            appointments=[
                AppointmentEntry(
                    id="appt_1",
                    scheduled_arrival_at="2094-11-14 10:15",
                    location_id=quarters.id,
                    label="Contract handoff",
                    linger_minutes=45,
                    grace_minutes=15,
                    meeting_with=[AppointmentAttendee(kind="player", id="user")],
                )
            ],
        )

        states = {
            "char_route": _snapshot("char_route", lobby.id, route_plan),
            "char_routine": _snapshot("char_routine", lobby.id, routine_plan),
            "char_appt": _snapshot("char_appt", lobby.id, appt_plan),
        }
        names = {"char_route": "Jax", "char_routine": "Mina", "char_appt": "Elena"}

        res = advance_all_offscreen_movements_with_appointments(
            parties=[],
            character_states=states,
            character_names=names,
            edges=world.edges,
            locations=world.locations,
            start_player_location_id=quarters.id,
            new_player_location_id=quarters.id,
            elapsed_minutes=20.0,
            prev_world_timestamp="2094-11-14 10:00",
            new_world_timestamp="2094-11-14 10:20",
        )
        updated_states = _apply_offscreen_result(states, res)
        for cid in ("char_route", "char_routine", "char_appt"):
            st = updated_states[cid]
            assert st.current_location_id == hall.id
            assert st.movement_plan is not None
            assert st.movement_plan.status == "waiting_at_threshold"
            assert st.movement_plan.blocked_target_location_id == quarters.id

        knock_events = [e for e in res.events if e.kind == "knocked_at_threshold"]
        assert {e.unit_id for e in knock_events} == {"char_route", "char_routine", "char_appt"}

        cue = format_threshold_visitors_cue(
            world=world, active_location=quarters, neighbors=[], parties=[],
            character_states=updated_states, character_name_map=names,
        )
        assert "<threshold_visitors>" in cue
        assert "Elena" in cue and "Jax" in cue and "Mina" in cue

        loc_block = build_zone4_threshold_block(
            world=world, active_location=quarters, neighbors=[],
            world_snapshot=WorldStateSnapshot(turn_id="t1", world_timestamp="2094-11-14 10:25", active_location_id=quarters.id),
            all_character_states=updated_states, character_name_map=names, active_parties=[],
            persona_snapshot=None, pre_turn=PreTurnAnalysis(), established_cognitions={}, threshold_characters=[],
        )
        assert "<threshold_visitors>" in loc_block
        leaf_stub = TurnNodeRecord(
            id="t_leaf", campaign_id="camp_1", depth_index=0, actor_id="__solo__",
            user_message="", raw_prose="", cognition=CognitionBlock(skipped=True),
            pre_turn=PreTurnAnalysis(),
            world_snapshot=WorldStateSnapshot(
                turn_id="t_leaf", world_timestamp="2094-11-14 10:25", active_location_id=quarters.id
            ),
            created_at="2094-11-14T10:25:00Z",
        )
        msgs = assemble_four_zone_messages(
            world=world, character=anchor_char, present_characters=[],
            active_location=quarters, neighbors=[], branch_turns=[leaf_stub],
            episodic_chunks=[], recalled_items=[], pre_turn=PreTurnAnalysis(),
            user_message="Looks at the door quietly", is_solo=True, threshold_visitors_cue=cue,
        )
        assert "<threshold_visitors>" in "\n".join(m["content"] for m in msgs)

    def test_appointment_holds_through_linger_and_resolves_missed_locked_out(
        self, empty_repo: CantinaRepository
    ) -> None:
        user, world, locs = _build_threshold_world(empty_repo)
        hall, quarters = locs["Corridor 2B"], locs["Player Quarters"]
        npc = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Elena Rostova")
        waiting_appt = AppointmentEntry(
            id="appt_locked",
            scheduled_arrival_at="2094-11-14 10:00",
            location_id=quarters.id,
            label="Briefing",
            linger_minutes=45,
            grace_minutes=15,
            meeting_with=[AppointmentAttendee(kind="player", id="user")],
        )
        plan = MovementPlan(
            mode="routine", status="waiting_at_threshold",
            blocked_target_location_id=quarters.id, appointments=[waiting_appt],
        )
        states = {npc.id: _snapshot(npc.id, hall.id, plan)}

        # Past grace_minutes (10:25) but within linger_minutes (10:45): MUST hold!
        res_mid = advance_all_offscreen_movements_with_appointments(
            parties=[], character_states=states, character_names={npc.id: npc.name},
            edges=world.edges, locations=world.locations,
            start_player_location_id=quarters.id, new_player_location_id=quarters.id,
            elapsed_minutes=25.0, prev_world_timestamp="2094-11-14 10:00", new_world_timestamp="2094-11-14 10:25",
        )
        assert not res_mid.appointment_outcomes
        mid_states = _apply_offscreen_result(states, res_mid)
        mid_plan = mid_states[npc.id].movement_plan
        assert mid_plan is not None and mid_plan.status == "waiting_at_threshold"

        # Past end_dt (10:50 > 10:45): resolves missed_locked_out with memory + CARE impact
        res_end = advance_all_offscreen_movements_with_appointments(
            parties=[], character_states=mid_states, character_names={npc.id: npc.name},
            edges=world.edges, locations=world.locations,
            start_player_location_id=quarters.id, new_player_location_id=quarters.id,
            elapsed_minutes=25.0, prev_world_timestamp="2094-11-14 10:25", new_world_timestamp="2094-11-14 10:50",
        )
        assert len(res_end.appointment_outcomes) == 1
        outcome = res_end.appointment_outcomes[0]
        assert outcome.outcome == "missed"
        assert outcome.subtype == "missed_locked_out"

        end_states = _apply_offscreen_result(mid_states, res_end)
        effects = compute_appointment_outcome_effects(
            outcomes=res_end.appointment_outcomes,
            turn_id="t_end",
            turn_depth_index=2,
            prior_elapsed=25,
            new_campaign_elapsed=50,
            parties_by_id={},
            chars_by_id={npc.id: npc},
            char_name_map={npc.id: npc.name},
            loc_name_map={loc.id: loc.name for loc in world.locations},
            non_secret_reachable_ids={loc.id for loc in world.locations},
            gm_unlocked_spatial=True,
            player_label="Alex",
            base_states_by_char=end_states,
        )
        assert npc.id in effects.raw_shards_by_char
        assert "locked" in effects.raw_shards_by_char[npc.id][0].content.lower()
        assert effects.updated_states_by_char[npc.id].care_state is not None

    def test_wait_binary_search_clamp_30d_preexisting_t0_guard_and_admission_vs_unlock(
        self, empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        user, world, locs = _build_threshold_world(empty_repo)
        lobby, hall, quarters = locs["Dock Lobby"], locs["Corridor 2B"], locs["Player Quarters"]
        npc = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Kaelen Vance")
        route_plan = build_movement_plan(
            current_location_id=lobby.id,
            target_location_ids=[quarters.id],
            route_stops=[RouteStop(location_id=quarters.id, linger_minutes=20)],
            edges=world.edges,
        )
        st = _snapshot(npc.id, lobby.id, route_plan)

        import app.engine.movement.orchestration as orch_mod

        call_count = 0
        orig_adv = orch_mod.advance_all_offscreen_movements_with_appointments

        def _counting_adv(*args: Any, **kwargs: Any) -> Any:
            nonlocal call_count
            call_count += 1
            return orig_adv(*args, **kwargs)

        monkeypatch.setattr(orch_mod, "advance_all_offscreen_movements_with_appointments", _counting_adv)
        preview = preview_wait_interruption(
            parties=[], character_states={npc.id: st}, character_names={npc.id: npc.name},
            edges=world.edges, locations=world.locations, active_location_id=quarters.id,
            prev_world_timestamp="2094-11-14 10:00", locked_wait_minutes=43200,
        )
        assert preview is not None
        assert preview.clamped_minutes == 15
        assert "knocked_at_threshold" in preview.event_kinds
        assert call_count <= 20

        already_waiting = MovementPlan(
            mode="manual", status="waiting_at_threshold", blocked_target_location_id=quarters.id,
            target_location_ids=[quarters.id], route_stops=[RouteStop(location_id=quarters.id, linger_minutes=20)],
        )
        st_waiting = _snapshot(npc.id, hall.id, already_waiting)
        assert (
            preview_wait_interruption(
                parties=[], character_states={npc.id: st_waiting}, character_names={npc.id: npc.name},
                edges=world.edges, locations=world.locations, active_location_id=quarters.id,
                prev_world_timestamp="2094-11-14 10:15", locked_wait_minutes=120,
            )
            is None
        )

        # Hook B admit_waiting_character_ids moves visitor inside while keeping door locked
        ws = WorldStateSnapshot(
            turn_id="t1", world_timestamp="2094-11-14 10:16",
            active_location_id=quarters.id, edge_block_overrides={},
        )
        turn = TurnNodeRecord(
            id="t1", campaign_id="camp_1", parent_turn_id="t0", depth_index=1,
            actor_id="__solo__", user_message="Let Kaelen in.",
            raw_prose="You open the latch for Kaelen and shut it behind him.",
            cognition=CognitionBlock(skipped=True), pre_turn=PreTurnAnalysis(),
            world_snapshot=ws, character_states={npc.id: st_waiting}, created_at="2094-11-14T10:16:00Z",
        )
        ctx = ClerkTurnContext(
            repo=empty_repo, campaign_id="camp_1", world_id=world.id, completed_turn=turn,
            active_location=quarters,
            neighbors=_neighbors_from_world(world, quarters.id, {loc.id: loc for loc in world.locations}),
            character=None, persona_snapshot=_persona(user.id), branch_turns=[turn],
            world_rec=world, world_for_secrets=world, prev_states_by_char={npc.id: st_waiting},
            world_delta=WorldPostTurnDelta(elapsed_minutes=1, admit_waiting_character_ids=[npc.id]),
            updated_world_snapshot=ws.model_copy(deep=True),
            updated_states_by_char={npc.id: st_waiting.model_copy(deep=True)},
            all_participants=[npc],
        )
        reconcile_threshold_post_turn(ctx)
        admitted_st = ctx.updated_states_by_char[npc.id]
        assert admitted_st.current_location_id == quarters.id
        assert admitted_st.movement_plan is not None
        assert admitted_st.movement_plan.status != "waiting_at_threshold"
        assert npc.id in ctx.threshold_skip_char_ids
        assert (ctx.updated_world_snapshot.edge_block_overrides or {}) == {}

        # World unblocked path lets waiting visitor enter on next movement step
        _, updated_plans, moved_locs, _ = advance_all_offscreen_movements(
            parties=[], character_states={npc.id: st_waiting.model_copy(deep=True)},
            character_names={npc.id: npc.name}, edges=world.edges, locations=world.locations,
            start_player_location_id=quarters.id, new_player_location_id=quarters.id,
            elapsed_minutes=5.0, edge_block_overrides={f"{hall.id}->{quarters.id}": False},
        )
        assert moved_locs.get(npc.id) == quarters.id
        upd_plan = updated_plans[npc.id]
        assert upd_plan is not None and upd_plan.status != "waiting_at_threshold"


class TestDirectionBThresholdInteractions:
    """Direction B: Player -> locked NPC room triggers, 5-way <door_decision>, clamping & witnessing."""

    def test_three_triggers_and_empty_room_and_spoiler_safety(
        self, empty_repo: CantinaRepository
    ) -> None:
        user, world, locs = _build_threshold_world(empty_repo)
        hall, office, quarters, secret = (
            locs["Corridor 2B"], locs["Captain Office"], locs["Player Quarters"], locs["Secret Alcove"]
        )
        elena = seed_character(
            empty_repo, owner_id=user.id, world_id=world.id, name="Elena Rostova",
        ).model_copy(update={"character_scope": "world_bundled"})
        secret_npc = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Shadow")
        visitor = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Kaelen Vance")
        locs_by_id = {loc.id: loc for loc in world.locations}
        visible_nbs = _neighbors_from_world(world, hall.id, locs_by_id, include_secret=False)
        blocked_nbs = get_blocked_visible_neighbors(visible_nbs, active_location_id=hall.id)
        assert {nb.destination.id for nb in blocked_nbs} == {office.id, quarters.id}

        lobby = locs["Dock Lobby"]
        char_states = {
            elena.id: _snapshot(elena.id, office.id),
            secret_npc.id: _snapshot(secret_npc.id, secret.id),
            visitor.id: _snapshot(
                visitor.id, lobby.id,
                MovementPlan(
                    mode="manual", status="waiting_at_threshold",
                    blocked_target_location_id=hall.id, target_location_ids=[hall.id],
                ),
            ),
        }

        assert detect_threshold_target_heuristic("I knock sharply on the Captain Office door.", blocked_nbs) == office.id

        raw_mention = '@Elena Rostova: "Open the office latch."'
        adj_ids = collect_adjacent_threshold_character_ids(
            participants=[elena, visitor, secret_npc],
            present_character_ids=set(),
            blocked_neighbors=blocked_nbs,
            character_states=char_states,
            parties=[],
            active_location_id=hall.id,
            all_visible_neighbors=visible_nbs,
        )
        assert elena.id in adj_ids and visitor.id in adj_ids and secret_npc.id not in adj_ids

        decomp = decompose_user_message(raw_mention, [elena, visitor, secret_npc], present_character_ids=set())
        res_m = resolve_phase1_threshold_targets(
            explicit_target_location_id=None, phase1_target_location_id=None,
            blocked_neighbors=blocked_nbs, participants=[elena, visitor, secret_npc],
            present_character_ids=set(), character_states=char_states, parties=[],
            decomposed_message=decomp, world_edges=world.edges,
            user_message=raw_mention, active_location_id=hall.id,
        )
        assert res_m.contact_mode == "mention"
        assert res_m.target_location_id == office.id
        assert [c.id for c in (res_m.threshold_characters or [])] == [elena.id]

        # bundled_activation keeps Elena eligible even when remote_comms=False and unlock_lore=False
        eligible = filter_eligible_mention_characters(
            [elena], present_character_ids=set(), met_character_ids=set(),
            parties=[], character_states=char_states, unlock_lore=False,
            always_allow_character_ids={elena.id},
        )
        assert [c.id for c in eligible] == [elena.id]

        # /knock + explicit TurnSubmitRequest.threshold_target_location_id
        req = TurnSubmitRequest(user_message="/knock", threshold_target_location_id=office.id)
        is_k, k_dest, _, err = parse_knock_slash_command(
            req.user_message, blocked_nbs, explicit_target_location_id=req.threshold_target_location_id,
        )
        assert is_k and err is None and k_dest == office.id
        is_k2, k_dest2, msg2, err2 = parse_knock_slash_command("/knock Captain Office Hey open up!", blocked_nbs)
        assert is_k2 and err2 is None and k_dest2 == office.id and msg2 == "Hey open up!"
        is_k_bad, _, _, err_bad = parse_knock_slash_command("/knock", blocked_nbs, explicit_target_location_id=secret.id)
        assert is_k_bad and err_bad is not None

        # Empty locked room -> zero cognition + silence narration
        res_empty = resolve_phase1_threshold_targets(
            explicit_target_location_id=quarters.id, phase1_target_location_id=quarters.id,
            blocked_neighbors=blocked_nbs, participants=[elena], present_character_ids=set(),
            character_states=char_states, parties=[], decomposed_message=None,
            world_edges=world.edges, user_message="/knock Player Quarters", active_location_id=hall.id,
        )
        assert res_empty.empty_room is True and res_empty.threshold_characters == []
        empty_prose = build_offline_simulated_prose(
            user_message="/knock", character=None, previous_state=None, active_location=hall,
            neighbors=visible_nbs, recalled_items=[],
            pre_turn=PreTurnAnalysis(
                threshold_target_location_id=quarters.id,
                threshold_contact_mode="knock",
                threshold_target_character_ids=[],
            ),
            is_solo=True,
        )
        assert "empty room" in empty_prose.lower() or "hollow stillness" in empty_prose.lower()

    def test_reverse_lock_clamping_multi_occupant_xml_and_empty_hallway_solo_cognition(
        self, empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        user, world, locs = _build_threshold_world(empty_repo)
        hall, office = locs["Corridor 2B"], locs["Captain Office"]
        elena = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Elena Rostova")
        marcus = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Marcus Hale")

        keycard = ItemInstance(
            id="k_office", name="Captain Keycard", note="Opens Office",
            unlocks_links=[MovementLinkOverride(from_location_id=hall.id, to_location_id=office.id, bidirectional=True)],
        )
        st_no_key = _snapshot(elena.id, office.id)
        st_with_key = _snapshot(elena.id, office.id, equipped=[keycard])
        assert can_npc_open_threshold_edge(npc_location_id=office.id, player_location_id=hall.id, npc_state=st_no_key, edges=world.edges, edge_block_overrides={}) is False
        assert can_npc_open_threshold_edge(npc_location_id=office.id, player_location_id=hall.id, npc_state=st_with_key, edges=world.edges, edge_block_overrides={}) is True

        locked_schema = build_threshold_cognition_schema(can_open=False)
        assert set(locked_schema["properties"]["door_decision"]["enum"]) == {"talk_through_door", "ignore_silent"}
        assert clamp_door_decision_for_capability("admit_once", False) == "talk_through_door"
        assert clamp_door_decision_for_capability("unlock_door", False) == "talk_through_door"
        assert clamp_door_decision_for_capability("step_out", False) == "talk_through_door"

        parsed_block = parse_cognition_xml(
            "<cognition><recall>- Knock.</recall><feeling>Wary</feeling>"
            "<want>Open door</want><door_decision>unlock_door</door_decision><plan>- Unlock.</plan></cognition>",
            fallback_state=st_no_key,
        )
        assert parsed_block.door_decision == "unlock_door"

        outcome = resolve_multi_occupant_door_outcome(
            {elena.id: CognitionBlock(door_decision="admit_once", want="Let in"), marcus.id: CognitionBlock(door_decision="unlock_door", want="Unlock")},
            {elena.id: True, marcus.id: True}, participant_order=[elena.id, marcus.id],
        )
        assert outcome.winning_open_mode == "unlock_door"

        outcome_step = resolve_multi_occupant_door_outcome(
            {elena.id: CognitionBlock(door_decision="ignore_silent", want="Hide"), marcus.id: CognitionBlock(door_decision="step_out", want="Step out")},
            {elena.id: True, marcus.id: True}, participant_order=[elena.id, marcus.id],
        )
        assert outcome_step.winning_open_mode is None and outcome_step.step_out_character_ids == [marcus.id]

        monkeypatch.setattr(settings, "allow_offline_fallback", True)
        turn_ctx = SimpleNamespace(
            world=world, active_location=hall,
            leaf_turn=TurnNodeRecord(
                id="t0", campaign_id="camp_1", depth_index=0, actor_id="__solo__", user_message="", raw_prose="",
                cognition=CognitionBlock(skipped=True), pre_turn=PreTurnAnalysis(),
                world_snapshot=WorldStateSnapshot(turn_id="t0", world_timestamp="2094-11-14 10:00", active_location_id=hall.id),
                created_at="2094-11-14T10:00:00Z",
            ),
            present_characters=[], remote_comms_characters=[], threshold_characters=[elena],
            character_name_map={elena.id: elena.name},
            all_character_states={elena.id: st_with_key}, branch_turns=[],
            per_character_recalled_items={}, per_character_known_personas={},
            pre_turn=PreTurnAnalysis(threshold_target_location_id=office.id, threshold_contact_mode="knock", threshold_target_character_ids=[elena.id]),
            decomposed_message=None, user_message="/knock Captain Office",
            recall_budget_cognition_tokens=512, active_parties=[], episodic_chunks=[], world_timestamp="2094-11-14 10:00",
            phase3_roster=[Phase3RosterEntry(character_id=elena.id, character_name=elena.name, role="threshold")],
            is_narrator=False,
        )
        emitted: list[Phase3ProgressEvent] = []

        async def _collect_prog(ev: Phase3ProgressEvent) -> None:
            emitted.append(ev)

        cogs = asyncio.run(run_phase3_multi_cognition(context=turn_ctx, on_progress=_collect_prog))  # type: ignore[arg-type]
        assert elena.id in cogs and not cogs[elena.id].skipped and any(ev.role == "threshold" for ev in emitted)

        silent_cog = CognitionBlock(want="SECRETLY HIDE THE STOLEN DRIVE", plan="- Conceal.", door_decision="ignore_silent")
        silent_prose = build_offline_simulated_prose(
            user_message="/knock", character=None, previous_state=None, active_location=hall,
            neighbors=[], recalled_items=[],
            pre_turn=PreTurnAnalysis(threshold_target_location_id=office.id, threshold_target_character_ids=[elena.id]),
            is_solo=True, threshold_characters=[elena], established_cognitions={elena.id: silent_cog},
        )
        assert "STOLEN DRIVE" not in silent_prose
        assert "no sound or answer" in silent_prose.lower() or "silence" in silent_prose.lower()

        _, single_block = asyncio.run(
            execute_threshold_cognition_entry(
                context=turn_ctx, entry=turn_ctx.phase3_roster[0], character=elena, decomp=None, profile=None,  # type: ignore[arg-type]
                cognition_system_template=None, dispatch_mode="sequential", on_progress=None, emit_start=False,
            )
        )
        assert single_block.door_decision is not None

    def test_phase5_five_way_hooks_threshold_agent_and_lore_scope_witnessing(
        self, empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        user, world, locs = _build_threshold_world(empty_repo)
        hall, office = locs["Corridor 2B"], locs["Captain Office"]
        keycard = ItemInstance(
            id="k_office", name="Captain Keycard", note="Opens Office",
            unlocks_links=[MovementLinkOverride(from_location_id=hall.id, to_location_id=office.id, bidirectional=True)],
        )
        elena = seed_character(
            empty_repo, owner_id=user.id, world_id=world.id, name="Elena Rostova",
            equipped=[keycard],
        )
        camp = empty_repo.create_campaign(
            name="Door Outcomes", world_id=world.id, character_id=elena.id,
            character_ids=[elena.id], character_locations={elena.id: office.id},
            start_focus="world",
        )
        st_elena = _snapshot(elena.id, office.id, equipped=[keycard])
        locs_by_id = {loc.id: loc for loc in world.locations}
        hall_nbs = _neighbors_from_world(world, hall.id, locs_by_id)

        monkeypatch.setattr(settings, "allow_offline_fallback", True)
        turn_admit = TurnNodeRecord(
            id="turn_admit", campaign_id=camp.id, parent_turn_id=camp.active_leaf_turn_id, depth_index=1,
            actor_id="__solo__", user_message="/knock Captain Office Open up!",
            raw_prose="Elena cracks the heavy hatch and lets you slip inside before clicking it shut.",
            cognition=CognitionBlock(skipped=True),
            cognitions={elena.id: CognitionBlock(want="Let in briefly", plan="Open once.", door_decision="admit_once")},
            cognition_character_names={elena.id: elena.name},
            pre_turn=PreTurnAnalysis(
                spatial_intent="stay", threshold_target_location_id=office.id,
                threshold_contact_mode="knock", threshold_target_character_ids=[elena.id],
            ),
            world_snapshot=WorldStateSnapshot(
                turn_id="turn_admit", world_timestamp="2094-11-14 10:02",
                active_location_id=hall.id, edge_block_overrides={},
            ),
            character_state=st_elena, character_states={elena.id: st_elena}, created_at="2094-11-14T10:02:00Z",
        )
        empty_repo.save_turn_node(
            turn_id=turn_admit.id,
            campaign_id=turn_admit.campaign_id,
            parent_turn_id=turn_admit.parent_turn_id,
            depth_index=turn_admit.depth_index,
            user_message=turn_admit.user_message,
            actor_id=turn_admit.actor_id,
            raw_prose=turn_admit.raw_prose,
            cognition=turn_admit.cognition,
            cognitions=turn_admit.cognitions,
            cognition_character_names=turn_admit.cognition_character_names,
            pre_turn=turn_admit.pre_turn,
            world_snapshot=turn_admit.world_snapshot,
            character_state=turn_admit.character_state,
            recalled_items=[],
            extra_character_states=[st_elena],
        )

        ctx_a = ClerkTurnContext(
            repo=empty_repo, campaign_id=camp.id, world_id=world.id, completed_turn=turn_admit,
            active_location=hall, neighbors=hall_nbs, character=elena, persona_snapshot=_persona(user.id),
            branch_turns=[turn_admit], world_rec=world, world_for_secrets=world,
            prev_states_by_char={elena.id: st_elena}, all_participants=[elena], threshold_characters=[elena],
            world_delta=WorldPostTurnDelta(elapsed_minutes=1, transition_type="stay"),
        )
        apply_threshold_spatial_override_before_stage1(ctx_a)
        assert ctx_a.world_delta.transition_type == "move_existing" and ctx_a.world_delta.target_location_id == office.id

        saved_turn, _ = asyncio.run(
            run_phase5_post_turn_clerk(
                repo=empty_repo, campaign_id=camp.id, world_id=world.id, character=None,
                completed_turn=turn_admit, active_location=hall, neighbors=hall_nbs,
                present_characters=[], all_participants=[elena], dispatch_mode="sequential",
            )
        )
        assert saved_turn.world_snapshot.active_location_id == office.id
        assert (saved_turn.world_snapshot.edge_block_overrides or {}) == {}

        ws_b = WorldStateSnapshot(turn_id="turn_u", world_timestamp="2094-11-14 10:05", active_location_id=hall.id)
        for dec in ("unlock_door", "step_out", "talk_through_door"):
            t_b = turn_admit.model_copy(
                update={
                    "id": f"turn_{dec}",
                    "cognitions": {elena.id: CognitionBlock(want="Respond", plan="Act.", door_decision=dec)},  # type: ignore[arg-type]
                    "world_snapshot": ws_b.model_copy(deep=True),
                }
            )
            ctx_b = ClerkTurnContext(
                repo=empty_repo, campaign_id=camp.id, world_id=world.id, completed_turn=t_b,
                active_location=hall, neighbors=hall_nbs, character=elena, persona_snapshot=_persona(user.id),
                branch_turns=[t_b], world_rec=world, world_for_secrets=world,
                prev_states_by_char={elena.id: st_elena}, all_participants=[elena], threshold_characters=[elena],
                world_delta=WorldPostTurnDelta(elapsed_minutes=1),
                updated_world_snapshot=ws_b.model_copy(deep=True),
                updated_states_by_char={elena.id: st_elena.model_copy(deep=True)},
                char_deltas={elena.id: CharacterAgentDelta(location_transition="move_to_neighbor")},
            )
            reconcile_threshold_post_turn(ctx_b)
            if dec == "unlock_door":
                assert (ctx_b.updated_world_snapshot.edge_block_overrides or {})[f"{hall.id}->{office.id}"] is False
            elif dec == "step_out":
                assert ctx_b.updated_states_by_char[elena.id].current_location_id == hall.id
                assert elena.id in ctx_b.threshold_skip_char_ids
            else:
                assert (ctx_b.updated_world_snapshot.edge_block_overrides or {}) == {}
                assert ctx_b.updated_states_by_char[elena.id].current_location_id == office.id

        t_closed = turn_admit.model_copy(
            update={
                "world_snapshot": WorldStateSnapshot(turn_id="t_c", world_timestamp="2094-11-14 10:06", active_location_id=hall.id),
                "character_states": {elena.id: st_elena},
            }
        )
        assert did_character_witness_turn(t_closed, elena.id) is True
        assert did_character_witness_turn_physically(t_closed, elena.id) is False


class TestSpoilerSafetyAndPlanCleanup:
    """Spoiler exclusions (secret edges) and MovementPlan waiting_at_threshold cleanup."""

    def test_secret_edge_masking_and_plan_normalization(self, empty_repo: CantinaRepository) -> None:
        _, world, locs = _build_threshold_world(empty_repo)
        lobby, hall, secret, quarters = (
            locs["Dock Lobby"], locs["Corridor 2B"], locs["Secret Alcove"], locs["Player Quarters"]
        )
        assert find_threshold_approach_path(lobby.id, secret.id, world.edges, known_secret_links=()) is None

        wait_secret = MovementPlan(
            mode="manual", status="waiting_at_threshold",
            blocked_target_location_id=secret.id, target_location_ids=[secret.id],
            status_reason="Waiting outside Secret Alcove (door locked).",
        )
        masked_plan = mask_movement_plan_for_player(
            wait_secret, edges=world.edges, revealed_edge_ids=(), non_secret_reachable_ids={lobby.id, hall.id, quarters.id},
        )
        assert masked_plan is not None
        assert masked_plan.blocked_target_location_id is None
        assert "Secret Alcove" not in (masked_plan.status_reason or "")

        masked_ev = mask_movement_events_for_player(
            [
                MovementEvent(
                    unit_kind="solo", unit_id="c1", unit_name="Spy", kind="knocked_at_threshold",
                    from_location_id=hall.id, to_location_id=secret.id,
                    note="Spy knocked outside Secret Alcove.",
                )
            ],
            edges=world.edges, revealed_edge_ids=(), non_secret_reachable_ids={lobby.id, hall.id},
        )
        assert len(masked_ev) == 1 and "Secret Alcove" not in masked_ev[0].note

        auto_cleared = MovementPlan(
            mode="manual", status="moving", blocked_target_location_id=quarters.id, target_location_ids=[quarters.id],
        )
        assert auto_cleared.blocked_target_location_id is None

        waiting = MovementPlan(
            mode="routine", status="waiting_at_threshold",
            blocked_target_location_id=quarters.id,
            routine_entries=[RoutineEntry(target_time="10:00", location_id=quarters.id, label="Check")],
        )
        paused = pause_plan_in_party(waiting, party_status="paused_in_player_party")
        assert paused is not None and paused.status == "paused_in_player_party" and paused.blocked_target_location_id is None

        archived = normalize_plan_after_archive(waiting, set())
        assert archived is not None and archived.status == "dwelling" and archived.blocked_target_location_id is None


def test_phase4_stream_signature_guard_with_legacy_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify phase4_stream inspect.signature guard strips threshold kwargs for legacy monkeypatch stubs."""
    import app.routers.campaign_routes.turn_exec.phase4_stream as p4s
    from app.routers.campaign_routes.turn_exec.phase4_stream import _assemble_p4_messages

    seen: dict[str, Any] = {}

    def _legacy_assemble_stub(
        *,
        world: Any,
        character: Any,
        branch_turns: Any,
        episodic_chunks: Any,
        active_location: Any,
        neighbors: Any,
        origin_location_id: Any,
        recalled_items: Any,
        pre_turn: Any,
        user_message: str,
        present_characters: Any = None,
        character_name_map: Any = None,
        working_memory_turns: Any = None,
        actor_system_prompt_template: Any = None,
        is_narrator: bool = False,
        is_solo: bool = False,
        narrative_mode: Any = None,
        narrator_directive: Any = None,
        established_cognitions: Any = None,
        persona_snapshot: Any = None,
        current_player_state: Any = None,
        decomposed_message: Any = None,
        max_context_tokens: Any = None,
        reserved_output_tokens: int = 0,
        min_working_memory_turns: Any = None,
        lod_summary_chunks: Any = None,
        lod_importance_bonus: Any = None,
        zone2_budget_share_pct: Any = None,
        recall_budget_prose_tokens: Any = None,
        active_parties: Any = None,
        newly_discovered_edge_ids: Any = None,
        visible_location_props: Any = None,
        newly_revealed_prop_ids: Any = None,
        newly_spawned_prop_ids: Any = None,
        narrative_voice: Any = None,
        pov_character: Any = None,
        routing_prompt_addendum: str = "",
        recent_arrivals_cue: Any = None,
        non_secret_reachable_location_ids: Any = None,
        prose_guidance: Any = None,
    ) -> list[dict[str, str]]:
        seen["strict_called"] = user_message
        return [{"role": "user", "content": user_message}]

    monkeypatch.setattr(p4s, "resolve_turn_attr", lambda name, default: _legacy_assemble_stub if name == "assemble_four_zone_messages" else default)

    fake_ctx = SimpleNamespace(
        world=None, character=None, branch_turns=[], episodic_chunks=[], active_location=None,
        neighbors=[], origin_location_id=None, recalled_items=[], pre_turn=PreTurnAnalysis(),
        effective_user_message="/knock",
        awake_present_characters=[], participants=[], eff_wm_turns=4,
        effective_zone1_template=None, established_cognitions={},
        campaign=SimpleNamespace(
            world_settings=WorldGlobalRules(
                genre="Sci-Fi", tone="Tense", setting_overview="Station", tech_or_magic_rules=""
            )
        ),
        is_narrator=False, is_solo=True, req=SimpleNamespace(narrative_mode=None),
        effective_narrator_directive=None, persona_snapshot=None, current_player_state=None,
        decomposed_msg=None,
        eff_models=SimpleNamespace(
            min_working_memory_turns=4, lod_summary_chunks=1, lod_importance_bonus=1, zone2_budget_share_pct=20,
        ),
        eff_recall_prose_budget=500, active_parties=[], newly_discovered_edge_ids=[],
        visible_location_props=[], newly_revealed_prop_ids=[], newly_spawned_prop_ids=[],
        effective_narrative_voice="second_person", primary_character=None, primary_is_present=False,
        context_bundle=SimpleNamespace(recent_arrivals_cue="", threshold_visitors_cue="<threshold_visitors>"),
        reachable_loc_ids=None, effective_prose_guidance=None, remote_comms_characters=[],
        dormant_bundled_characters=[], threshold_characters=[], threshold_target_location_id="loc_office",
        threshold_empty_room=True, wait_interruption_notes=[],
    )
    msgs = _assemble_p4_messages(fake_ctx, None, 200, "")  # type: ignore[arg-type]
    assert msgs == [{"role": "user", "content": "/knock"}]
    assert seen["strict_called"] == "/knock"


class TestAdversarialAuditRegressions:
    """Targeted regression tests verifying fixes from the 3-phase adversarial audit."""

    def test_wait_clamp_context_setup_and_final_minute_boundary(self, empty_repo: CantinaRepository) -> None:
        user, world, locs = _build_threshold_world(empty_repo)
        lobby, quarters = locs["Dock Lobby"], locs["Player Quarters"]
        npc = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Kaelen Vance")
        st_15 = _snapshot(
            npc.id,
            lobby.id,
            build_movement_plan(
                current_location_id=lobby.id,
                target_location_ids=[quarters.id],
                route_stops=[RouteStop(location_id=quarters.id, linger_minutes=15)],
                edges=world.edges,
            ),
        )
        # Exact final-minute boundary (15m wait & 1m final-hop wait) still returns interruption notes
        exact_15 = preview_wait_interruption(
            parties=[], character_states={npc.id: st_15}, character_names={npc.id: npc.name},
            edges=world.edges, locations=world.locations, active_location_id=quarters.id,
            prev_world_timestamp="2094-11-14 10:00", locked_wait_minutes=15,
        )
        assert exact_15 is not None and exact_15.clamped_minutes == 15 and exact_15.notes

        min1_res = preview_wait_interruption(
            parties=[],
            character_states={
                npc.id: _snapshot(
                    npc.id, lobby.id,
                    st_15.movement_plan.model_copy(update={"leg_elapsed_minutes": 14.0}) if st_15.movement_plan else None,
                )
            },
            character_names={npc.id: npc.name}, edges=world.edges, locations=world.locations,
            active_location_id=quarters.id, prev_world_timestamp="2094-11-14 10:14", locked_wait_minutes=1,
        )
        assert min1_res is not None and min1_res.clamped_minutes == 1

        # Integration check: _resolve_deterministic_wait writes clamp_preview.notes without AttributeError
        ctx = SimpleNamespace(
            parent_turn=TurnNodeRecord(
                id="t0", campaign_id="camp_1", depth_index=0, actor_id="__solo__", user_message="", raw_prose="",
                cognition=CognitionBlock(skipped=True), pre_turn=PreTurnAnalysis(),
                world_snapshot=WorldStateSnapshot(
                    turn_id="t0", world_timestamp="2094-11-14 10:00", active_location_id=quarters.id, parties=[],
                ),
                character_states={npc.id: st_15}, created_at="2094-11-14T10:00:00Z",
            ),
            req=TurnSubmitRequest(
                user_message="/wait 60m", narrative_mode="advance", duration_minutes=60,
                narrator_directive="Wait an hour", target_world_timestamp=None,
            ),
            participants=[npc], world=world, active_location=quarters,
            effective_user_message="/wait 60m", locked_wait_minutes=None, locked_wait_target_timestamp=None,
            wait_interruption_notes=[], effective_narrator_directive=None,
        )
        _resolve_deterministic_wait(ctx)  # type: ignore[arg-type]
        assert ctx.locked_wait_minutes == 15
        assert ctx.wait_interruption_notes
        assert "interrupted after" in (ctx.effective_narrator_directive or "").lower()

    def test_appointment_unlock_past_miss_dt_no_repeat_knock_and_multi_appt(
        self, empty_repo: CantinaRepository
    ) -> None:
        user, world, locs = _build_threshold_world(empty_repo)
        hall, quarters, office = locs["Corridor 2B"], locs["Player Quarters"], locs["Captain Office"]
        npc = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Elena Rostova")

        # 1. Pre-appointment waiting at threshold (10:00 for 10:15 appt): no wipe, exact minute 15 knock
        appt_1015 = AppointmentEntry(
            id="appt_1015", scheduled_arrival_at="2094-11-14 10:15", location_id=quarters.id,
            label="Check-in", linger_minutes=45, grace_minutes=15,
            meeting_with=[AppointmentAttendee(kind="player", id="user")],
        )
        plan_pre = MovementPlan(
            mode="routine", status="waiting_at_threshold", blocked_target_location_id=quarters.id,
            status_reason="Waiting outside Player Quarters (door locked).",
            appointments=[appt_1015], routine_entries=[], waypoints=[hall.id],
        )
        res_early = advance_all_offscreen_movements_with_appointments(
            parties=[], character_states={npc.id: _snapshot(npc.id, hall.id, plan_pre)},
            character_names={npc.id: npc.name}, edges=world.edges, locations=world.locations,
            start_player_location_id=quarters.id, new_player_location_id=quarters.id,
            elapsed_minutes=10.0, prev_world_timestamp="2094-11-14 10:00", new_world_timestamp="2094-11-14 10:10",
        )
        early_plan = res_early.char_plans.get(npc.id, plan_pre)
        assert early_plan is not None and early_plan.status == "waiting_at_threshold"
        assert not any(e.kind == "knocked_at_threshold" for e in res_early.events)

        clamp_exact = preview_wait_interruption(
            parties=[], character_states={npc.id: _snapshot(npc.id, hall.id, plan_pre)},
            character_names={npc.id: npc.name}, edges=world.edges, locations=world.locations,
            active_location_id=quarters.id, prev_world_timestamp="2094-11-14 10:00", locked_wait_minutes=60,
        )
        assert clamp_exact is not None and clamp_exact.clamped_minutes == 15

        # 2. Routine + 2 appointments held past miss_dt (10:30) and unlocked between miss_dt and end_dt
        appt_1000 = AppointmentEntry(
            id="appt_1000", scheduled_arrival_at="2094-11-14 10:00", location_id=quarters.id,
            label="Urgent", linger_minutes=45, grace_minutes=15,
            meeting_with=[AppointmentAttendee(kind="player", id="user")],
        )
        appt_later = AppointmentEntry(
            id="appt_1200", scheduled_arrival_at="2094-11-14 12:00", location_id=office.id,
            linger_minutes=30, grace_minutes=15,
        )
        multi_plan = MovementPlan(
            mode="routine", status="waiting_at_threshold", blocked_target_location_id=quarters.id,
            status_reason="Waiting outside Player Quarters (door locked).",
            appointments=[appt_1000, appt_later],
            routine_entries=[RoutineEntry(target_time="18:00", location_id=hall.id, label="Patrol")],
            waypoints=[hall.id],
        )
        res_hold = advance_all_offscreen_movements_with_appointments(
            parties=[], character_states={npc.id: _snapshot(npc.id, hall.id, multi_plan)},
            character_names={npc.id: npc.name}, edges=world.edges, locations=world.locations,
            start_player_location_id=quarters.id, new_player_location_id=quarters.id,
            elapsed_minutes=25.0, prev_world_timestamp="2094-11-14 10:00", new_world_timestamp="2094-11-14 10:25",
        )
        assert not res_hold.appointment_outcomes
        assert not any(e.kind == "knocked_at_threshold" for e in res_hold.events)
        held_states = _apply_offscreen_result({npc.id: _snapshot(npc.id, hall.id, multi_plan)}, res_hold)
        assert held_states[npc.id].movement_plan is not None and held_states[npc.id].movement_plan.status == "waiting_at_threshold"

        # Unlock at 10:25 -> 10:30 (past miss_dt=10:15, before end_dt=10:45): NPC enters and appt starts ongoing!
        res_open = advance_all_offscreen_movements_with_appointments(
            parties=[], character_states=held_states, character_names={npc.id: npc.name},
            edges=world.edges, locations=world.locations,
            start_player_location_id=quarters.id, new_player_location_id=quarters.id,
            elapsed_minutes=5.0, prev_world_timestamp="2094-11-14 10:25", new_world_timestamp="2094-11-14 10:30",
            edge_block_overrides={f"{hall.id}->{quarters.id}": False},
        )
        assert res_open.moved_char_locations.get(npc.id) == quarters.id
        opened_plan = res_open.char_plans[npc.id]
        assert opened_plan is not None and any(a.id == "appt_1000" and a.status == "ongoing" for a in opened_plan.appointments)

        # normalize_plan_after_archive clears waiting_at_threshold when archived appt archived while 2nd appt stays
        cleaned = normalize_plan_after_archive(
            multi_plan.model_copy(update={"appointments": [appt_later], "active_appointment_id": "appt_1000"}),
            {"appt_1000"},
        )
        assert cleaned is not None and cleaned.status == "dwelling" and cleaned.blocked_target_location_id is None

    def test_manual_route_staging_midtransit_unlock_multistop_and_secret_safety(
        self, empty_repo: CantinaRepository
    ) -> None:
        user, world, locs = _build_threshold_world(empty_repo)
        hall, quarters, office, secret = (
            locs["Corridor 2B"], locs["Player Quarters"], locs["Captain Office"], locs["Secret Alcove"]
        )
        npc = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Marcus Hale")
        loc_names = {loc.id: loc.name for loc in world.locations}

        # Built already at staging node with 15m linger: uses human-readable name & honors full 15m dwell
        at_stage_plan = build_movement_plan(
            current_location_id=hall.id, target_location_ids=[quarters.id],
            route_stops=[RouteStop(location_id=quarters.id, linger_minutes=15)],
            edges=world.edges, location_names=loc_names,
        )
        assert at_stage_plan.status == "waiting_at_threshold"
        assert at_stage_plan.dwell_remaining_minutes == 15.0
        assert "Player Quarters" in (at_stage_plan.status_reason or "")
        _, p_after_5, moved_5, _ = advance_all_offscreen_movements(
            parties=[], character_states={npc.id: _snapshot(npc.id, hall.id, at_stage_plan)},
            character_names={npc.id: npc.name}, edges=world.edges, locations=world.locations,
            start_player_location_id=quarters.id, new_player_location_id=quarters.id, elapsed_minutes=5.0,
        )
        assert p_after_5[npc.id] is not None and p_after_5[npc.id].status == "waiting_at_threshold"
        assert p_after_5[npc.id].dwell_remaining_minutes == 10.0

        # Mid-transit unlock with linger_remaining > 0 does NOT drain dwell mid-transit on a multi-stop route
        multi_wait = MovementPlan(
            mode="manual", status="waiting_at_threshold", blocked_target_location_id=quarters.id,
            target_location_ids=[quarters.id, office.id],
            route_stops=[RouteStop(location_id=quarters.id, linger_minutes=10), RouteStop(location_id=office.id, linger_minutes=0)],
            dwell_remaining_minutes=8.0, waypoints=[hall.id],
        )
        _, p_unblock, moved_unblock, _ = advance_all_offscreen_movements(
            parties=[], character_states={npc.id: _snapshot(npc.id, hall.id, multi_wait)},
            character_names={npc.id: npc.name}, edges=world.edges, locations=world.locations,
            start_player_location_id=office.id, new_player_location_id=office.id,
            elapsed_minutes=1.0, edge_block_overrides={f"{hall.id}->{quarters.id}": False},
        )
        assert moved_unblock.get(npc.id) == quarters.id
        assert p_unblock[npc.id] is not None and p_unblock[npc.id].status == "dwelling"

        # Multi-stop route: stop 0 (hall) finishes dwell and steps to threshold of locked stop 1 (office)
        stop0_plan = MovementPlan(
            mode="manual", status="dwelling", target_location_ids=[hall.id, office.id],
            route_stops=[RouteStop(location_id=hall.id, linger_minutes=5), RouteStop(location_id=office.id, linger_minutes=10)],
            dwell_remaining_minutes=5.0, waypoints=[hall.id],
        )
        _, p_stop1, _, ev_stop1 = advance_all_offscreen_movements(
            parties=[], character_states={npc.id: _snapshot(npc.id, hall.id, stop0_plan)},
            character_names={npc.id: npc.name}, edges=world.edges, locations=world.locations,
            start_player_location_id=office.id, new_player_location_id=office.id, elapsed_minutes=5.0,
        )
        assert p_stop1[npc.id] is not None and p_stop1[npc.id].status == "waiting_at_threshold"
        assert p_stop1[npc.id].blocked_target_location_id == office.id
        assert any(e.kind == "knocked_at_threshold" for e in ev_stop1)

        # Secret staging -> reachable target masking AND empty neighbors=[] cue exclusion
        sec_wait = MovementPlan(
            mode="manual", status="waiting_at_threshold", blocked_target_location_id=quarters.id,
            status_reason="Waiting outside Player Quarters (door locked).",
            target_location_ids=[quarters.id], waypoints=[secret.id],
        )
        masked_sec = mask_movement_plan_for_player(
            sec_wait, edges=world.edges, revealed_edge_ids=(), non_secret_reachable_ids={hall.id, quarters.id},
        )
        assert masked_sec is not None and masked_sec.blocked_target_location_id is None and masked_sec.status == "blocked"
        cue_empty_nbs = format_threshold_visitors_cue(
            world=world, active_location=quarters, neighbors=[], parties=[],
            character_states={npc.id: _snapshot(npc.id, secret.id, sec_wait)},
            character_name_map={npc.id: npc.name},
        )
        assert "Secret Alcove" not in cue_empty_nbs and npc.name not in cue_empty_nbs

        # CognitionBlock "no answer" coercion regression check
        assert CognitionBlock(door_decision="no answer").door_decision == "ignore_silent"  # type: ignore[arg-type]
        assert CognitionBlock(door_decision="do not answer").door_decision == "ignore_silent"  # type: ignore[arg-type]

    def test_direction_b_knock_prefix_visitor_reply_in_transit_obstacles_stream_and_phase5(
        self, empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        user, world, locs = _build_threshold_world(empty_repo)
        hall, office, quarters, lobby = (
            locs["Corridor 2B"], locs["Captain Office"], locs["Player Quarters"], locs["Dock Lobby"]
        )
        keycard = ItemInstance(
            id="k_office", name="Captain Keycard", note="Opens Office",
            unlocks_links=[MovementLinkOverride(from_location_id=hall.id, to_location_id=office.id, bidirectional=True)],
        )
        elena = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Elena Rostova", equipped=[keycard])
        marcus = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Marcus Hale")
        kaelen = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Kaelen Vance")
        talia = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Talia Moss")
        nyx = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Nyx")
        far = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Mina Park")

        locs_by_id = {loc.id: loc for loc in world.locations}
        hall_nbs = _neighbors_from_world(world, hall.id, locs_by_id, include_secret=False)
        blocked_nbs = get_blocked_visible_neighbors(hall_nbs, active_location_id=hall.id)

        # /knock with explicit_target_location_id strips destination prefix & supports /door + /tap aliases
        ok1, d1, r1, e1 = parse_knock_slash_command(
            "/knock Captain Office Open up!", blocked_nbs, explicit_target_location_id=office.id,
        )
        assert ok1 and e1 is None and d1 == office.id and r1 == "Open up!"
        ok2, d2, r2, e2 = parse_knock_slash_command(
            "/door Captain Office", blocked_nbs, explicit_target_location_id=office.id,
        )
        assert ok2 and e2 is None and d2 == office.id and r2 is None
        ok3, d3, r3, _ = parse_knock_slash_command("/tap Captain Office Anyone home?", blocked_nbs)
        assert ok3 and d3 == office.id and r3 == "Anyone home?"

        # Waiting visitor reply without @mention (even when quarters_nbs has no blocked exit)
        st_visitor = _snapshot(
            kaelen.id, hall.id,
            MovementPlan(mode="manual", status="waiting_at_threshold", blocked_target_location_id=quarters.id, target_location_ids=[quarters.id]),
        )
        wait_targets = collect_waiting_visitor_targets(
            participants=[kaelen], present_character_ids=set(),
            character_states={kaelen.id: st_visitor}, parties=[], active_location_id=quarters.id,
            neighbors=[], world_edges=world.edges,
        )
        assert wait_targets and wait_targets[0][0] == hall.id
        h_dest = detect_threshold_target_heuristic("Who is it?", [], active_location_id=quarters.id, waiting_visitors=wait_targets)
        assert h_dest == hall.id
        vis_res = resolve_phase1_threshold_targets(
            explicit_target_location_id=None, phase1_target_location_id=h_dest,
            blocked_neighbors=[], participants=[kaelen], present_character_ids=set(),
            character_states={kaelen.id: st_visitor}, parties=[], decomposed_message=None,
            world_edges=world.edges, user_message="Who is it?", active_location_id=quarters.id,
            all_visible_neighbors=_neighbors_from_world(world, quarters.id, locs_by_id, include_secret=False),
        )
        assert vis_res.contact_mode == "waiting_visitor_reply" and [c.id for c in (vis_res.threshold_characters or [])] == [kaelen.id]

        # in_transit NPC exclusion + cap=3 prioritizing @mentioned + allow_remote_mentions=False
        states_cap = {
            elena.id: _snapshot(elena.id, office.id, equipped=[keycard]),
            marcus.id: _snapshot(marcus.id, office.id),
            kaelen.id: _snapshot(kaelen.id, office.id),
            talia.id: _snapshot(talia.id, office.id),
            nyx.id: _snapshot(
                nyx.id, office.id,
                MovementPlan(mode="manual", status="moving", in_transit=True, target_location_ids=[hall.id]),
            ),
            far.id: _snapshot(far.id, lobby.id),
        }
        adj = collect_adjacent_threshold_character_ids(
            participants=[elena, marcus, kaelen, talia, nyx, far],
            present_character_ids=set(), blocked_neighbors=blocked_nbs,
            character_states=states_cap, parties=[], active_location_id=hall.id, all_visible_neighbors=hall_nbs,
        )
        assert nyx.id not in adj and far.id not in adj and len(adj) == 4

        decomp = decompose_user_message(
            '@Talia Moss: "Answer the door!"\n@Mina Park: "Offsite should stay public."',
            [elena, marcus, kaelen, talia, nyx],
            present_character_ids=set(),
            allow_remote_mentions=False,
            always_allow_character_ids=set(adj.keys()),
        )
        assert [w.character_id for w in decomp.whispers] == [talia.id]
        assert '@Mina Park: "Offsite should stay public."' in decomp.public_text
        cap_res = resolve_phase1_threshold_targets(
            explicit_target_location_id=None, phase1_target_location_id=office.id,
            blocked_neighbors=blocked_nbs, participants=[elena, marcus, kaelen, talia, nyx],
            present_character_ids=set(), character_states=states_cap, parties=[],
            decomposed_message=decomp, world_edges=world.edges, user_message=decomp.raw_message,
            active_location_id=hall.id, all_visible_neighbors=hall_nbs,
        )
        assert len(cap_res.threshold_characters or []) == MAX_THRESHOLD_TARGETS_PER_TURN
        assert cap_res.threshold_characters is not None and cap_res.threshold_characters[0].id == talia.id

        # Phase 3 threshold prompt injects edge obstacles ("Keypad lock")
        prompt_text, _ = build_threshold_cognition_user_prompt(
            character=elena, world=world, previous_state=states_cap[elena.id], active_location=hall,
            character_recalled_items=[], pre_turn=PreTurnAnalysis(), can_open=True,
            barrier_obstacles=["Keypad lock"],
        )
        assert "Keypad lock" in prompt_text

        # Offline multi-occupant ignore_silent: never emits silence sentence if someone speaks, emits once if all silent
        mixed_prose = build_offline_simulated_prose(
            user_message="/knock", character=None, previous_state=None, active_location=hall,
            neighbors=[], recalled_items=[], pre_turn=PreTurnAnalysis(threshold_target_location_id=office.id, threshold_target_character_ids=[elena.id, marcus.id]),
            is_solo=True, threshold_characters=[elena, marcus],
            established_cognitions={
                elena.id: CognitionBlock(want="Answer", plan="Speak", door_decision="talk_through_door"),
                marcus.id: CognitionBlock(want="Hide", plan="Stay quiet", door_decision="ignore_silent"),
            },
        )
        assert "no sound or answer" not in mixed_prose.lower()
        both_silent_prose = build_offline_simulated_prose(
            user_message="/knock", character=None, previous_state=None, active_location=hall,
            neighbors=[], recalled_items=[], pre_turn=PreTurnAnalysis(threshold_target_location_id=office.id, threshold_target_character_ids=[elena.id, marcus.id]),
            is_solo=True, threshold_characters=[elena, marcus],
            established_cognitions={
                elena.id: CognitionBlock(want="Hide", plan="Stay quiet", door_decision="ignore_silent"),
                marcus.id: CognitionBlock(want="Hide", plan="Stay quiet", door_decision="ignore_silent"),
            },
        )
        assert both_silent_prose.lower().count("no sound or answer") == 1

        # Phase 4 stream leading-tag guard strips <door_decision>...</door_decision> on >120 char stream
        import app.engine.phase3_actor as p3_actor

        class _MockActorStream:
            async def complete_structured(self, *args: Any, **kwargs: Any) -> Any:
                raise AssertionError("not used")

            async def stream_chat(self, *args: Any, **kwargs: Any):
                chunks = [
                    "<door_decision>talk_through",
                    "_door</door_decision>\n\n",
                    "Behind the reinforced steel door, Elena's muffled voice answers slowly and firmly across the narrow bulkhead corridor. " * 2,
                ]
                for c in chunks:
                    yield c

        monkeypatch.setattr(p3_actor, "llm_client", _MockActorStream())

        async def _collect_stream() -> str:
            deltas: list[str] = []
            async for ev in stream_phase4_prose(
                messages=[{"role": "user", "content": "/knock"}], user_message="/knock",
                character=None, previous_state=None, active_location=hall, neighbors=hall_nbs,
                recalled_items=[], pre_turn=PreTurnAnalysis(), is_solo=True, threshold_characters=[elena],
            ):
                if ev.get("event") == "prose_delta":
                    deltas.append(ev["data"]["delta"])
            return "".join(deltas)

        streamed_prose = asyncio.run(_collect_stream())
        assert "<door_decision>" not in streamed_prose and "Elena's muffled voice answers" in streamed_prose

        # Hook A unlock_door must NOT hijack unrelated movement to Dock Lobby
        camp = empty_repo.create_campaign(
            name="Regressions", world_id=world.id, character_id=elena.id,
            character_ids=[elena.id, marcus.id, far.id],
            character_locations={elena.id: office.id, marcus.id: office.id, far.id: lobby.id},
            start_focus="world",
        )
        unlock_turn = TurnNodeRecord(
            id="t_no_hijack", campaign_id=camp.id, parent_turn_id=camp.active_leaf_turn_id, depth_index=1,
            actor_id="__solo__", user_message="Head back to Dock Lobby while Elena unlocks Office.",
            raw_prose="Elena clicks the latch open behind you as you step back to Dock Lobby.",
            cognition=CognitionBlock(skipped=True),
            cognitions={elena.id: CognitionBlock(want="Unlock", plan="Unbolt.", door_decision="unlock_door")},
            pre_turn=PreTurnAnalysis(
                spatial_intent="move_known", threshold_target_location_id=office.id,
                threshold_contact_mode="knock", threshold_target_character_ids=[elena.id],
            ),
            world_snapshot=WorldStateSnapshot(
                turn_id="t_no_hijack", world_timestamp="2094-11-14 10:02", active_location_id=hall.id,
            ),
            character_states={elena.id: states_cap[elena.id]}, created_at="2094-11-14T10:02:00Z",
        )
        ctx_no_hijack = ClerkTurnContext(
            repo=empty_repo, campaign_id=camp.id, world_id=world.id, completed_turn=unlock_turn,
            active_location=hall, neighbors=hall_nbs, character=elena, persona_snapshot=_persona(user.id),
            branch_turns=[unlock_turn], world_rec=world, world_for_secrets=world,
            prev_states_by_char={elena.id: states_cap[elena.id]}, all_participants=[elena, far], threshold_characters=[elena],
            world_delta=WorldPostTurnDelta(
                elapsed_minutes=5, transition_type="move_existing",
                target_location_id=lobby.id, entered_location_name="Dock Lobby",
            ),
        )
        apply_threshold_spatial_override_before_stage1(ctx_no_hijack)
        assert ctx_no_hijack.world_delta.target_location_id == lobby.id

        # Step out from 2-member NPC party dissolves party, resumes paused plan & sets skip_char_ids
        npc_party = PartyRecord(
            id="p_npc", name="Command", member_ids=[elena.id, marcus.id],
            leader_id=elena.id, formed_at_turn_id="t0", location_id=office.id,
        )
        paused_elena = pause_plan_in_party(
            MovementPlan(mode="manual", target_location_ids=[lobby.id], waypoints=[office.id]),
            "paused_in_npc_party",
        )
        st_elena_party = _snapshot(elena.id, office.id, paused_elena, equipped=[keycard])
        st_marcus_party = _snapshot(marcus.id, office.id)
        ws_step = WorldStateSnapshot(
            turn_id="t_step", world_timestamp="2094-11-14 10:05", active_location_id=hall.id, parties=[npc_party],
        )
        turn_step = TurnNodeRecord(
            id="t_step", campaign_id=camp.id, parent_turn_id=camp.active_leaf_turn_id, depth_index=2,
            actor_id="__solo__", user_message="@Elena Rostova: Come outside.", raw_prose="Elena steps into Corridor 2B.",
            cognition=CognitionBlock(skipped=True),
            cognitions={elena.id: CognitionBlock(want="Talk in hall", plan="Step out.", door_decision="step_out")},
            pre_turn=PreTurnAnalysis(
                threshold_target_location_id=office.id, threshold_contact_mode="mention",
                threshold_target_character_ids=[elena.id],
            ),
            world_snapshot=ws_step, character_states={elena.id: st_elena_party, marcus.id: st_marcus_party},
            created_at="2094-11-14T10:05:00Z",
        )
        ctx_step = ClerkTurnContext(
            repo=empty_repo, campaign_id=camp.id, world_id=world.id, completed_turn=turn_step,
            active_location=hall, neighbors=hall_nbs, character=elena, persona_snapshot=_persona(user.id),
            branch_turns=[turn_step], world_rec=world, world_for_secrets=world,
            prev_states_by_char={elena.id: st_elena_party, marcus.id: st_marcus_party},
            all_participants=[elena, marcus], threshold_characters=[elena],
            world_delta=WorldPostTurnDelta(elapsed_minutes=1),
            updated_world_snapshot=ws_step.model_copy(deep=True),
            updated_states_by_char={elena.id: st_elena_party.model_copy(deep=True)},
        )
        reconcile_threshold_post_turn(ctx_step)
        assert (ctx_step.updated_world_snapshot.parties or []) == []
        assert ctx_step.updated_states_by_char[elena.id].current_location_id == hall.id
        assert elena.id in ctx_step.threshold_skip_char_ids
        assert ctx_step.updated_states_by_char[elena.id].movement_plan is not None
        assert ctx_step.updated_states_by_char[elena.id].movement_plan.status != "paused_in_npc_party"
        assert did_character_witness_turn_physically(
            turn_step.model_copy(
                update={
                    "world_snapshot": ctx_step.updated_world_snapshot,
                    "character_states": {elena.id: ctx_step.updated_states_by_char[elena.id]},
                }
            ),
            elena.id,
        ) is True

        # _apply_uncovered_remote_whisper_fallback skips threshold mentions even with threshold_target_location_id
        decomp_fallback = decompose_user_message(
            '@Elena Rostova: "Hold there."', [elena], present_character_ids=set(),
            allow_remote_mentions=True, always_allow_character_ids={elena.id},
        )
        ctx_fb = ClerkTurnContext(
            repo=empty_repo, campaign_id=camp.id, world_id=world.id, completed_turn=turn_step,
            active_location=hall, neighbors=hall_nbs, character=elena, persona_snapshot=_persona(user.id),
            branch_turns=[turn_step], world_rec=world, world_for_secrets=world,
            decomposed_msg=decomp_fallback, prev_states_by_char={elena.id: st_elena_party},
            threshold_characters=[elena], world_delta=WorldPostTurnDelta(elapsed_minutes=1),
            updated_world_snapshot=ws_step.model_copy(deep=True),
        )
        _apply_uncovered_remote_whisper_fallback(ctx_fb, set())
        assert elena.id not in ctx_fb.updated_states_by_char

        # reconcile_threshold_characters enforces location_transition="stay_here" and stores threshold recap;
        # _parse_verbatim_turn_metadata includes threshold_target_character_ids for backfill.
        ctx_rec = ClerkTurnContext(
            repo=empty_repo, campaign_id=camp.id, world_id=world.id, completed_turn=turn_step,
            active_location=hall, neighbors=hall_nbs, character=elena, persona_snapshot=_persona(user.id),
            branch_turns=[turn_step], world_rec=world, world_for_secrets=world,
            prev_states_by_char={elena.id: st_elena_party}, known_participants=[elena],
            threshold_characters=[elena],
            char_deltas={
                elena.id: CharacterAgentDelta(
                    mood_label="Firm", location_transition="move_to_neighbor",
                    remote_comms_recap="Agreed to meet outside the office.",
                )
            },
            world_delta=WorldPostTurnDelta(elapsed_minutes=1),
            updated_world_snapshot=ws_step.model_copy(deep=True),
        )
        reconcile_threshold_characters(ctx_rec)
        assert ctx_rec.char_deltas[elena.id].location_transition == "stay_here"
        assert ctx_rec.threshold_recaps[elena.id] == "Agreed to meet outside the office."
        assert elena.id in ctx_rec.updated_states_by_char

        _, rem_meta_ids, _, _ = _parse_verbatim_turn_metadata(
            {
                "pre_turn_json": '{"threshold_target_character_ids": ["char_thresh_1"]}',
                "post_turn_json": '{"remote_comms_recaps": {"char_thresh_1": "Spoke at threshold."}}',
                "cognitions_json": "{}",
            }
        )
        assert "char_thresh_1" in rem_meta_ids
