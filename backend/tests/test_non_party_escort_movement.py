"""Tests for non-party escort/leading NPC movement reconciliation and location ID-suffix sanitization."""

from __future__ import annotations

from typing import Any

import pytest

from app.db.repository import CantinaRepository
from app.engine import phase5_clerk
from app.engine.char_agent.agent import (
    heuristic_character_agent_delta,
    run_character_post_turn_agent,
)
from app.engine.choices import build_undirected_cognition_schema
from app.engine.clerk.heuristics import heuristic_world_post_turn_delta
from app.engine.clerk.spatial_improviser import build_fallback_improvised_location
from app.engine.clerk.context import ClerkTurnContext
from app.engine.clerk.stage3_inventory_parties import _normalize_world_accompanying_ids
from app.engine.cognition.heuristics import _compute_heuristic_travel_intent
from app.engine.llm_client import llm_client
from app.engine.movement import build_movement_plan
from app.engine.parties import (
    is_character_escorting_in_text,
    is_character_mentioned_word_bounded,
    render_cognition_party_context,
    resolve_character_travel_intent_enum,
    resolve_phase5_spatial_and_parties,
)
from app.schemas.character import CharacterStateSnapshot, CognitionBlock
from app.schemas.party import PartyRecord, RoutineEntry, USER_PARTY_MEMBER_ID
from app.schemas.turn import (
    CharacterAgentDelta,
    ImprovisedLocationSpec,
    MechanicsTrigger,
    PostTurnStateDelta,
    PreTurnAnalysis,
    TurnNodeRecord,
    WorldPostTurnDelta,
    WorldStateSnapshot,
    build_primary_world_clerk_json_schema,
)
from app.schemas.turn.post_turn_world import strip_leaked_location_id_suffix
from app.schemas.world import (
    LocationEdgeDraft,
    LocationNodeDraft,
    NeighborLocationView,
    WorldGlobalRules,
)
from tests.factories import seed_campaign, seed_character, seed_linear_world, seed_user, seed_world


def _setup_garden_world(repo: CantinaRepository):
    user = seed_user(repo, username="jake", user_id="u_jake")
    world = seed_world(
        repo,
        owner_id=user.id,
        name="Ashworth Academy",
        global_rules=WorldGlobalRules(
            genre="Mystery",
            tone="Atmospheric",
            setting_overview="A fog-bound boarding academy.",
            starting_timestamp="2024-09-02 12:30",
        ),
        locations=[
            LocationNodeDraft(
                key="rose_garden",
                name="The Rose Garden",
                summary="Manicured outdoor garden.",
                description="Damp stone paths lined with pale roses.",
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="refectory",
                name="The Refectory",
                summary="Academy dining hall.",
                description="Long oak tables and tall arched windows.",
            ),
            LocationNodeDraft(
                key="dorm",
                name="Dorm E-1",
                summary="Zoe's dorm room.",
                description="Neat desk and tall window.",
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="rose_garden",
                to_key="refectory",
                direction_label="north path",
                reverse_direction_label="to garden",
                compass_direction="N",
                reverse_compass_direction="S",
                distance_meters=140,
            ),
            LocationEdgeDraft(
                from_key="refectory",
                to_key="dorm",
                direction_label="upstairs",
                reverse_direction_label="downstairs",
                compass_direction="E",
                reverse_compass_direction="W",
                distance_meters=140,
            ),
        ],
    )
    by_name = {loc.name: loc for loc in world.locations}
    zoe = seed_character(repo, owner_id=user.id, world_id=world.id, name="Zoe Ashworth")
    return user, world, zoe, by_name


def _make_turn(
    repo: CantinaRepository,
    *,
    turn_id: str,
    campaign_id: str,
    parent_turn_id: str,
    depth_index: int,
    actor_id: str,
    user_message: str,
    raw_prose: str,
    active_location_id: str,
    char_states: dict[str, CharacterStateSnapshot],
    parties: list[PartyRecord] | None = None,
    cognitions: dict[str, CognitionBlock] | None = None,
    spatial_intent: str = "move_known",
    target_hint: str | None = None,
    world_timestamp: str = "2024-09-02 13:31",
) -> TurnNodeRecord:
    states_list = list(char_states.values())
    primary = states_list[0]
    extras = states_list[1:]
    cognition = (
        cognitions.get(actor_id, CognitionBlock(skipped=True))
        if cognitions is not None
        else CognitionBlock(skipped=True)
    )
    return repo.save_turn_node(
        turn_id=turn_id,
        campaign_id=campaign_id,
        parent_turn_id=parent_turn_id,
        depth_index=depth_index,
        user_message=user_message,
        actor_id=actor_id,
        raw_prose=raw_prose,
        cognition=cognition,
        cognitions=cognitions or {},
        pre_turn=PreTurnAnalysis(
            user_sentiment="curious",
            subtext_interpretation="Following Zoe.",
            spatial_intent=spatial_intent,  # type: ignore[arg-type]
            target_location_hint=target_hint,
            active_speaker_id=actor_id,
            speaker_order=[] if actor_id == "__narrator__" else [actor_id],
            mechanics_check=MechanicsTrigger(requires_roll=False),
        ),
        world_snapshot=WorldStateSnapshot(
            turn_id=turn_id,
            world_timestamp=world_timestamp,
            active_location_id=active_location_id,
            campaign_elapsed_minutes=61,
            visited_location_ids=[active_location_id],
            parties=parties or [],
        ),
        character_state=primary,
        extra_character_states=extras,
        recalled_items=[],
    )


