"""Phase 5 Clerk tests: dialogue end extraction, co-present mirroring, outcomes, CARE, and history."""

from __future__ import annotations

from collections.abc import Callable
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import ModelProfile, settings
from app.db.repository import CantinaRepository
from app.engine.appointment_extractor import (
    AppointmentExtractionOp,
    AppointmentExtractionResult,
    extract_and_apply_dialogue_appointments,
    should_run_appointment_end_check,
)
from app.engine.clerk.appointment_outcomes import process_appointment_outcomes
from app.engine.clerk.context import ClerkTurnContext
from app.engine.clerk.stage4_movement_gossip import advance_movements_routines_and_gossip
from app.engine.clerk.stage5_memories_events_indexing import persist_and_index_turn_post_clerk
from app.engine.gm_talk import _compute_branch_visibility
from app.engine.gm_talk.serialization import _format_movement_plan_summary
from app.engine.gm_tools import execute_gm_tool, mask_gm_movement_proposals_for_player
from app.engine.movement import evaluate_routine_schedule_state
from app.engine.movement.appointment_lifecycle import AppointmentOutcome
from app.engine.movement.routine_support import _sync_routine_hold_plan
from app.engine.parties import (
    is_unit_eligible_for_excused_departure,
    render_cognition_party_context,
    render_zone4_party_and_movement_blocks,
)
from app.engine.parties.appointment_cues import format_active_appointment_cue_line
from app.engine.parties.schedule_insight import render_cognition_schedule_awareness
from app.schemas.affective import RelationalEventSpec, TemperamentConfig
from app.schemas.character import BaselinePsyche, CharacterRecord, CharacterStateSnapshot, CognitionBlock
from app.schemas.gm import GmMovementPlanProposalDraft, GmMovementProposal
from app.schemas.llm_tools import LlmToolCall
from app.schemas.party import (
    AppointmentAttendee,
    AppointmentEntry,
    MovementPlan,
    PartyRecord,
    RouteStop,
    RoutineEntry,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    USER_PARTY_MEMBER_ID,
)
from app.schemas.persona import PersonaCreatePayload
from app.schemas.turn import (
    CharacterAgentDelta,
    PostTurnStateDelta,
    PreTurnAnalysis,
    WorldPostTurnDelta,
)
from app.schemas.world import LocationEdge, LocationEdgeDraft, LocationNode, LocationNodeDraft, WorldGlobalRules
from tests.factories import seed_character, seed_world


def _loc(lid: str, name: str) -> LocationNode:
    return LocationNode(
        id=lid,
        world_id="w1",
        name=name,
        summary="",
        description="",
        environmental_tags=[],
        is_starting_location=(lid == "hub"),
        is_visited=True,
    )


def _char(
    cid: str,
    name: str,
    *,
    archetype: str = "balanced",
    world_id: str = "w1",
) -> CharacterRecord:
    return CharacterRecord(
        id=cid,
        owner_user_id="u1",
        world_id=world_id,
        name=name,
        role_archetype="Fixer",
        tagline="Steady.",
        core_persona="Reliable fixer.",
        baseline_psyche=BaselinePsyche(
            core_drive="Survive",
            core_fear="Betrayal",
            default_want="Hold the line",
            default_plan="Stay alert",
            temperament=TemperamentConfig.model_validate(archetype),
        ),
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )


def _snap(
    cid: str,
    loc_id: str,
    plan: MovementPlan | None = None,
    *,
    turn_id: str = "t1",
) -> CharacterStateSnapshot:
    return CharacterStateSnapshot(
        turn_id=turn_id,
        character_id=cid,
        current_location_id=loc_id,
        mood_label="Calm",
        valence=0.0,
        arousal=0.1,
        active_want="Work",
        active_plan="Wait",
        movement_plan=plan,
    )


def test_should_run_appointment_end_check_prefilter_and_redos_safe() -> None:
    assert should_run_appointment_end_check("Let's wrap up now.", "They shook hands.", False) is False
    assert should_run_appointment_end_check("How is the weather?", "Calm evening.", True) is False
    assert should_run_appointment_end_check("Let's wrap up this meeting.", "Mira nods.", True) is True
    assert should_run_appointment_end_check("I gotta go early.", "He stands.", True) is True

    # ReDoS-safe linear O(n) execution on adversarial 60k-char string
    adversarial = ("in " + "a" * 5000 + " ") * 12
    t0 = time.monotonic()
    assert should_run_appointment_end_check(adversarial, adversarial, True) is False
    assert (time.monotonic() - t0) < 0.05