@pytest.mark.asyncio
async def test_turn52_world_clerk_accompanying_alone_with_improvised_location_and_routine(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Turn 52 worst-case: Phase 3=default & CharAgent=stay_here, World Clerk accompanying moves Zoe + reroutes routine."""
    user, world, zoe, by_name = _setup_garden_world(empty_repo)
    rose_garden = by_name["The Rose Garden"]
    dorm = by_name["Dorm E-1"]
    camp = seed_campaign(
        empty_repo,
        owner_id=user.id,
        world_id=world.id,
        character_id=zoe.id,
        character_ids=[zoe.id],
    )
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    root = b0.active_branch_turns[-1]

    routine_plan = build_movement_plan(
        mode="routine",
        current_location_id=rose_garden.id,
        routine_entries=[
            RoutineEntry(target_time="12:30", location_id=rose_garden.id, label="Rose Garden"),
            RoutineEntry(target_time="22:00", location_id=dorm.id, label="Sleep"),
        ],
        edges=world.edges,
        valid_location_ids={loc.id for loc in world.locations},
        player_location_id=rose_garden.id,
        world_timestamp="2024-09-02 13:31",
    )

    zoe_state = b0.character_states[zoe.id].model_copy(
        update={
            "turn_id": "t52",
            "current_location_id": rose_garden.id,
            "movement_plan": routine_plan,
        }
    )
    turn = _make_turn(
        empty_repo,
        turn_id="t52",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        actor_id=zoe.id,
        user_message="I follow Zoe towards the chapel, listening with interest",
        raw_prose="Zoe leads the way through the hedge gap into a narrow rose corridor.",
        active_location_id=rose_garden.id,
        char_states={zoe.id: zoe_state},
        cognitions={
            zoe.id: CognitionBlock(
                feeling="Warm",
                want="Lead Jake toward the chapel",
                plan="Walk him through the hedge corridor.",
                travel_intent="default",
            )
        },
        spatial_intent="move_known",
        target_hint="The Chapel",
    )

    seen_world_prompt = ""

    async def mock_complete(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        nonlocal seen_world_prompt
        if response_model is WorldPostTurnDelta:
            seen_world_prompt = messages[-1]["content"]
            return WorldPostTurnDelta(
                elapsed_minutes=10,
                entered_location_name="Rose Garden — Northern Hedge Corridor (id='loc_fake123')",
                transition_type="improvise_new",
                accompanying_character_ids=[zoe.id],
                notable_event_summary="Zoe Ashworth led Jake into the northern hedge corridor.",
            )
        if response_model is ImprovisedLocationSpec:
            return ImprovisedLocationSpec(
                name="Rose Garden — Northern Hedge Corridor (id='loc_fake123')",
                summary="A misty hedgerow corridor.",
                description="Rosebushes press inward toward a northern clearing.",
                environmental_tags=["misty"],
                entry_direction_label="Northern hedge gap",
                return_direction_label="Back to The Rose Garden",
                compass_direction="N",
                distance_meters=700,
            )
        if response_model is CharacterAgentDelta:
            return CharacterAgentDelta(
                mood_label="Measured curiosity",
                location_transition="stay_here",
                physical_stance="standing",
                physical_context="at the Rose Garden fork",
            )
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", mock_complete)
    await phase5_clerk.run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=zoe,
        completed_turn=turn,
        active_location=rose_garden,
        neighbors=b0.neighbor_locations,
        present_characters=[zoe],
        all_participants=[zoe],
    )

    assert f"{zoe.name} (id='{zoe.id}')" in seen_world_prompt
    b1 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    assert b1.active_location.id != rose_garden.id
    assert b1.active_location.name == "Rose Garden — Northern Hedge Corridor"
    assert b1.character_states[zoe.id].current_location_id == b1.active_location.id
    zoe_plan = b1.character_states[zoe.id].movement_plan
    assert zoe_plan is not None
    assert zoe_plan.status == "paused_on_scene"
    assert zoe_plan.waypoints[0] == b1.active_location.id

    leaf = b1.active_branch_turns[-1]
    assert leaf.post_turn is not None
    assert leaf.post_turn.character_deltas[zoe.id].location_transition == "follow_player"
    assert leaf.post_turn.party_event_delta is not None
    assert leaf.post_turn.party_event_delta.followed_player_ids == [zoe.id]
    assert leaf.post_turn.party_event_delta.stayed_behind_ids == []


@pytest.mark.asyncio
async def test_character_agent_follow_alone_and_heuristic_connect_stay(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CharacterAgentDelta=follow_player recovers movement even when World Clerk returns accompanying_character_ids=[]."""
    user, world, zoe, by_name = _setup_garden_world(empty_repo)
    rose_garden = by_name["The Rose Garden"]
    refectory = by_name["The Refectory"]
    camp = seed_campaign(
        empty_repo,
        owner_id=user.id,
        world_id=world.id,
        character_id=zoe.id,
        character_ids=[zoe.id],
    )
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    root = b0.active_branch_turns[-1]
    zoe_st = b0.character_states[zoe.id].model_copy(update={"turn_id": "t_char_only"})
    turn = _make_turn(
        empty_repo,
        turn_id="t_char_only",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        actor_id=zoe.id,
        user_message="Lead me to the refectory, Zoe.",
        raw_prose="Zoe walks ahead of you into the Refectory.",
        active_location_id=rose_garden.id,
        char_states={zoe.id: zoe_st},
        cognitions={zoe.id: CognitionBlock(feeling="Helpful", want="Guide", plan="Walk.", travel_intent="default")},
    )

    async def mock_llm(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=3,
                transition_type="move_existing",
                target_location_id=refectory.id,
                accompanying_character_ids=[],
            )
        if response_model is CharacterAgentDelta:
            return CharacterAgentDelta(mood_label="Helpful", location_transition="follow_player")
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", mock_llm)
    await phase5_clerk.run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=zoe,
        completed_turn=turn,
        active_location=rose_garden,
        neighbors=b0.neighbor_locations,
        present_characters=[zoe],
        all_participants=[zoe],
    )
    b1 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    assert b1.character_states[zoe.id].current_location_id == refectory.id

    # Heuristic fallback handles connect_existing and stay turns with escort cues
    d_conn = heuristic_character_agent_delta(
        character=zoe,
        prev_state=zoe_st,
        completed_turn=turn.model_copy(
            update={"pre_turn": PreTurnAnalysis(spatial_intent="connect_existing")}
        ),
        active_location=rose_garden,
        neighbors=b0.neighbor_locations,
        present_characters=[zoe],
    )
    assert d_conn.location_transition == "follow_player"

    d_stay = heuristic_character_agent_delta(
        character=zoe,
        prev_state=zoe_st,
        completed_turn=turn.model_copy(
            update={"pre_turn": PreTurnAnalysis(spatial_intent="stay")}
        ),
        active_location=rose_garden,
        neighbors=b0.neighbor_locations,
        present_characters=[zoe],
    )
    assert d_stay.location_transition == "follow_player"

    d_stay_empty_nb = heuristic_character_agent_delta(
        character=zoe,
        prev_state=zoe_st,
        completed_turn=turn.model_copy(
            update={"pre_turn": PreTurnAnalysis(spatial_intent="stay")}
        ),
        active_location=rose_garden,
        neighbors=[],
        present_characters=[zoe],
    )
    assert d_stay_empty_nb.location_transition == "follow_player"


@pytest.mark.asyncio
async def test_name_normalization_ambiguous_first_name_and_bystander_short_name_guard(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify accompanying name/ID normalization, duplicate first-name guard, and 2-char bystander isolation."""
    user, world, zoe_a, by_name = _setup_garden_world(empty_repo)
    rose_garden = by_name["The Rose Garden"]
    refectory = by_name["The Refectory"]
    zoe_b = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Zoe Reed")
    li = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Li")
    offsite = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Viktor")

    camp = empty_repo.create_campaign(
        name="Norm Test",
        owner_id=user.id,
        world_id=world.id,
        character_id=zoe_a.id,
        character_ids=[zoe_a.id, zoe_b.id, li.id, offsite.id],
        character_locations={
            zoe_a.id: rose_garden.id,
            zoe_b.id: rose_garden.id,
            li.id: rose_garden.id,
            offsite.id: refectory.id,
        },
    )
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    root = b0.active_branch_turns[-1]

    # Case 1: Ambiguous "Zoe" is ignored; "Zoe Ashworth" matches zoe_a; "Li" is NOT engaged by "listening"!
    turn1 = _make_turn(
        empty_repo,
        turn_id="t_norm_1",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        actor_id=zoe_a.id,
        user_message="I follow Zoe Ashworth towards the refectory, listening carefully.",
        raw_prose="Zoe Ashworth leads you north to the refectory while listening to the wind.",
        active_location_id=rose_garden.id,
        char_states={
            cid: b0.character_states[cid].model_copy(update={"turn_id": "t_norm_1"})
            for cid in (zoe_a.id, zoe_b.id, li.id, offsite.id)
        },
    )

    async def mock_norm(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=3,
                transition_type="move_existing",
                target_location_id=refectory.id,
                accompanying_character_ids=["Zoe Ashworth", "Zoe", "user", offsite.id, li.id],
            )
        if response_model is CharacterAgentDelta:
            prompt = messages[-1]["content"]
            if f"- Name: {li.name} (id='{li.id}')" in prompt:
                # Even if Character Agent hallucinates follow_player for silent bystander Li, prose_engaged blocks it
                return CharacterAgentDelta(mood_label="Quiet", location_transition="follow_player")
            return CharacterAgentDelta(mood_label="Calm", location_transition="stay_here")
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", mock_norm)
    await phase5_clerk.run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=zoe_a,
        completed_turn=turn1,
        active_location=rose_garden,
        neighbors=b0.neighbor_locations,
        present_characters=[zoe_a, zoe_b, li],
        all_participants=[zoe_a, zoe_b, li, offsite],
    )
    b1 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    assert b1.character_states[zoe_a.id].current_location_id == refectory.id
    assert b1.character_states[zoe_b.id].current_location_id == rose_garden.id
    assert b1.character_states[li.id].current_location_id == rose_garden.id

    assert is_character_mentioned_word_bounded("Li", "listening quietly") is False
    assert is_character_mentioned_word_bounded("Li", "Li nods quietly") is True

    norm_copied = _normalize_world_accompanying_ids(
        [f"Zoe Ashworth (id='{zoe_a.id}')", "Zoe Ashworth (id='char_fake')", "Zoe"],
        [zoe_a, zoe_b, li],
    )
    assert norm_copied == {zoe_a.id}


def test_suppression_vetoes_and_npc_party_leader_follower_rules() -> None:
    """stay_behind and restrained/incapacitated veto both World Clerk & Character Agent; NPC party leader drags eligible followers."""
    # 1. stay_behind + restrained + incapacitated veto
    res_parties, end_locs, delta = resolve_phase5_spatial_and_parties(
        prior_parties=[],
        start_location_id="a",
        new_player_location_id="b",
        all_character_locations={"c_stay": "a", "c_rest": "a", "c_incap": "a", "c_ok": "a"},
        cognitions={
            "c_stay": CognitionBlock(feeling="Firm", travel_intent="stay_behind"),
            "c_ok": CognitionBlock(feeling="Ready", travel_intent="default"),
        },
        char_deltas={
            "c_stay": CharacterAgentDelta(mood_label="Firm", location_transition="follow_player"),
            "c_rest": CharacterAgentDelta(
                mood_label="Bound", location_transition="follow_player", physical_stance="restrained"
            ),
            "c_incap": CharacterAgentDelta(
                mood_label="Out", location_transition="follow_player", physical_stance="incapacitated"
            ),
            "c_ok": CharacterAgentDelta(mood_label="Moving", location_transition="stay_here"),
        },
        valid_neighbor_ids={"b"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t_veto",
        world_accompanying_char_ids={"c_stay", "c_rest", "c_incap", "c_ok"},
        prose_engaged_char_ids={"c_stay", "c_rest", "c_incap", "c_ok"},
    )
    assert end_locs == {"c_stay": "a", "c_rest": "a", "c_incap": "a", "c_ok": "b"}
    assert delta is not None
    assert delta.followed_player_ids == ["c_ok"]
    assert set(delta.stayed_behind_ids) == {"c_stay", "c_rest", "c_incap"}
    assert res_parties == []

    # 2. NPC-party leader moves via World Clerk -> brings non-stay_behind follower
    npc_p = PartyRecord(id="p_npc", name="Duo", member_ids=["lead", "fol"], leader_id="lead", location_id="a")
    parties_out, locs_out, _ = resolve_phase5_spatial_and_parties(
        prior_parties=[npc_p],
        start_location_id="a",
        new_player_location_id="b",
        all_character_locations={"lead": "a", "fol": "a"},
        cognitions={},
        char_deltas={},
        valid_neighbor_ids={"b"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t_npc_lead",
        world_accompanying_char_ids={"lead"},
        prose_engaged_char_ids={"lead"},
    )
    assert locs_out == {"lead": "b", "fol": "b"}
    assert len(parties_out) == 1 and parties_out[0].location_id == "b"

    # 3. NPC-party individual follower moves via prose recovery -> splits cleanly from stationary leader
    parties_split, locs_split, _ = resolve_phase5_spatial_and_parties(
        prior_parties=[npc_p],
        start_location_id="a",
        new_player_location_id="b",
        all_character_locations={"lead": "a", "fol": "a"},
        cognitions={},
        char_deltas={"fol": CharacterAgentDelta(mood_label="Eager", location_transition="follow_player")},
        valid_neighbor_ids={"b"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t_npc_fol",
        prose_engaged_char_ids={"fol"},
    )
    assert locs_split == {"lead": "a", "fol": "b"}
    assert parties_split == []

    # 4. Stay turn (player_moved=False) ignores world_accompanying_char_ids and follow_player
    _, locs_stay_turn, _ = resolve_phase5_spatial_and_parties(
        prior_parties=[],
        start_location_id="a",
        new_player_location_id="a",
        all_character_locations={"c_esc": "a"},
        cognitions={},
        char_deltas={"c_esc": CharacterAgentDelta(mood_label="Warm", location_transition="follow_player")},
        valid_neighbor_ids={"b"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t_stay_turn",
        world_accompanying_char_ids={"c_esc"},
        prose_engaged_char_ids={"c_esc"},
    )
    assert locs_stay_turn == {"c_esc": "a"}

    # 5. Player-party stay_behind vetoes movement even if world/char deltas say follow
    u_party = PartyRecord(id="p_user", name="Your Party", member_ids=[USER_PARTY_MEMBER_ID, "c_p"], leader_id=USER_PARTY_MEMBER_ID, location_id="a")
    _, locs_p_stay, delta_p_stay = resolve_phase5_spatial_and_parties(
        prior_parties=[u_party],
        start_location_id="a",
        new_player_location_id="b",
        all_character_locations={"c_p": "a"},
        cognitions={"c_p": CognitionBlock(feeling="Firm", travel_intent="stay_behind")},
        char_deltas={"c_p": CharacterAgentDelta(mood_label="Firm", location_transition="follow_player")},
        valid_neighbor_ids={"b"},
        is_narrator_turn=False,
        party_action=None,
        turn_id="t_p_stay",
        world_accompanying_char_ids={"c_p"},
        prose_engaged_char_ids={"c_p"},
    )
    assert locs_p_stay == {"c_p": "a"}
    assert delta_p_stay is not None and delta_p_stay.stayed_behind_ids == ["c_p"]


@pytest.mark.asyncio
async def test_spatial_intent_stay_unexpected_travel_recovery(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When Phase 1 predicts spatial_intent='stay' yet Phase 4 & World Clerk move, engaged escort still moves."""
    user, world, zoe, by_name = _setup_garden_world(empty_repo)
    rose_garden = by_name["The Rose Garden"]
    refectory = by_name["The Refectory"]
    camp = seed_campaign(
        empty_repo,
        owner_id=user.id,
        world_id=world.id,
        character_id=zoe.id,
        character_ids=[zoe.id],
    )
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    root = b0.active_branch_turns[-1]
    zoe_st = b0.character_states[zoe.id].model_copy(update={"turn_id": "t_stay_move"})
    turn = _make_turn(
        empty_repo,
        turn_id="t_stay_move",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        actor_id=zoe.id,
        user_message="Let's go see Zoe.",
        raw_prose="Zoe leads you into the Refectory.",
        active_location_id=rose_garden.id,
        char_states={zoe.id: zoe_st},
        spatial_intent="stay",
    )

    async def mock_llm(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=4,
                transition_type="move_existing",
                target_location_id=refectory.id,
                accompanying_character_ids=[zoe.id],
            )
        if response_model is CharacterAgentDelta:
            return CharacterAgentDelta(mood_label="Warm", location_transition="follow_player")
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", mock_llm)
    await phase5_clerk.run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=zoe,
        completed_turn=turn,
        active_location=rose_garden,
        neighbors=b0.neighbor_locations,
        present_characters=[zoe],
        all_participants=[zoe],
    )
    b1 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    assert b1.active_location.id == refectory.id
    assert b1.character_states[zoe.id].current_location_id == refectory.id