@pytest.mark.asyncio
async def test_extractor_offline_noop_end_only_and_copresent_mirroring(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    locs = [_loc("hub", "Hub"), _loc("plaza", "Plaza")]
    mira = _char("c_mira", "Mira")
    rook = _char("c_rook", "Rook")
    vex = _char("c_vex", "Vex")  # Off-screen relative to co_present_characters
    ongoing_appt = AppointmentEntry(
        id="a_now",
        scheduled_arrival_at="2084-06-15 10:00",
        location_id="plaza",
        status="ongoing",
        arrived_at="2084-06-15 10:00",
        started_at="2084-06-15 10:00",
        meeting_with=[AppointmentAttendee(kind="character", id="c_rook")],
    )
    states = {
        "c_mira": _snap("c_mira", "plaza", MovementPlan(mode="routine", appointments=[ongoing_appt])),
        "c_rook": _snap("c_rook", "plaza", None),
        "c_vex": _snap("c_vex", "hub", None),
    }

    class _ErrorLLM:
        async def complete_structured(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("offline")

    monkeypatch.setattr(settings, "allow_offline_fallback", True)
    off_res = await extract_and_apply_dialogue_appointments(
        world_timestamp="2084-06-15 10:05",
        user_message="Let's wrap up now.",
        turn_prose="They stand.",
        edges=[],
        allowed_locations=locs,
        co_present_characters=[mira, rook],
        character_states=states,
        co_present_npc_parties=[],
        player_location_id="plaza",
        clerk_profile=ModelProfile(provider="ollama", model="test", max_tokens=200),
        llm_client_override=_ErrorLLM(),
    )
    assert off_res.source == "offline_fallback"
    assert off_res.updated_char_plans == {}

    # end_only=True discards 'add' ops and applies 'end' op
    class _EndPlusAddLLM:
        async def complete_structured(self, messages: list[dict[str, str]], *args: Any, **kwargs: Any) -> Any:
            assert "Ongoing Appointments:" in messages[1]["content"]
            assert "a_now" in messages[1]["content"]
            return AppointmentExtractionResult(
                operations=[
                    AppointmentExtractionOp(
                        op="add",
                        explicitly_agreed=True,
                        unit_kind="character",
                        unit_id="c_mira",
                        scheduled_arrival_at="2084-06-15 18:00",
                        location_id="hub",
                        label="Ignored Add",
                    ),
                    AppointmentExtractionOp(
                        op="end",
                        explicitly_agreed=True,
                        unit_kind="character",
                        unit_id="c_mira",
                        appointment_id="a_now",
                    ),
                ]
            )

    end_res = await extract_and_apply_dialogue_appointments(
        world_timestamp="2084-06-15 10:05",
        user_message="Let's wrap up this meeting.",
        turn_prose="They pack up.",
        edges=[],
        allowed_locations=locs,
        co_present_characters=[mira, rook],
        character_states=states,
        co_present_npc_parties=[],
        player_location_id="plaza",
        clerk_profile=ModelProfile(provider="ollama", model="test", max_tokens=200),
        llm_client_override=_EndPlusAddLLM(),
        end_only=True,
        known_characters=[mira, rook, vex],
    )
    assert end_res.source == "llm"
    assert "c_mira" in end_res.updated_char_plans
    mira_appts = end_res.updated_char_plans["c_mira"].appointments  # type: ignore[union-attr]
    assert len(mira_appts) == 1
    assert mira_appts[0].end_requested_at == "2084-06-15 10:05"
    assert mira_appts[0].end_request_reason == "explicit_end"

    # Full extraction: 'add' with co-present Rook + offscreen Vex mirrors ONLY onto Rook
    class _AddWithAttendeesLLM:
        async def complete_structured(self, *args: Any, **kwargs: Any) -> Any:
            return AppointmentExtractionResult(
                operations=[
                    AppointmentExtractionOp(
                        op="add",
                        explicitly_agreed=True,
                        unit_kind="character",
                        unit_id="c_mira",
                        scheduled_arrival_at="2084-06-15 18:00",
                        location_id="hub",
                        label="Evening Brief",
                        meeting_with=["c_rook", "c_vex", "player"],
                    )
                ]
            )

    add_res = await extract_and_apply_dialogue_appointments(
        world_timestamp="2084-06-15 10:05",
        user_message="Let's all meet at Hub at 18:00.",
        turn_prose="Mira nods to Rook.",
        edges=[],
        allowed_locations=locs,
        co_present_characters=[mira, rook],
        character_states={"c_mira": _snap("c_mira", "plaza", None), "c_rook": _snap("c_rook", "plaza", None), "c_vex": _snap("c_vex", "hub", None)},
        co_present_npc_parties=[],
        player_location_id="plaza",
        clerk_profile=ModelProfile(provider="ollama", model="test", max_tokens=200),
        llm_client_override=_AddWithAttendeesLLM(),
        known_characters=[mira, rook, vex],
    )
    assert "c_mira" in add_res.updated_char_plans
    assert "c_rook" in add_res.updated_char_plans
    assert "c_vex" not in add_res.updated_char_plans
    mira_added = add_res.updated_char_plans["c_mira"].appointments[0]  # type: ignore[union-attr]
    rook_added = add_res.updated_char_plans["c_rook"].appointments[0]  # type: ignore[union-attr]
    assert mira_added.group_id is not None
    assert rook_added.group_id == mira_added.group_id
    assert {a.key for a in mira_added.meeting_with} == {"character:c_rook", "character:c_vex", "player"}
    assert "character:c_mira" in {a.key for a in rook_added.meeting_with}


@pytest.mark.asyncio
async def test_clerk_stage4_explicit_end_propagates_offscreen_care_temperaments_double_jeopardy_secret_and_persist(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, repo, _ = api_env
    _, user_id, _ = api_user_factory("clerk_p5")
    persona = repo.create_persona(PersonaCreatePayload(name="Alex"), user_id)
    w = seed_world(
        repo,
        owner_id=user_id,
        locations=[
            LocationNodeDraft(key="hub", name="Hub", summary="H", description="H", is_starting_location=True),
            LocationNodeDraft(key="plaza", name="Plaza", summary="P", description="P", is_character_starting_location=True),
            LocationNodeDraft(key="vault", name="Hidden Vault", summary="V", description="V", is_character_starting_location=True),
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
            starting_timestamp="2084-06-15 10:00",
            auto_extract_appointments=False,
        ),
    )
    hub_id, plaza_id, vault_id = w.locations[0].id, w.locations[1].id, w.locations[2].id
    # Give c1 confidant temperament and c3 paranoiac temperament for CARE delta comparison
    c1 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Mira")
    c2 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Rook")
    c3 = seed_character(repo, owner_id=user_id, world_id=w.id, name="ParanoidVex")
    c1 = c1.model_copy(update={"baseline_psyche": c1.baseline_psyche.model_copy(update={"temperament": TemperamentConfig.model_validate("confidant")})})
    c3 = c3.model_copy(update={"baseline_psyche": c3.baseline_psyche.model_copy(update={"temperament": TemperamentConfig.model_validate("paranoiac")})})
    camp = repo.create_campaign(
        name="Clerk Outcomes",
        world_id=w.id,
        character_id=c1.id,
        character_ids=[c1.id, c2.id, c3.id],
        persona_id=persona.id,
        owner_id=user_id,
    )
    b0 = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert b0 is not None
    root_tid = camp.active_leaf_turn_id
    assert root_tid is not None

    # c1 (on-screen at plaza) & c2 (offscreen, separated at hub but sharing group_id) are in ongoing a_grp
    gid = "grp_sync_end"
    a_c1 = AppointmentEntry(
        id="a_grp_c1",
        scheduled_arrival_at="2084-06-15 10:00",
        location_id=plaza_id,
        linger_minutes=60,
        grace_minutes=15,
        status="ongoing",
        arrived_at="2084-06-15 10:00",
        started_at="2084-06-15 10:00",
        group_id=gid,
        attended_ids=[f"character:{c2.id}"],
        meeting_with=[AppointmentAttendee(kind="character", id=c2.id)],
    )
    a_c2 = AppointmentEntry(
        id="a_grp_c2",
        scheduled_arrival_at="2084-06-15 10:00",
        location_id=plaza_id,
        linger_minutes=60,
        grace_minutes=15,
        status="ongoing",
        arrived_at="2084-06-15 10:00",
        started_at="2084-06-15 10:00",
        group_id=gid,
        attended_ids=[f"character:{c1.id}"],
        meeting_with=[AppointmentAttendee(kind="character", id=c1.id)],
    )
    st1 = b0.character_states[c1.id].model_copy(update={"current_location_id": plaza_id, "movement_plan": MovementPlan(mode="routine", appointments=[a_c1])})
    st2 = b0.character_states[c2.id].model_copy(update={"current_location_id": plaza_id, "movement_plan": MovementPlan(mode="routine", appointments=[a_c2])})
    st3 = b0.character_states[c3.id].model_copy(update={"current_location_id": hub_id, "movement_plan": None})
    ws_next = b0.current_world_snapshot.model_copy(update={"active_location_id": plaza_id, "world_timestamp": "2084-06-15 10:05"})

    t1 = repo.save_turn_node(
        turn_id="t_end_test",
        campaign_id=camp.id,
        parent_turn_id=root_tid,
        depth_index=1,
        user_message="Let's wrap up this meeting now.",
        actor_id=c1.id,
        raw_prose="Mira nods: 'That's all for now.'",
        cognition=CognitionBlock(skipped=False),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=ws_next,
        character_state=st1,
        recalled_items=[],
        extra_character_states=[st2, st3],
    )

    class _TurnEndLLM:
        async def complete_structured(self, *args: Any, **kwargs: Any) -> Any:
            return AppointmentExtractionResult(
                operations=[
                    AppointmentExtractionOp(
                        op="end",
                        explicitly_agreed=True,
                        unit_kind="character",
                        unit_id=c1.id,
                        appointment_id="a_grp_c1",
                    )
                ]
            )

    from app.engine import appointment_extractor as ae_mod

    monkeypatch.setattr(ae_mod, "llm_client", _TurnEndLLM())

    ctx = ClerkTurnContext(
        repo=repo,
        campaign_id=camp.id,
        world_id=w.id,
        character=c1,
        completed_turn=t1,
        active_location=w.locations[1],
        neighbors=[],
        present_characters=[c1],
        all_participants=[c1, c2, c3],
        persona_snapshot=persona,
    )
    ctx.clerk_prof = ModelProfile(provider="ollama", model="test", max_tokens=200)
    ctx.world_rec = w
    ctx.scene_characters = [c1]
    ctx.known_participants = [c1, c2, c3]
    ctx.char_name_map = {c1.id: c1.name, c2.id: c2.name, c3.id: c3.name}
    ctx.updated_world_snapshot = ws_next.model_copy(deep=True)
    ctx.new_location_id = plaza_id
    ctx.current_timestamp = "2084-06-15 10:00"
    ctx.new_timestamp = "2084-06-15 10:05"
    ctx.turn_elapsed = 5
    ctx.new_campaign_elapsed = 5
    ctx.auto_extract_appointments_enabled = False  # end_only must still trigger!
    ctx.all_char_locations = {c1.id: plaza_id, c2.id: hub_id, c3.id: hub_id}  # c2 was offscreen; Trap 13 preserves turn-start
    ctx.prev_states_by_char = {c1.id: st1, c2.id: st2, c3.id: st3}
    ctx.updated_states_by_char = {c1.id: st1.model_copy()}
    ctx.world_delta = WorldPostTurnDelta()

    await advance_movements_routines_and_gossip(ctx)

    # Both c1 AND off-screen c2 finalized their mirrored ongoing appointment on the same turn!
    assert ctx.updated_states_by_char[c1.id].movement_plan is None
    assert ctx.updated_states_by_char[c2.id].movement_plan is None
    ended_evs = [e for e in (ctx.party_event_delta.movement_events if ctx.party_event_delta else []) if e.kind == "appointment_ended_early"]
    assert len(ended_evs) == 2
    assert len(ctx.appointment_history_rows) == 2
    assert all(r["outcome"] == "completed" and r["outcome_subtype"] == "explicit_end" for r in ctx.appointment_history_rows)

    # Now test CARE no-show outcomes directly: temperament divergence, double-jeopardy skip, dedup, secret redaction, & Stage 5 persistence
    # Put missing attendee player ("user") + secret venue (vault_id) stood-up across confidant (c1) and paranoiac (c3),
    # plus Stage 4A already recorded user rel event for c1 (so c1 skips CARE shift while still keeping memory!).
    ctx.char_deltas[c1.id] = CharacterAgentDelta(
        relational_events=[RelationalEventSpec(target="user", warmth_shift="mild_neg", note="Stage 4A handled")]
    )
    stood_c1 = AppointmentEntry(
        id="a_stood_c1", scheduled_arrival_at="2084-06-15 09:00", location_id=vault_id,
        status="pending", arrived_at="2084-06-15 09:00", group_id="grp_stood",
        meeting_with=[AppointmentAttendee(kind="player")],
    )
    stood_c3 = stood_c1.model_copy(update={"id": "a_stood_c3"})
    process_appointment_outcomes(
        ctx,
        [
            AppointmentOutcome(
                unit_kind="solo", unit_id=c1.id, unit_name=c1.name, owner_char_ids=(c1.id,),
                appointment=stood_c1, outcome="missed", subtype="missed_stood_up", terminal_at="2084-06-15 09:30",
                present_owner_char_ids=(c1.id,), attended_keys=(), no_show_keys=("player",),
            ),
            # Duplicate outcome for same (observer, target) in mirrored group -> deduped!
            AppointmentOutcome(
                unit_kind="solo", unit_id=c1.id, unit_name=c1.name, owner_char_ids=(c1.id,),
                appointment=stood_c1, outcome="missed", subtype="missed_stood_up", terminal_at="2084-06-15 09:30",
                present_owner_char_ids=(c1.id,), attended_keys=(), no_show_keys=("player",),
            ),
            AppointmentOutcome(
                unit_kind="solo", unit_id=c3.id, unit_name=c3.name, owner_char_ids=(c3.id,),
                appointment=stood_c3, outcome="missed", subtype="missed_stood_up", terminal_at="2084-06-15 09:30",
                present_owner_char_ids=(c3.id,), attended_keys=(), no_show_keys=("player",),
            ),
        ],
        non_secret_reachable_ids={hub_id, plaza_id},
    )

    # Secret venue redacted to "a private venue" + deduped to 1 memory shard for c1
    c1_mems = [m for m in ctx.raw_shards_by_char[c1.id] if m.id.startswith("mem_appt_noshow_")]
    c3_mems = [m for m in ctx.raw_shards_by_char[c3.id] if m.id.startswith("mem_appt_noshow_")]
    assert len(c1_mems) == 1 and len(c3_mems) == 1
    assert "a private venue" in c1_mems[0].content
    assert "Hidden Vault" not in c1_mems[0].content

    # Double-jeopardy: c1's Stage 4A skipped D6 CARE shift (no care_state created/mutated for c1 by process_appointment_outcomes),
    # while off-screen c3 (paranoiac) received hydrated care_state + negative warmth/respect/trust + grievance!
    persona_cid = camp.persona_character_id
    assert persona_cid is not None
    c3_care = ctx.updated_states_by_char[c3.id].care_state
    assert c3_care is not None
    edge_c3_user = c3_care.relations[persona_cid]
    assert edge_c3_user.warmth < 0.0
    assert edge_c3_user.respect < 0.0
    assert edge_c3_user.trust < 0.0
    assert edge_c3_user.grievance > 0.0
    assert c3.id in ctx.appointment_miss_memory_char_ids

    # Compare temperament divergence directly: confidant vs paranoiac under same stood-up outcome
    ctx_cmp = ClerkTurnContext(
        repo=repo, campaign_id=camp.id, world_id=w.id, character=c1, completed_turn=t1,
        active_location=w.locations[1], neighbors=[], present_characters=[c1], all_participants=[c1, c3],
    )
    ctx_cmp.world_rec = w
    ctx_cmp.updated_world_snapshot = ws_next.model_copy(deep=True)
    ctx_cmp.known_participants = [c1, c3]
    ctx_cmp.char_name_map = {c1.id: c1.name, c3.id: c3.name}
    ctx_cmp.prev_states_by_char = {c1.id: st1, c3.id: st3}
    ctx_cmp.updated_states_by_char = {c1.id: st1.model_copy(), c3.id: st3.model_copy()}
    process_appointment_outcomes(
        ctx_cmp,
        [
            AppointmentOutcome(
                unit_kind="solo", unit_id=c1.id, unit_name=c1.name, owner_char_ids=(c1.id,),
                appointment=stood_c1, outcome="missed", subtype="missed_stood_up", terminal_at="2084-06-15 09:30",
                present_owner_char_ids=(c1.id,), attended_keys=(), no_show_keys=("player",),
            ),
            AppointmentOutcome(
                unit_kind="solo", unit_id=c3.id, unit_name=c3.name, owner_char_ids=(c3.id,),
                appointment=stood_c3, outcome="missed", subtype="missed_stood_up", terminal_at="2084-06-15 09:30",
                present_owner_char_ids=(c3.id,), attended_keys=(), no_show_keys=("player",),
            ),
        ],
        non_secret_reachable_ids={hub_id, plaza_id},
    )
    w_conf = ctx_cmp.updated_states_by_char[c1.id].care_state.relations[persona_cid].warmth  # type: ignore[union-attr]
    w_para = ctx_cmp.updated_states_by_char[c3.id].care_state.relations[persona_cid].warmth  # type: ignore[union-attr]
    assert w_para < w_conf < 0.0

    # Stage 5 persists history rows & off-screen observer memories + CARE state atomically
    await persist_and_index_turn_post_clerk(ctx)
    persisted_hist = repo.list_campaign_appointment_history(camp.id)
    assert len(persisted_hist) >= 2
    assert {r["outcome_subtype"] for r in persisted_hist} == {"explicit_end", "missed_stood_up"}
    persisted_c3_mems = repo.get_raw_campaign_character_memories(camp.id, c3.id)
    assert any(m.id.startswith("mem_appt_noshow_") for m in persisted_c3_mems)


def test_phase6_cues_html_escape_secret_masking_and_status_suppression() -> None:
    edges = [
        LocationEdge(id="e1", world_id="w1", from_location_id="hub", to_location_id="plaza", direction_label="E", distance_meters=700),
        LocationEdge(id="e2", world_id="w1", from_location_id="plaza", to_location_id="hub", direction_label="W", distance_meters=700),
    ]
    loc_names = {"hub": "Hub", "plaza": "Plaza<script>", "vault": "Secret Vault"}
    cmap = {"c1": "Mira", "c2": "Rook<b>", "c3": "Vex"}

    # 1. Waiting cue + HTML escaping
    waiting_plan = MovementPlan(
        mode="routine",
        appointments=[
            AppointmentEntry(
                id="a_wait",
                scheduled_arrival_at="2084-06-15 10:00",
                location_id="plaza",
                label="Brief <tag>",
                linger_minutes=45,
                grace_minutes=20,
                status="pending",
                arrived_at="2084-06-15 09:55",
                meeting_with=[AppointmentAttendee(kind="character", id="c2")],
            )
        ],
    )
    wait_cue = format_active_appointment_cue_line(
        waiting_plan,
        current_location_id="plaza",
        world_timestamp="2084-06-15 10:05",
        location_names=loc_names,
        non_secret_reachable_location_ids={"hub", "plaza"},
        character_name_map=cmap,
        subject_prefix="Personal Schedule:",
    )
    assert wait_cue is not None
    assert "waiting for Rook&lt;b&gt;" in wait_cue
    assert "Plaza&lt;script&gt;" in wait_cue
    assert "<script>" not in wait_cue and "<b>" not in wait_cue

    # 2. Ongoing_partial cue + full ongoing cue (even after relocating together!) + late/excuse_self suppressed
    partial_plan = MovementPlan(
        mode="routine",
        routine_entries=[RoutineEntry(target_time="10:15", location_id="hub", label="Patrol")],
        delayed_target_location_id="hub",
        delayed_target_time="10:15",
        late_by_minutes=25,
        appointments=[
            AppointmentEntry(
                id="a_part",
                scheduled_arrival_at="2084-06-15 10:00",
                location_id="plaza",
                linger_minutes=60,
                grace_minutes=30,
                status="ongoing_partial",
                arrived_at="2084-06-15 10:00",
                started_at="2084-06-15 10:00",
                attended_ids=["character:c2"],
                meeting_with=[
                    AppointmentAttendee(kind="character", id="c2"),
                    AppointmentAttendee(kind="character", id="c3"),
                ],
            )
        ],
    )
    part_cue = format_active_appointment_cue_line(
        partial_plan,
        current_location_id="hub",  # relocated together away from plaza!
        world_timestamp="2084-06-15 10:40",
        location_names=loc_names,
        non_secret_reachable_location_ids={"hub", "plaza"},
        character_name_map=cmap,
    )
    assert part_cue is not None
    assert "In partial meeting" in part_cue
    assert "awaiting Vex" in part_cue
    assert "relocating together" in part_cue

    # No late cue & no excused departure while ongoing_partial
    r_cue = evaluate_routine_schedule_state(
        partial_plan,
        current_location_id="hub",
        world_timestamp="2084-06-15 10:40",
        edges=edges,
        non_secret_reachable_ids={"hub", "plaza"},
    )
    assert r_cue.cue_kind == "none"
    elig, _ = is_unit_eligible_for_excused_departure(
        partial_plan,
        current_location_id="hub",
        world_timestamp="2084-06-15 10:40",
        world_edges=edges,
        non_secret_reachable_location_ids={"hub", "plaza"},
    )
    assert elig is False
    synced = _sync_routine_hold_plan("hub", partial_plan, "2084-06-15 10:40", edges=edges, valid_location_ids={"hub", "plaza"})
    assert synced.late_by_minutes == 0
    assert synced.delayed_target_location_id is None

    # 3. Secret venue redacts attendee name -> "someone" and venue -> "a private venue"
    sec_ongoing = MovementPlan(
        mode="routine",
        appointments=[
            AppointmentEntry(
                id="a_sec",
                scheduled_arrival_at="2084-06-15 10:00",
                location_id="vault",
                linger_minutes=45,
                status="ongoing",
                arrived_at="2084-06-15 10:00",
                started_at="2084-06-15 10:00",
                attended_ids=["character:c2"],
                meeting_with=[AppointmentAttendee(kind="character", id="c2")],
            )
        ],
    )
    sec_cue = format_active_appointment_cue_line(
        sec_ongoing,
        current_location_id="vault",
        world_timestamp="2084-06-15 10:15",
        location_names=loc_names,
        non_secret_reachable_location_ids={"hub", "plaza"},
        character_name_map=cmap,
    )
    assert sec_cue is not None
    assert "with someone" in sec_cue
    assert "a private venue" in sec_cue
    assert "Secret Vault" not in sec_cue and "Rook" not in sec_cue

    # 4. Party-companion ongoing cue in cognition_prompts & zone4_prompts
    comp = _char("c_comp", "Comp")
    companion_plan = MovementPlan(
        mode="routine",
        status="paused_in_player_party",
        appointments=[
            AppointmentEntry(
                id="a_comp",
                scheduled_arrival_at="2084-06-15 10:00",
                location_id="plaza",
                linger_minutes=45,
                status="ongoing",
                arrived_at="2084-06-15 10:00",
                started_at="2084-06-15 10:00",
                attended_ids=["character:c2"],
                meeting_with=[AppointmentAttendee(kind="character", id="c2")],
            )
        ],
    )
    player_party = PartyRecord(
        id="p_user", name="Crew", member_ids=[USER_PARTY_MEMBER_ID, "c_comp"], leader_id=USER_PARTY_MEMBER_ID, location_id="plaza"
    )
    cog_ctx = render_cognition_party_context(
        character_id="c_comp",
        character_name="Comp",
        active_parties=[player_party],
        active_location_id="plaza",
        pre_turn=PreTurnAnalysis(),
        character_name_map={"c_comp": "Comp", "c2": "Rook"},
        character_state=_snap("c_comp", "plaza", companion_plan),
        persona_name="Alex",
        world_timestamp="2084-06-15 10:10",
        world_edges=edges,
        location_names=loc_names,
        non_secret_reachable_location_ids={"hub", "plaza"},
    )
    assert "In ongoing meeting with Rook" in cog_ctx
    z4_ctx = render_zone4_party_and_movement_blocks(
        active_location_id="plaza",
        active_location_name="Plaza",
        active_parties=[player_party],
        present_characters=[comp],
        pre_turn=PreTurnAnalysis(),
        character_name_map={"c_comp": "Comp", "c2": "Rook"},
        persona_name="Alex",
        character_states={"c_comp": _snap("c_comp", "plaza", companion_plan)},
        world_timestamp="2084-06-15 10:10",
        world_edges=edges,
        location_names=loc_names,
        non_secret_reachable_location_ids={"hub", "plaza"},
    )
    assert "In ongoing meeting with Rook" in z4_ctx

    # 5. Trap 19: end_requested_at set alongside depart_next_turn=True suppresses active ongoing cue
    ending_with_depart = MovementPlan(
        mode="routine",
        depart_next_turn=True,
        route_stops=[],
        appointments=[
            AppointmentEntry(
                id="a_ending",
                scheduled_arrival_at="2084-06-15 10:00",
                location_id="plaza",
                linger_minutes=45,
                status="ongoing",
                arrived_at="2084-06-15 10:00",
                started_at="2084-06-15 10:00",
                end_requested_at="2084-06-15 10:10",
                end_request_reason="explicit_end",
                attended_ids=["character:c2"],
                meeting_with=[AppointmentAttendee(kind="character", id="c2")],
            )
        ],
    )
    assert (
        format_active_appointment_cue_line(
            ending_with_depart,
            current_location_id="plaza",
            world_timestamp="2084-06-15 10:10",
            location_names=loc_names,
            non_secret_reachable_location_ids={"hub", "plaza"},
            character_name_map=cmap,
        )
        is None
    )
    insight = render_cognition_schedule_awareness(
        character_id="c1",
        char_party=None,
        character_state=_snap("c1", "plaza", partial_plan),
        active_location_id="plaza",
        player_label="Alex",
        world_timestamp="2084-06-15 10:40",
        location_names=loc_names,
        non_secret_reachable_location_ids={"hub", "plaza"},
        expanded=True,
    )
    assert insight is not None
    assert "Ongoing (partial) meeting" in insight


@pytest.mark.asyncio
async def test_phase7_gm_proposals_confirm_mirroring_query_masking_and_serialization(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("gm_p7")
    persona = repo.create_persona(PersonaCreatePayload(name="Runner"), user_id)
    w = seed_world(
        repo,
        owner_id=user_id,
        locations=[
            LocationNodeDraft(key="hub", name="Hub", summary="H", description="H", is_starting_location=True),
            LocationNodeDraft(key="plaza", name="Plaza", summary="P", description="P", is_character_starting_location=True),
            LocationNodeDraft(key="vault", name="Vault", summary="V", description="V", is_character_starting_location=True),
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
        ),
    )
    hub_id, plaza_id, vault_id = w.locations[0].id, w.locations[1].id, w.locations[2].id
    c1 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Mira")
    c2 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Rook")
    camp = repo.create_campaign(
        name="GM Phase 7", world_id=w.id, character_id=c1.id, character_ids=[c1.id, c2.id], persona_id=persona.id, owner_id=user_id
    )
    b0 = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert b0 is not None
    vis_player = _compute_branch_visibility(b0)

    # 1. propose_movement_plan with meeting_with + mirror_to_attendees -> confirm -> mirrors onto c2!
    emitted: list[Any] = []
    prop_res, _, mprop = await execute_gm_tool(
        repo,
        bundle=b0,
        vis=vis_player,
        base_world_ids=set(),
        call=LlmToolCall(
            id="tc_mw",
            name="propose_movement_plan",
            arguments={
                "unit_kind": "character",
                "unit_id_or_name": "Mira",
                "action": "set",
                "mirror_to_attendees": True,
                "appointments": [
                    {
                        "scheduled_arrival_at": "2084-06-15 11:00",
                        "location_id": plaza_id,
                        "label": "Briefing",
                        "meeting_with": ["Rook", "player"],
                    }
                ],
            },
        ),
        emitted_proposals=emitted,
    )
    assert prop_res["status"] == "proposal_ready"
    assert mprop is not None
    assert {a.key for a in mprop.draft.appointments[0].meeting_with} == {
        f"character:{c2.id}",
        f"character:{b0.campaign.persona_character_id}",
    }

    _, asst_msg = repo.append_gm_message_pair(
        camp.id,
        b0.active_branch_turns[-1].id,
        "Arrange briefing",
        [],
        "Proposal attached.",
        [],
        assistant_movement_proposals=[mprop],
    )
    confirm_res = client.post(
        f"/api/campaigns/{camp.id}/gm/movement-proposals/{mprop.id}/confirm",
        headers=headers,
        json={"proposal_message_id": asst_msg.id, "draft": mprop.draft.model_dump()},
    )
    assert confirm_res.status_code == 200
    b_after = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert b_after is not None
    mira_appts = b_after.character_states[c1.id].movement_plan.appointments  # type: ignore[union-attr]
    rook_appts = b_after.character_states[c2.id].movement_plan.appointments  # type: ignore[union-attr]
    assert len(mira_appts) == 1 and len(rook_appts) == 1
    assert mira_appts[0].group_id is not None
    assert rook_appts[0].group_id == mira_appts[0].group_id

    # 2. Secret proposal masks meeting_with -> [] + meeting_with_hidden=True in Player Mode
    sec_prop = GmMovementProposal(
        id="mprop_sec_mw",
        status="pending",
        draft=GmMovementPlanProposalDraft(
            unit_kind="character",
            unit_id=c1.id,
            unit_name="Mira",
            action="set",
            mode="routine",
            appointments=[
                AppointmentEntry(
                    id="sec_mw",
                    scheduled_arrival_at="2084-06-15 16:00",
                    location_id=vault_id,
                    label="Secret Vault Brief",
                    meeting_with=[AppointmentAttendee(kind="character", id=c2.id)],
                )
            ],
        ),
    )
    masked = mask_gm_movement_proposals_for_player(
        [sec_prop],
        unlock_lore=False,
        edges=w.edges,
        revealed_edge_ids=set(),
        revealed_edge_pairs=set(),
        non_secret_reachable_ids={hub_id, plaza_id},
    )
    masked_appt = masked[0].draft.appointments[0]
    assert masked_appt.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
    assert masked_appt.meeting_with == []
    assert masked_appt.meeting_with_hidden is True

    # 3. Query & serialization: ongoing secret meeting redacts location & route_suspended_by_appointment_id
    leaf_id = repo.get_campaign(camp.id, owner_id=user_id).active_leaf_turn_id  # type: ignore[union-attr]
    assert leaf_id is not None
    secret_live_plan = MovementPlan(
        mode="routine",
        route_stops=[RouteStop(location_id=plaza_id)],
        route_suspended_by_appointment_id="sec_live",
        appointments=[
            AppointmentEntry(
                id="sec_live",
                scheduled_arrival_at="2084-06-15 08:00",
                location_id=vault_id,
                status="ongoing",
                arrived_at="2084-06-15 08:00",
                started_at="2084-06-15 08:00",
                attended_ids=[f"character:{c2.id}"],
                meeting_with=[AppointmentAttendee(kind="character", id=c2.id)],
            )
        ],
    )
    st1 = b_after.character_states[c1.id].model_copy(update={"movement_plan": secret_live_plan})
    repo.update_turn_post_clerk(
        turn_id=leaf_id,
        post_turn=PostTurnStateDelta(),
        updated_world_snapshot=b_after.current_world_snapshot,
        updated_character_state=st1,
        extra_character_states=[b_after.character_states[c2.id]],
    )
    b_query = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert b_query is not None
    vis_q = _compute_branch_visibility(b_query)
    q_res, _, _ = await execute_gm_tool(
        repo,
        bundle=b_query,
        vis=vis_q,
        base_world_ids=set(),
        call=LlmToolCall(id="tc_q", name="get_movement_plans", arguments={"unit_query": "Mira"}),
        emitted_proposals=[],
    )
    q_mp = q_res["solo_characters"][0]["movement_plan"]
    assert q_mp["route_suspended_by_appointment_id"] is None
    assert q_mp["appointments"][0]["meeting_with"] == []
    assert q_mp["appointments"][0]["meeting_with_hidden"] is True
    summary_player = _format_movement_plan_summary(secret_live_plan, vis=vis_q)
    assert summary_player == "In ongoing meeting"

    # 4. Negative cases for propose_movement_plan: self-ref, unknown attendee, overlap return curated validation_error
    for bad_label, bad_appts in (
        (
            "self-ref",
            [{"scheduled_arrival_at": "2084-06-15 11:00", "location_id": plaza_id, "meeting_with": ["Mira"]}],
        ),
        (
            "unknown-att",
            [{"scheduled_arrival_at": "2084-06-15 11:00", "location_id": plaza_id, "meeting_with": ["NoSuchNPC"]}],
        ),
        (
            "overlap",
            [
                {"scheduled_arrival_at": "2084-06-15 11:00", "location_id": plaza_id, "linger_minutes": 60},
                {"scheduled_arrival_at": "2084-06-15 11:30", "location_id": hub_id, "linger_minutes": 30},
            ],
        ),
    ):
        bad_res, _, bad_prop = await execute_gm_tool(
            repo,
            bundle=b0,
            vis=vis_player,
            base_world_ids=set(),
            call=LlmToolCall(
                id=f"tc_bad_{bad_label}",
                name="propose_movement_plan",
                arguments={
                    "unit_kind": "character",
                    "unit_id_or_name": "Mira",
                    "action": "set",
                    "appointments": bad_appts,
                },
            ),
            emitted_proposals=[],
        )
        assert bad_prop is None, bad_label
        assert bad_res["status"] == "validation_error", bad_label


def test_unmirrored_partial_no_show_observers_and_hard_wallclock_cue_end(
    api_env: tuple[TestClient, CantinaRepository, Any],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    """FR-6.3 present non-owner attendees receive memories/CARE too; FR-8 cue uses hard wall-clock end."""
    _, repo, _ = api_env
    _, user_id, _ = api_user_factory("obs_p5")
    persona = repo.create_persona(PersonaCreatePayload(name="Alex"), user_id)
    w = seed_world(
        repo,
        owner_id=user_id,
        locations=[
            LocationNodeDraft(key="hub", name="Hub", summary="H", description="H", is_starting_location=True),
            LocationNodeDraft(key="plaza", name="Plaza", summary="P", description="P", is_character_starting_location=True),
        ],
        edges=[LocationEdgeDraft(from_key="hub", to_key="plaza", direction_label="E", distance_meters=700)],
        global_rules=WorldGlobalRules(
            genre="Cyberpunk", tone="Noir", setting_overview="Rain", tech_or_magic_rules="Tech", starting_timestamp="2084-06-15 10:00"
        ),
    )
    hub_id, plaza_id = w.locations[0].id, w.locations[1].id
    c1 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Mira")
    c2 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Rook")
    c3 = seed_character(repo, owner_id=user_id, world_id=w.id, name="Vex")
    camp = repo.create_campaign(
        name="Observer Camp", world_id=w.id, character_id=c1.id, character_ids=[c1.id, c2.id, c3.id], persona_id=persona.id, owner_id=user_id
    )
    b0 = repo.get_campaign_state_bundle(camp.id, owner_id=user_id)
    assert b0 is not None
    root_tid = camp.active_leaf_turn_id
    assert root_tid is not None
    t1 = repo.save_turn_node(
        turn_id="t_obs_1", campaign_id=camp.id, parent_turn_id=root_tid, depth_index=1,
        user_message="Wait", actor_id=c1.id, raw_prose="They waited.", cognition=CognitionBlock(skipped=True),
        pre_turn=PreTurnAnalysis(), world_snapshot=b0.current_world_snapshot,
        character_state=b0.character_states[c1.id], recalled_items=[],
        extra_character_states=[b0.character_states[c2.id], b0.character_states[c3.id]],
    )
    ctx = ClerkTurnContext(
        repo=repo, campaign_id=camp.id, world_id=w.id, character=c1, completed_turn=t1,
        active_location=w.locations[1], neighbors=[], present_characters=[c1, c2],
        all_participants=[c1, c2, c3], persona_snapshot=persona,
    )
    ctx.world_rec = w
    ctx.updated_world_snapshot = b0.current_world_snapshot.model_copy(deep=True)
    ctx.known_participants = [c1, c2, c3]
    ctx.char_name_map = {c1.id: c1.name, c2.id: c2.name, c3.id: c3.name}
    ctx.prev_states_by_char = dict(b0.character_states)
    ctx.updated_states_by_char = {cid: st.model_copy() for cid, st in b0.character_states.items()}

    # Unmirrored ongoing_partial owned by c1 where c2 attended and c3 stood them up
    partial_appt = AppointmentEntry(
        id="a_unmirrored", scheduled_arrival_at="2084-06-15 10:00", location_id=plaza_id,
        linger_minutes=30, grace_minutes=15, status="ongoing_partial", arrived_at="2084-06-15 10:00",
        started_at="2084-06-15 10:10",
        attended_ids=[f"character:{c2.id}"],
        meeting_with=[
            AppointmentAttendee(kind="character", id=c2.id),
            AppointmentAttendee(kind="character", id=c3.id),
        ],
    )
    process_appointment_outcomes(
        ctx,
        [
            AppointmentOutcome(
                unit_kind="solo", unit_id=c1.id, unit_name=c1.name, owner_char_ids=(c1.id,),
                appointment=partial_appt, outcome="completed", subtype="scheduled_end",
                terminal_at="2084-06-15 10:30", present_owner_char_ids=(c1.id,),
                attended_keys=(f"character:{c2.id}",), no_show_keys=(f"character:{c3.id}",),
            )
        ],
        non_secret_reachable_ids={hub_id, plaza_id},
    )
    # BOTH c1 (owner) and c2 (present attendee) log memories + CARE shifts against c3 (never against themselves)
    for obs_id in (c1.id, c2.id):
        obs_mems = [m for m in ctx.raw_shards_by_char[obs_id] if m.id.startswith("mem_appt_noshow_")]
        assert len(obs_mems) == 1
        assert "Vex" in obs_mems[0].title
        obs_care = ctx.updated_states_by_char[obs_id].care_state
        assert obs_care is not None
        assert obs_care.relations[c3.id].warmth < 0.0
        assert obs_id not in obs_care.relations

    # Hard wall-clock cue end: started_at 10:10 with scheduled 10:00 + 30m linger ends at 10:30, NOT 10:40
    cue = format_active_appointment_cue_line(
        MovementPlan(mode="routine", appointments=[partial_appt]),
        current_location_id=plaza_id,
        world_timestamp="2084-06-15 10:15",
        location_names={plaza_id: "Plaza"},
        non_secret_reachable_location_ids={hub_id, plaza_id},
        character_name_map={c2.id: "Rook", c3.id: "Vex"},
    )
    assert cue is not None
    assert "until 10:30" in cue
    assert "10:40" not in cue