@pytest.mark.asyncio
async def test_narrator_turn_escort_support_routine_reroute_and_parity(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Narrator turns honor accompanying_character_ids (rerouting routines & guarding bystanders) while preserving [] parity."""
    user, world, zoe, by_name = _setup_garden_world(empty_repo)
    rose_garden = by_name["The Rose Garden"]
    refectory = by_name["The Refectory"]
    dorm = by_name["Dorm E-1"]
    nyx = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Nyx")
    kira = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Kira")

    camp = empty_repo.create_campaign(
        name="Narrator Escort",
        owner_id=user.id,
        world_id=world.id,
        character_id=zoe.id,
        character_ids=[zoe.id, nyx.id, kira.id],
        start_in_party_character_ids=[kira.id],
    )
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    root = b0.active_branch_turns[-1]

    zoe_plan = build_movement_plan(
        mode="routine",
        current_location_id=rose_garden.id,
        routine_entries=[
            RoutineEntry(target_time="12:30", location_id=rose_garden.id, label="Garden"),
            RoutineEntry(target_time="22:00", location_id=dorm.id, label="Sleep"),
        ],
        edges=world.edges,
        valid_location_ids={loc.id for loc in world.locations},
        player_location_id=rose_garden.id,
        world_timestamp="2024-09-02 13:31",
    )
    zoe_st = b0.character_states[zoe.id].model_copy(
        update={"turn_id": "t_narr_escort", "movement_plan": zoe_plan}
    )
    nyx_st = b0.character_states[nyx.id].model_copy(update={"turn_id": "t_narr_escort"})
    kira_st = b0.character_states[kira.id].model_copy(update={"turn_id": "t_narr_escort"})

    t_narr = _make_turn(
        empty_repo,
        turn_id="t_narr_escort",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        actor_id="__narrator__",
        user_message="[Zoe Ashworth leads Jake and Kira to the Refectory]",
        raw_prose="Zoe Ashworth guides you and Kira into the Refectory.",
        active_location_id=rose_garden.id,
        char_states={zoe.id: zoe_st, nyx.id: nyx_st, kira.id: kira_st},
        parties=b0.current_world_snapshot.parties,
    )

    async def mock_narr(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=3,
                transition_type="move_existing",
                target_location_id=refectory.id,
                accompanying_character_ids=[zoe.id, nyx.id],
            )
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", mock_narr)
    await phase5_clerk.run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=zoe,
        completed_turn=t_narr,
        active_location=rose_garden,
        neighbors=b0.neighbor_locations,
        present_characters=[zoe, nyx, kira],
        all_participants=[zoe, nyx, kira],
    )
    b1 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    assert b1.active_location.id == refectory.id
    assert b1.character_states[kira.id].current_location_id == refectory.id
    assert b1.character_states[zoe.id].current_location_id == refectory.id
    assert b1.character_states[nyx.id].current_location_id == rose_garden.id  # unmentioned bystander blocked!
    assert b1.character_states[zoe.id].movement_plan is not None
    assert b1.character_states[zoe.id].movement_plan.status == "paused_on_scene"
    assert b1.character_states[zoe.id].movement_plan.waypoints[0] == refectory.id

    # Pure resolver Narrator parity: [] accompanying -> returns None PartyEventDelta and leaves non-party behind
    player_party = PartyRecord(id="p_u", name="Your Party", member_ids=[USER_PARTY_MEMBER_ID, kira.id], leader_id=USER_PARTY_MEMBER_ID, location_id=rose_garden.id)
    npc_party = PartyRecord(id="p_npc", name="Escorts", member_ids=[zoe.id, nyx.id], leader_id=zoe.id, location_id=rose_garden.id)
    _, locs_empty, delta_empty = resolve_phase5_spatial_and_parties(
        prior_parties=[player_party],
        start_location_id=rose_garden.id,
        new_player_location_id=refectory.id,
        all_character_locations={kira.id: rose_garden.id, nyx.id: rose_garden.id},
        cognitions={},
        char_deltas={},
        valid_neighbor_ids={refectory.id},
        is_narrator_turn=True,
        party_action=None,
        turn_id="t_parity",
    )
    assert delta_empty is None
    assert locs_empty == {kira.id: refectory.id, nyx.id: rose_garden.id}

    # Pure resolver Narrator NPC-party restrained follower veto
    _, locs_restr, delta_restr = resolve_phase5_spatial_and_parties(
        prior_parties=[npc_party],
        start_location_id=rose_garden.id,
        new_player_location_id=refectory.id,
        all_character_locations={zoe.id: rose_garden.id, nyx.id: rose_garden.id},
        cognitions={},
        char_deltas={},
        valid_neighbor_ids={refectory.id},
        is_narrator_turn=True,
        party_action=None,
        turn_id="t_restr",
        prev_physical_stances={nyx.id: "restrained"},
        world_accompanying_char_ids={zoe.id},
        prose_engaged_char_ids={zoe.id},
    )
    assert locs_restr == {zoe.id: refectory.id, nyx.id: rose_garden.id}
    assert delta_restr is not None and delta_restr.followed_player_ids == [zoe.id]

    # Pure resolver Narrator NPC-party leader moves eligible follower AND reroutes party movement_plan
    npc_party_with_plan = npc_party.model_copy(update={"movement_plan": zoe_plan})
    parties_npc_narr, locs_npc_narr, delta_npc_narr = resolve_phase5_spatial_and_parties(
        prior_parties=[npc_party_with_plan],
        start_location_id=rose_garden.id,
        new_player_location_id=refectory.id,
        all_character_locations={zoe.id: rose_garden.id, nyx.id: rose_garden.id},
        cognitions={},
        char_deltas={},
        valid_neighbor_ids={refectory.id},
        edges=world.edges,
        valid_location_ids={loc.id for loc in world.locations},
        world_timestamp="2024-09-02 13:35",
        is_narrator_turn=True,
        party_action=None,
        turn_id="t_narr_npc_plan",
        world_accompanying_char_ids={zoe.id},
        prose_engaged_char_ids={zoe.id},
    )
    assert locs_npc_narr == {zoe.id: refectory.id, nyx.id: refectory.id}
    assert delta_npc_narr is not None and delta_npc_narr.followed_player_ids == [zoe.id, nyx.id]
    assert len(parties_npc_narr) == 1 and parties_npc_narr[0].location_id == refectory.id
    assert parties_npc_narr[0].movement_plan is not None
    assert parties_npc_narr[0].movement_plan.status == "paused_on_scene"
    assert parties_npc_narr[0].movement_plan.waypoints[0] == refectory.id

    # Live run_character_post_turn_agent prompt framing even on spatial_intent='stay'
    seen_char_prompt = ""

    async def mock_char_prompt(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        nonlocal seen_char_prompt
        seen_char_prompt = messages[-1]["content"]
        return CharacterAgentDelta(mood_label="Warm", location_transition="follow_player")

    monkeypatch.setattr(llm_client, "complete_structured", mock_char_prompt)
    t_prompt_check = _make_turn(
        empty_repo,
        turn_id="t_char_prompt",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        actor_id=zoe.id,
        user_message="Follow her.",
        raw_prose="Zoe leads you inside.",
        active_location_id=rose_garden.id,
        char_states={zoe.id: zoe_st.model_copy(update={"turn_id": "t_char_prompt"})},
        cognitions={zoe.id: CognitionBlock(feeling="Ready", want="Guide", plan="Lead.", travel_intent="follow_player")},
        spatial_intent="stay",
    )
    await run_character_post_turn_agent(
        character=zoe,
        prev_state=zoe_st,
        completed_turn=t_prompt_check,
        active_location=rose_garden,
        neighbors=b0.neighbor_locations,
        present_characters=[zoe],
        all_participants=[zoe],
        active_shards=[],
    )
    assert "(pre-prose hint; Narrative Prose takes precedence)" in seen_char_prompt
    assert "(pre-turn hint; judge actual movement from Narrative Prose)" in seen_char_prompt


def test_phase3_leading_framing_coercion_and_heuristics(empty_repo: CantinaRepository) -> None:
    """Verify Phase 3 prompts, schema descriptions, synonym coercion, and leading heuristics."""
    user = seed_user(empty_repo)
    world, locs = seed_linear_world(empty_repo, owner_id=user.id)
    zoe = seed_character(empty_repo, owner_id=user.id, world_id=world.id, name="Zoe Ashworth")

    enum_vals = resolve_character_travel_intent_enum(zoe.id, [], locs[0].id, player_moving=True)
    assert enum_vals == ["default", "follow_player"]
    pp_party = PartyRecord(id="p_pp", name="Yours", member_ids=[USER_PARTY_MEMBER_ID, zoe.id], leader_id=USER_PARTY_MEMBER_ID, location_id=locs[0].id)
    assert resolve_character_travel_intent_enum(zoe.id, [pp_party], locs[0].id, player_moving=True) == ["default", "stay_behind"]

    schema = build_undirected_cognition_schema(travel_intent_enum=enum_vals, include_party_invite=False)
    desc = schema["properties"]["travel_intent"]["description"].lower()
    assert "lead" in desc and "guide" in desc and "escort" in desc

    guidance = render_cognition_party_context(
        character_id=zoe.id,
        character_name=zoe.name,
        active_parties=[],
        active_location_id=locs[0].id,
        pre_turn=PreTurnAnalysis(spatial_intent="move_known", target_location_hint="Chapel"),
        character_name_map={zoe.id: zoe.name},
        persona_name="Jake",
    )
    assert "lead, guide, or escort" in guidance.lower()

    assert CognitionBlock(travel_intent="leading_player").travel_intent == "follow_player"  # type: ignore[arg-type]
    assert CognitionBlock(travel_intent="escort").travel_intent == "follow_player"  # type: ignore[arg-type]
    assert CharacterAgentDelta(location_transition="guiding").location_transition == "follow_player"  # type: ignore[arg-type]
    assert CharacterAgentDelta(location_transition="escorting").location_transition == "follow_player"  # type: ignore[arg-type]

    assert (
        _compute_heuristic_travel_intent(
            user_message="I follow Zoe towards the chapel.",
            character=zoe,
            allowed_enum=["default", "follow_player"],
        )
        == "follow_player"
    )
    assert (
        _compute_heuristic_travel_intent(
            user_message="Lead the way, Zoe.",
            character=zoe,
            allowed_enum=["default", "follow_player"],
        )
        == "follow_player"
    )
    assert is_character_escorting_in_text("Zoe Ashworth", "I follow Zoe.", "Zoe leads you north.") is True
    assert is_character_escorting_in_text(
        "Zoe Ashworth",
        "I follow Zoe.",
        "Zoe Ashworth led Jake through the Rose Garden's northern hedge corridor toward the chapel.",
    ) is True
    assert is_character_escorting_in_text("Zoe Ashworth", "", "Zoe leads the student council.") is False
    assert is_character_escorting_in_text("Zoe Ashworth", "", "Zoe follows the news closely.") is False
    assert is_character_escorting_in_text("Zoe Ashworth", "After Zoe spoke, I walked out alone.", "You leave alone.") is False
    assert is_character_escorting_in_text("Zoe Ashworth", "", "Behind Zoe stood a locked door.") is False
    assert is_character_escorting_in_text("Zoe Ashworth", "I look after Zoe before leaving.", "You walk out alone.") is False
    assert is_character_escorting_in_text(
        "Zoe Ashworth",
        "Lead the way, Zoe.",
        "Zoe shakes her head and stays behind while you leave alone.",
    ) is False

    nb_view = NeighborLocationView(
        edge_id="e_lin",
        destination=locs[1],
        direction_label="north",
        distance_meters=50,
    )
    w_heur = heuristic_world_post_turn_delta(
        user_message=f"I follow Zoe towards {locs[1].name}.",
        raw_prose=f"Zoe Ashworth leads you into {locs[1].name}.",
        pre_turn=PreTurnAnalysis(spatial_intent="move_known", target_location_hint=locs[1].name),
        active_location=locs[0],
        neighbors=[nb_view],
        present_characters=[zoe],
    )
    assert w_heur.transition_type == "move_existing"
    assert w_heur.accompanying_character_ids == [zoe.id]

    w_stay = heuristic_world_post_turn_delta(
        user_message="Tell me about the council.",
        raw_prose="Zoe leads the student council meeting inside the hall.",
        pre_turn=PreTurnAnalysis(spatial_intent="stay"),
        active_location=locs[0],
        neighbors=[nb_view],
        present_characters=[zoe],
    )
    assert w_stay.transition_type == "stay"
    assert w_stay.accompanying_character_ids == []

    primary_schema = build_primary_world_clerk_json_schema()
    prop_keys = list(primary_schema.get("properties", {}).keys())
    assert "accompanying_character_ids" in primary_schema.get("required", [])
    assert (
        prop_keys.index("entered_location_name")
        < prop_keys.index("transition_type")
        < prop_keys.index("accompanying_character_ids")
        < prop_keys.index("notable_event_summary")
    )
    assert "accompanying_character_ids" not in PostTurnStateDelta.model_fields


def test_location_id_suffix_stripping_truncation_order_and_schema_required(
    empty_repo: CantinaRepository,
) -> None:
    """Strip leaked (id='...') suffixes cleanly before [:160] truncation, handle ID-only fallbacks, and enforce schema required."""
    assert (
        strip_leaked_location_id_suffix("Rose Garden — Northern Hedge Corridor (id='loc_4178d3f21e')")
        == "Rose Garden — Northern Hedge Corridor"
    )
    assert strip_leaked_location_id_suffix('Chapel [id="loc_abc"]') == "Chapel"
    assert strip_leaked_location_id_suffix("Student Council Office (Room 14C)") == "Student Council Office (Room 14C)"
    assert strip_leaked_location_id_suffix("(id='loc_123')") == ""

    long_base = "A" * 158
    wd_long = WorldPostTurnDelta(entered_location_name=f"{long_base} (id='loc_4178d3f21e')")
    assert wd_long.entered_location_name == long_base
    assert WorldPostTurnDelta(entered_location_name="(id='loc_123')").entered_location_name is None
    assert (
        ImprovisedLocationSpec(
            name="(id='loc_123')", summary="S", description="D"
        ).name
        == "Uncharted Annex"
    )
    assert (
        WorldPostTurnDelta(accompanying_character_ids="char_1, 'char_2', none, char_1").accompanying_character_ids
        == ["char_1", "char_2"]
    )

    primary_schema = build_primary_world_clerk_json_schema()
    assert "accompanying_character_ids" in primary_schema.get("required", [])

    user, world, zoe, by_name = _setup_garden_world(empty_repo)
    rose_garden = by_name["The Rose Garden"]
    camp = seed_campaign(empty_repo, owner_id=user.id, world_id=world.id, character_id=zoe.id)
    b0 = empty_repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    root = b0.active_branch_turns[-1]
    turn = _make_turn(
        empty_repo,
        turn_id="t_fb",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        actor_id=zoe.id,
        user_message="Let's go.",
        raw_prose="We enter the annex.",
        active_location_id=rose_garden.id,
        char_states={zoe.id: b0.character_states[zoe.id].model_copy(update={"turn_id": "t_fb"})},
        target_hint="Garden Shed (id='loc_999')",
    )
    ctx = ClerkTurnContext(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=zoe,
        completed_turn=turn,
        active_location=rose_garden,
        neighbors=[],
    )
    fb_spec = build_fallback_improvised_location(ctx, entered_name=None)
    assert fb_spec.name == "Garden Shed"
    assert "(id=" not in fb_spec.description
    assert "(id=" not in fb_spec.entry_direction_label
