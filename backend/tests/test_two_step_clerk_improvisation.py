"""Tests for Two-Step Clerk Spatial Improvisation (Mode A hydration, Mode B mismatch disambiguation,
4-case predicate, exact-match coercion, error isolation, prompt presets, and dispatch wiring).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.db.repository import CantinaRepository
from app.engine import phase5_clerk
from app.engine.clerk.heuristics import heuristic_world_post_turn_delta
from app.engine.clerk.pipeline import run_phase5_post_turn_clerk
from app.engine.clerk.spatial_improviser import (
    has_location_name_mismatch,
    has_zero_token_overlap,
)
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.engine.telemetry import active_telemetry_label, active_telemetry_phase
from app.prompts import (
    ALL_PROMPT_KEYS,
    BUILTIN_PRESETS,
    FACTORY_DEFAULT_PROMPTS,
    PROMPT_KEY_CLERK_IMPROVISE_LOCATION,
    PROMPT_KEY_CLERK_POST_TURN,
    PROMPT_KEY_CLERK_PRE_TURN,
    PROMPTS_METADATA,
    validate_prompt_template,
)
from app.routers import campaigns as campaigns_facade
from app.routers.campaign_routes.turn_exec.phase5_dispatch import (
    _attach_improvise_prompt_kwarg,
)
from app.schemas.character import CharacterStateSnapshot, CognitionBlock
from app.schemas.turn import (
    ImprovisedLinkSpec,
    ImprovisedLocationSpec,
    LocationDisambiguationResult,
    MechanicsTrigger,
    PreTurnAnalysis,
    TurnNodeRecord,
    WorldPostTurnDelta,
    WorldStateSnapshot,
    build_primary_world_clerk_json_schema,
)
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft, WorldGlobalRules
from tests.factories import seed_campaign, seed_character, seed_user, seed_world


def _setup_academy_world(repo: CantinaRepository):
    user = seed_user(repo, username="jake", user_id="u_jake")
    world = seed_world(
        repo,
        owner_id=user.id,
        name="Ashworth Academy",
        global_rules=WorldGlobalRules(
            genre="Mystery",
            tone="Atmospheric",
            setting_overview="A fog-bound boarding academy.",
            starting_timestamp="2024-09-02 11:15",
        ),
        locations=[
            LocationNodeDraft(
                key="great_hall",
                name="The Great Hall",
                summary="Vaulted marble hall connecting campus wings.",
                description="Soaring oak pillars and checkered marble.",
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="headmistress",
                name="Headmistress’s Office",
                summary="Imposing office at the end of the hall.",
                description="Dark mahogany desk and tall fog-swept windows.",
            ),
            LocationNodeDraft(
                key="rose_garden",
                name="The Rose Garden",
                summary="Manicured outdoor courtyard.",
                description="Damp stone paths lined with pale roses.",
            ),
            LocationNodeDraft(
                key="bell_tower",
                name="The Bell Tower",
                summary="Narrow tower above the library.",
                description="Wind-swept stone lookout.",
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="great_hall",
                to_key="headmistress",
                direction_label="to the administration wing",
                reverse_direction_label="back to the hall",
                compass_direction="NW",
                reverse_compass_direction="SE",
                distance_meters=30,
            ),
            LocationEdgeDraft(
                from_key="great_hall",
                to_key="rose_garden",
                direction_label="out to the rose garden",
                reverse_direction_label="back into the hall",
                compass_direction="SE",
                reverse_compass_direction="NW",
                distance_meters=120,
            ),
            LocationEdgeDraft(
                from_key="rose_garden",
                to_key="bell_tower",
                direction_label="hidden stair",
                reverse_direction_label="down to garden",
                compass_direction="N",
                reverse_compass_direction="S",
                distance_meters=50,
                is_secret=True,
                is_vertical=True,
            ),
        ],
    )
    char = seed_character(repo, owner_id=user.id, world_id=world.id, name="Zoe Ashworth")
    camp = seed_campaign(repo, owner_id=user.id, world_id=world.id, character_id=char.id)
    by_name = {loc.name: loc for loc in world.locations}
    return user, world, char, camp, by_name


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
    visited_ids: list[str],
    spatial_intent: str = "stay",
    target_hint: str | None = None,
) -> TurnNodeRecord:
    return repo.save_turn_node(
        turn_id=turn_id,
        campaign_id=campaign_id,
        parent_turn_id=parent_turn_id,
        depth_index=depth_index,
        user_message=user_message,
        actor_id=actor_id,
        raw_prose=raw_prose,
        cognition=CognitionBlock(
            recall="Walked through the Great Hall.",
            feeling="Measured and observant.",
            want="Guide the newcomer.",
            plan="Lead them to the requested room.",
        ),
        pre_turn=PreTurnAnalysis(
            user_sentiment="curious",
            subtext_interpretation="Exploring campus.",
            spatial_intent=spatial_intent,  # type: ignore[arg-type]
            target_location_hint=target_hint,
            mechanics_check=MechanicsTrigger(requires_roll=False),
        ),
        world_snapshot=WorldStateSnapshot(
            turn_id=turn_id,
            world_timestamp="2024-09-02 11:18",
            active_location_id=active_location_id,
            campaign_elapsed_minutes=10,
            visited_location_ids=visited_ids,
        ),
        character_state=CharacterStateSnapshot(
            turn_id=turn_id,
            character_id=actor_id,
            current_location_id=active_location_id,
            mood_label="Poised",
            valence=0.1,
            arousal=0.3,
            active_want="Guide the newcomer.",
            active_plan="Lead them forward.",
        ),
        recalled_items=[],
    )


def test_schema_field_order_primary_pruning_and_required_enforcement() -> None:
    """Verify entered_location_name precedes transition_type and Step 1 schema prunes ImprovisedLocationSpec."""
    field_names = list(WorldPostTurnDelta.model_fields.keys())
    assert field_names.index("entered_location_name") < field_names.index("transition_type")

    primary_schema = build_primary_world_clerk_json_schema()
    assert "entered_location_name" in primary_schema["properties"]
    assert "improvised_location" not in primary_schema["properties"]
    assert "improvised_location" not in primary_schema.get("required", [])
    assert "ImprovisedLocationSpec" not in primary_schema.get("$defs", {})
    assert "MajorEventSpec" in primary_schema.get("$defs", {})
    assert "PropClaim" not in primary_schema.get("$defs", {})
    assert "ItemTransferSpec" not in primary_schema.get("$defs", {})
    assert "items_changed" in primary_schema.get("required", [])

    imp_schema = ImprovisedLocationSpec.model_json_schema()
    assert set(imp_schema["required"]) == set(imp_schema["properties"].keys())

    disambig_fields = list(LocationDisambiguationResult.model_fields.keys())
    assert disambig_fields.index("reason") < disambig_fields.index("decision")

    disambig_schema = LocationDisambiguationResult.model_json_schema()
    assert set(disambig_schema["required"]) == set(disambig_schema["properties"].keys())

    for blank_val in ("", "   ", "null", "None", "N/A"):
        assert WorldPostTurnDelta(entered_location_name=blank_val).entered_location_name is None
    long_name = "X" * 210
    sanitized = WorldPostTurnDelta(entered_location_name=f"  {long_name}  ").entered_location_name
    assert sanitized is not None and len(sanitized) == 160


def test_four_case_mismatch_predicate_cases() -> None:
    """Verify unit-code conflict, generic shorthand skip, unrelated generic noun, and distinctive modifier checks."""
    # Case 1: unit/room code conflicts
    assert has_location_name_mismatch("Dorm E-7", "Dorm E-4") is True
    assert has_location_name_mismatch("Room 14C — Student Council Office", "Headmistress’s Office") is True
    assert has_location_name_mismatch("Dorm E4", "Dorm E-4") is False

    # Case 2: one-sided generic shorthand -> skip
    assert has_location_name_mismatch("The Garden", "The Rose Garden") is False
    assert has_location_name_mismatch("The Hall", "The Great Hall") is False
    assert has_location_name_mismatch("The Office", "Headmistress’s Office") is False

    # Case 3: unrelated generic noun -> trigger
    assert has_location_name_mismatch("The Cellar", "The Bar") is True

    # Case 4: distinctive modifiers with shared generic noun & curly apostrophe -> trigger
    assert has_location_name_mismatch("Student Council Office", "Headmistress’s Office") is True
    assert has_location_name_mismatch("Mrs. Hargrove's Study", "Headmistress’s Office") is True
    assert has_location_name_mismatch("Great Hall", "The Great Hall") is False


@pytest.mark.asyncio
async def test_mode_a_hydration_via_facade_monkeypatch_and_travel_clamping(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mode A hydrates ImprovisedLocationSpec on step 2, respects phase5_clerk.llm_client, and creates node."""
    _user, world, char, camp, by_name = _setup_academy_world(empty_repo)
    great_hall = by_name["The Great Hall"]
    root_id = camp.active_leaf_turn_id
    assert root_id is not None

    turn = _make_turn(
        empty_repo,
        turn_id="turn_mode_a",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Let's walk 5 minutes north to the Conservatory Archive.",
        raw_prose="Zoe leads you five minutes down a north gallery into the Conservatory Archive.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
        spatial_intent="explore_new",
        target_hint="Conservatory Archive",
    )

    calls: list[tuple[type[Any], dict[str, Any]]] = []

    class _FakeFacadeClient:
        async def complete_structured(self, messages, schema_cls, **kwargs):
            calls.append((schema_cls, kwargs))
            if schema_cls is WorldPostTurnDelta:
                assert (
                    "Pre-Turn Spatial Intent Hint (non-binding; actual turn prose takes precedence): "
                    "explore_new (target hint: Conservatory Archive)"
                ) in messages[1]["content"]
                assert "improvised_location" not in kwargs["json_schema"]["properties"]
                return WorldPostTurnDelta(
                    elapsed_minutes=2,
                    entered_location_name="Conservatory Archive",
                    transition_type="improvise_new",
                )
            if schema_cls is ImprovisedLocationSpec:
                return ImprovisedLocationSpec(
                    name="Conservatory Archive",
                    summary="Quiet archive of old sheet music.",
                    description="Tall cedar cabinets filled with bound folios.",
                    environmental_tags=["quiet", "cedar"],
                    entry_direction_label="North gallery",
                    return_direction_label="Back to The Great Hall",
                    compass_direction="N",
                    distance_meters=50,
                    is_exterior=False,
                )
            raise AssertionError(f"Unexpected schema {schema_cls}")

    monkeypatch.setattr(phase5_clerk, "llm_client", _FakeFacadeClient())
    neighbors = empty_repo.get_neighbor_locations(world.id, great_hall.id, valid_turn_ids={root_id})
    updated, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=turn,
        active_location=great_hall,
        neighbors=[n for n in neighbors if not n.is_secret],
        present_characters=[],
        dispatch_mode="sequential",
    )

    assert [c[0] for c in calls] == [WorldPostTurnDelta, ImprovisedLocationSpec]
    assert updated.world_snapshot.active_location_id != great_hall.id
    assert updated.post_turn is not None
    assert updated.post_turn.transition_type == "improvise_new"
    assert updated.post_turn.improvised_location is not None
    assert updated.post_turn.improvised_location.name == "Conservatory Archive"
    # 5 minutes walking -> clamped from 50m to 350m and elapsed >= 5 min
    assert updated.post_turn.improvised_location.distance_meters == 350
    assert updated.post_turn.elapsed_minutes == 5


@pytest.mark.asyncio
async def test_mode_a_exact_match_coerces_without_step2_llm_call(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If Step 1 emits improvise_new for an existing active/neighbor/candidate name, coerce with 0 extra calls."""
    _user, world, char, camp, by_name = _setup_academy_world(empty_repo)
    great_hall = by_name["The Great Hall"]
    headmistress = by_name["Headmistress’s Office"]
    rose_garden = by_name["The Rose Garden"]
    bell_tower = by_name["The Bell Tower"]
    root_id = camp.active_leaf_turn_id
    assert root_id is not None

    # 1. Exact match to active location -> stay
    t_active = _make_turn(
        empty_repo,
        turn_id="turn_dup_active",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Look around.",
        raw_prose="You pace across The Great Hall.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
    )
    # 2. Exact match to neighbor -> move_existing
    t_nb = _make_turn(
        empty_repo,
        turn_id="turn_dup_nb",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Step into the rose garden.",
        raw_prose="You walk out into The Rose Garden.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
    )
    # 3. Curly vs ASCII apostrophe exact match to neighbor -> move_existing
    t_curly = _make_turn(
        empty_repo,
        turn_id="turn_dup_curly",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Enter the headmistress's office.",
        raw_prose="You step into the Headmistress's Office.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
    )
    # 4. Exact match to candidate behind unrevealed secret edge -> blocked by stage1_spatial guard
    t_cand_secret = _make_turn(
        empty_repo,
        turn_id="turn_dup_secret",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Head straight to the Bell Tower.",
        raw_prose="You try to slip up to The Bell Tower.",
        active_location_id=rose_garden.id,
        visited_ids=[great_hall.id, rose_garden.id, bell_tower.id],
    )

    for turn_obj, entered_label, start_loc, expected_loc_id, expected_type in (
        (t_active, "The Great Hall", great_hall, great_hall.id, "stay"),
        (t_nb, "Rose Garden", great_hall, rose_garden.id, "move_existing"),
        (t_curly, "Headmistress's Office", great_hall, headmistress.id, "move_existing"),
        (t_cand_secret, "The Bell Tower", rose_garden, rose_garden.id, "stay"),
    ):
        call_count = 0

        async def _mock_step1(_msgs, schema_cls, _label=entered_label, **_kwargs):
            nonlocal call_count
            call_count += 1
            assert schema_cls is WorldPostTurnDelta
            return WorldPostTurnDelta(
                elapsed_minutes=2,
                entered_location_name=_label,
                transition_type="improvise_new",
            )

        monkeypatch.setattr(llm_client, "complete_structured", _mock_step1)
        nbs = empty_repo.get_neighbor_locations(world.id, start_loc.id, valid_turn_ids={root_id})
        res, _ = await run_phase5_post_turn_clerk(
            repo=empty_repo,
            campaign_id=camp.id,
            world_id=world.id,
            character=char,
            completed_turn=turn_obj,
            active_location=start_loc,
            neighbors=[n for n in nbs if not n.is_secret],
            present_characters=[],
            dispatch_mode="sequential",
        )
        assert call_count == 1
        assert res.post_turn is not None
        assert res.post_turn.improvised_location is None
        assert res.world_snapshot.active_location_id == expected_loc_id
        assert res.post_turn.transition_type == expected_type


@pytest.mark.asyncio
async def test_mode_b_vn_scenary_promotion_alias_confirmation_and_null_spec_fallback(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reproduce Adventures in VN Sceneary mismatch promotion, alias confirmation, and null-spec fallback."""
    _user, world, char, camp, by_name = _setup_academy_world(empty_repo)
    great_hall = by_name["The Great Hall"]
    headmistress = by_name["Headmistress’s Office"]
    root_id = camp.active_leaf_turn_id
    assert root_id is not None

    # Case 1: Student Council Office (Room 14C) vs Headmistress's Office -> promoted to improvise_new
    t_council = _make_turn(
        empty_repo,
        turn_id="turn_council",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Maybe you can show me the student's council office.",
        raw_prose=(
            "Zoe leads you through the administrative wing to Room 14C — Student Council Office "
            "and unlocks the door."
        ),
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
        spatial_intent="move_known",
        target_hint="Student Council Office",
    )

    seen_schemas: list[type[Any]] = []

    async def _mock_promote(_msgs, schema_cls, **_kwargs):
        seen_schemas.append(schema_cls)
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=4,
                entered_location_name="Student Council Office (Room 14C)",
                transition_type="move_existing",
                target_location_id=headmistress.id,
            )
        if schema_cls is LocationDisambiguationResult:
            return LocationDisambiguationResult(
                decision="improvise_new",
                reason="Prose entered Room 14C Student Council Office, not Headmistress's Office.",
                improvised_location=ImprovisedLocationSpec(
                    name="Student Council Office (Room 14C)",
                    summary="Student council headquarters in the administrative wing.",
                    description="Spacious fluorescent-lit office with a large oak table.",
                    environmental_tags=["fluorescent", "printer ink"],
                    entry_direction_label="to Room 14C",
                    return_direction_label="back to The Great Hall",
                    compass_direction="NW",
                    distance_meters=35,
                    is_exterior=False,
                ),
            )
        raise AssertionError(schema_cls)

    monkeypatch.setattr(llm_client, "complete_structured", _mock_promote)
    nbs = empty_repo.get_neighbor_locations(world.id, great_hall.id, valid_turn_ids={root_id})
    res_council, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t_council,
        active_location=great_hall,
        neighbors=[n for n in nbs if not n.is_secret],
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert seen_schemas == [WorldPostTurnDelta, LocationDisambiguationResult]
    assert res_council.world_snapshot.active_location_id != headmistress.id
    assert res_council.world_snapshot.active_location_id != great_hall.id
    assert res_council.post_turn is not None
    assert res_council.post_turn.transition_type == "improvise_new"
    assert res_council.post_turn.improvised_location is not None
    assert res_council.post_turn.improvised_location.name == "Student Council Office (Room 14C)"

    # Case 2: Mrs. Hargrove's Study -> confirm_existing preserves Headmistress's Office
    t_alias = _make_turn(
        empty_repo,
        turn_id="turn_alias",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Take me to Mrs. Hargrove's study.",
        raw_prose="Zoe knocks on the heavy door of Mrs. Hargrove's private study.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
    )

    async def _mock_confirm(_msgs, schema_cls, **_kwargs):
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=3,
                entered_location_name="Mrs. Hargrove's Study",
                transition_type="move_existing",
                target_location_id=headmistress.id,
            )
        if schema_cls is LocationDisambiguationResult:
            return LocationDisambiguationResult(
                decision="confirm_existing",
                reason="Mrs. Hargrove is the Headmistress; this refers to Headmistress's Office.",
                improvised_location=None,
            )
        raise AssertionError(schema_cls)

    monkeypatch.setattr(llm_client, "complete_structured", _mock_confirm)
    res_alias, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t_alias,
        active_location=great_hall,
        neighbors=[n for n in nbs if not n.is_secret],
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert res_alias.world_snapshot.active_location_id == headmistress.id
    assert res_alias.post_turn is not None
    assert res_alias.post_turn.transition_type == "move_existing"

    # Case 3: Mode B decision='improvise_new' with improvised_location=None -> deterministic fallback spec
    t_null_spec = _make_turn(
        empty_repo,
        turn_id="turn_null_spec",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Step into the Faculty Lounge.",
        raw_prose="You slip inside the quiet Faculty Lounge.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
    )
    null_calls: list[type[Any]] = []

    async def _mock_null_spec(_msgs, schema_cls, **_kwargs):
        null_calls.append(schema_cls)
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=2,
                entered_location_name="Faculty Lounge",
                transition_type="move_existing",
                target_location_id=headmistress.id,
            )
        if schema_cls is LocationDisambiguationResult:
            return LocationDisambiguationResult(
                decision="improvise_new",
                reason="Distinct lounge room.",
                improvised_location=None,
            )
        raise AssertionError(schema_cls)

    monkeypatch.setattr(llm_client, "complete_structured", _mock_null_spec)
    res_null, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t_null_spec,
        active_location=great_hall,
        neighbors=[n for n in nbs if not n.is_secret],
        present_characters=[],
        dispatch_mode="sequential",
    )
    # Must NOT fire a 3rd LLM call
    assert null_calls == [WorldPostTurnDelta, LocationDisambiguationResult]
    assert res_null.post_turn is not None
    assert res_null.post_turn.transition_type == "improvise_new"
    assert res_null.post_turn.improvised_location is not None
    assert res_null.post_turn.improvised_location.name == "Faculty Lounge"
    assert res_null.world_snapshot.active_location_id not in (great_hall.id, headmistress.id)


@pytest.mark.asyncio
async def test_mode_b_shorthand_skip_wrong_target_snap_and_missing_target_hydration(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test 0-call shorthand skip, snapping wrong target_location_id, and hydrating missing target_location_id."""
    _user, world, char, camp, by_name = _setup_academy_world(empty_repo)
    great_hall = by_name["The Great Hall"]
    headmistress = by_name["Headmistress’s Office"]
    rose_garden = by_name["The Rose Garden"]
    root_id = camp.active_leaf_turn_id
    assert root_id is not None
    nbs = [
        n
        for n in empty_repo.get_neighbor_locations(world.id, great_hall.id, valid_turn_ids={root_id})
        if not n.is_secret
    ]

    # 1. Shorthand "The Garden" -> "The Rose Garden" (0 extra calls)
    t1 = _make_turn(
        empty_repo,
        turn_id="turn_shorthand",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Walk to the garden.",
        raw_prose="You step out into the garden.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
    )
    c1 = 0

    async def _m1(_msgs, schema_cls, **_kw):
        nonlocal c1
        c1 += 1
        assert schema_cls is WorldPostTurnDelta
        return WorldPostTurnDelta(
            elapsed_minutes=3,
            entered_location_name="The Garden",
            transition_type="move_existing",
            target_location_id=rose_garden.id,
        )

    monkeypatch.setattr(llm_client, "complete_structured", _m1)
    r1, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t1,
        active_location=great_hall,
        neighbors=nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert c1 == 1
    assert r1.world_snapshot.active_location_id == rose_garden.id

    # 2. Wrong target_location_id (headmistress) when entered_location_name exact-matches Rose Garden -> snaps with 0 extra calls
    t2 = _make_turn(
        empty_repo,
        turn_id="turn_wrong_id",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Go to the Rose Garden.",
        raw_prose="You walk to The Rose Garden.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
    )
    c2 = 0

    async def _m2(_msgs, schema_cls, **_kw):
        nonlocal c2
        c2 += 1
        assert schema_cls is WorldPostTurnDelta
        return WorldPostTurnDelta(
            elapsed_minutes=3,
            entered_location_name="The Rose Garden",
            transition_type="move_existing",
            target_location_id=headmistress.id,
        )

    monkeypatch.setattr(llm_client, "complete_structured", _m2)
    r2, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t2,
        active_location=great_hall,
        neighbors=nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert c2 == 1
    assert r2.world_snapshot.active_location_id == rose_garden.id

    # 3. Missing/invalid target_location_id + unmapped entered_location_name -> routes straight to Mode A hydration
    t3 = _make_turn(
        empty_repo,
        turn_id="turn_missing_id",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Go to the Boiler Room.",
        raw_prose="You descend into the Boiler Room.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
    )
    seen3: list[type[Any]] = []

    async def _m3(_msgs, schema_cls, **_kw):
        seen3.append(schema_cls)
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=2,
                entered_location_name="Boiler Room",
                transition_type="move_existing",
                target_location_id="loc_nonexistent",
            )
        if schema_cls is ImprovisedLocationSpec:
            return ImprovisedLocationSpec(
                name="Boiler Room",
                summary="Steaming basement mechanical room.",
                description="Copper pipes hiss in the dim cellar.",
                compass_direction="S",
                distance_meters=20,
                is_vertical=True,
            )
        raise AssertionError(schema_cls)

    monkeypatch.setattr(llm_client, "complete_structured", _m3)
    r3, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t3,
        active_location=great_hall,
        neighbors=nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert seen3 == [WorldPostTurnDelta, ImprovisedLocationSpec]
    assert r3.post_turn is not None and r3.post_turn.transition_type == "improvise_new"
    assert r3.post_turn.improvised_location is not None
    assert r3.post_turn.improvised_location.name == "Boiler Room"


@pytest.mark.asyncio
async def test_step2_error_isolation_offline_skip_and_content_filter_propagation(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Mode A fallback, Mode B fallback preserving Step 1 delta, offline Step 2 skip, and safety propagation."""
    _user, world, char, camp, by_name = _setup_academy_world(empty_repo)
    great_hall = by_name["The Great Hall"]
    headmistress = by_name["Headmistress’s Office"]
    root_id = camp.active_leaf_turn_id
    assert root_id is not None
    nbs = [
        n
        for n in empty_repo.get_neighbor_locations(world.id, great_hall.id, valid_turn_ids={root_id})
        if not n.is_secret
    ]

    # 1. Mode A error -> deterministic minimal ImprovisedLocationSpec created cleanly
    t1 = _make_turn(
        empty_repo,
        turn_id="turn_err_a",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Walk 5 minutes into the East Courtyard.",
        raw_prose="You step outside onto the wet stones of the East Courtyard.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
        spatial_intent="explore_new",
    )

    async def _err_mode_a(_msgs, schema_cls, **_kw):
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=5,
                entered_location_name="East Courtyard",
                transition_type="improvise_new",
                notable_event_summary="Stepped out into the foggy East Courtyard.",
            )
        raise RuntimeError("Secondary timeout")

    monkeypatch.setattr(llm_client, "complete_structured", _err_mode_a)
    r1, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t1,
        active_location=great_hall,
        neighbors=nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert r1.post_turn is not None
    assert r1.post_turn.transition_type == "improvise_new"
    assert r1.post_turn.improvised_location is not None
    assert r1.post_turn.improvised_location.name == "East Courtyard"
    assert r1.post_turn.notable_event_summary == "Stepped out into the foggy East Courtyard."
    assert r1.post_turn.elapsed_minutes == 5

    # 2. Mode B error -> preserves Step 1's move_existing and scene flags/clock
    t2 = _make_turn(
        empty_repo,
        turn_id="turn_err_b",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Go to the Student Council Office.",
        raw_prose="You head down the hall.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
    )

    async def _err_mode_b(_msgs, schema_cls, **_kw):
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=6,
                entered_location_name="Student Council Office",
                transition_type="move_existing",
                target_location_id=headmistress.id,
                notable_event_summary="Entered the wing office.",
            )
        raise RuntimeError("Disambiguation timeout")

    monkeypatch.setattr(llm_client, "complete_structured", _err_mode_b)
    r2, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t2,
        active_location=great_hall,
        neighbors=nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert r2.world_snapshot.active_location_id == headmistress.id
    assert r2.post_turn is not None
    assert r2.post_turn.notable_event_summary == "Entered the wing office."
    assert r2.post_turn.elapsed_minutes == 6

    # 3. Step 1 offline fallback -> Step 2 is NOT invoked
    monkeypatch.setattr(settings, "allow_offline_fallback", True)
    t3 = _make_turn(
        empty_repo,
        turn_id="turn_offline_skip",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Enter the Conservatory Annex.",
        raw_prose="You enter the Conservatory Annex.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
        spatial_intent="explore_new",
    )
    step1_only_calls = 0

    async def _step1_fails(_msgs, schema_cls, **_kw):
        nonlocal step1_only_calls
        step1_only_calls += 1
        raise RuntimeError("Primary LLM offline")

    monkeypatch.setattr(llm_client, "complete_structured", _step1_fails)
    r3, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t3,
        active_location=great_hall,
        neighbors=nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert step1_only_calls == 1
    assert r3.post_turn is not None and r3.post_turn.transition_type == "improvise_new"

    # 4. ContentFilterBlockedError in Step 2 must propagate
    t4 = _make_turn(
        empty_repo,
        turn_id="turn_safety",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Go to the Archive.",
        raw_prose="You step into the Archive.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
    )

    async def _safety_step2(_msgs, schema_cls, **_kw):
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=2,
                entered_location_name="Archive",
                transition_type="improvise_new",
            )
        raise ContentFilterBlockedError("safety", provider_type="openai", model="test")

    monkeypatch.setattr(llm_client, "complete_structured", _safety_step2)
    with pytest.raises(ContentFilterBlockedError):
        await run_phase5_post_turn_clerk(
            repo=empty_repo,
            campaign_id=camp.id,
            world_id=world.id,
            character=char,
            completed_turn=t4,
            active_location=great_hall,
            neighbors=nbs,
            present_characters=[],
            dispatch_mode="sequential",
        )


def test_heuristics_and_prompt_presets_and_dispatch_kwarg_guard(
    tmp_path: Path,
) -> None:
    """Verify heuristic entered_location_name, prompt preset exposure/fallback, and phase5_dispatch signature guard."""
    assert PROMPT_KEY_CLERK_IMPROVISE_LOCATION in ALL_PROMPT_KEYS
    assert PROMPT_KEY_CLERK_IMPROVISE_LOCATION in FACTORY_DEFAULT_PROMPTS
    assert any(m["key"] == PROMPT_KEY_CLERK_IMPROVISE_LOCATION for m in PROMPTS_METADATA)
    from app.prompts import SYSTEM_PROMPT_KEYS
    assert PROMPT_KEY_CLERK_IMPROVISE_LOCATION in SYSTEM_PROMPT_KEYS
    for preset in BUILTIN_PRESETS:
        assert PROMPT_KEY_CLERK_IMPROVISE_LOCATION not in preset["prompts"]
    assert validate_prompt_template(
        PROMPT_KEY_CLERK_PRE_TURN, FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_CLERK_PRE_TURN]
    ) == []
    assert validate_prompt_template(
        PROMPT_KEY_CLERK_POST_TURN, FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_CLERK_POST_TURN]
    ) == []

    repo = CantinaRepository(str(tmp_path / "prompts_test.db"))
    repo.init_db()
    user, _w, _c, camp, by_name = _setup_academy_world(repo)
    legacy_preset = repo.create_prompt_preset(
        owner_id=user.id,
        name="Legacy Custom",
        description="Simulates older preset missing new key.",
        prompts={"clerk_episodic_summary_system": "Legacy summary prompt"},
    )
    repo.set_campaign_prompt_preset(camp.id, legacy_preset.id, owner_id=user.id)
    resolved = repo.resolve_effective_prompts(user_id=user.id, campaign_id=camp.id)
    assert (
        resolved[PROMPT_KEY_CLERK_IMPROVISE_LOCATION]
        == FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_CLERK_IMPROVISE_LOCATION]
    )

    # Signature guard on _attach_improvise_prompt_kwarg for narrow monkeypatched runners
    def _narrow_runner(*, repo, campaign_id):
        return None

    def _wide_runner(*, repo, improvise_location_prompt_template=None):
        return None

    kw_narrow: dict[str, Any] = {}
    _attach_improvise_prompt_kwarg(_narrow_runner, kw_narrow, resolved)
    assert "improvise_location_prompt_template" not in kw_narrow

    kw_wide: dict[str, Any] = {}
    _attach_improvise_prompt_kwarg(_wide_runner, kw_wide, resolved)
    assert (
        kw_wide["improvise_location_prompt_template"]
        == FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_CLERK_IMPROVISE_LOCATION]
    )

    # Offline heuristic populates entered_location_name cleanly
    great_hall = by_name["The Great Hall"]
    nbs = repo.get_neighbor_locations(_w.id, great_hall.id, valid_turn_ids={camp.active_leaf_turn_id})  # type: ignore[arg-type]
    pre_move = PreTurnAnalysis(
        user_sentiment="direct",
        subtext_interpretation="Moving",
        spatial_intent="move_known",
        target_location_hint="Rose Garden",
        mechanics_check=MechanicsTrigger(requires_roll=False),
    )
    h_delta = heuristic_world_post_turn_delta(
        user_message="Walk to the Rose Garden.",
        raw_prose="You walk to The Rose Garden.",
        pre_turn=pre_move,
        active_location=great_hall,
        neighbors=nbs,
    )
    assert h_delta.entered_location_name == "The Rose Garden"


def test_retry_phase5_forwards_improvise_location_prompt_template(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify retry-phase5 forwards clerk_improvise_location_system to run_phase5_post_turn_clerk."""
    client, repo, _ = api_env
    headers, user_id, _ = api_user_factory("retry_p5_user", role="admin")
    client.headers.update(headers)

    world = seed_world(
        repo,
        owner_id=user_id,
        name="Retry Campus",
        locations=[
            LocationNodeDraft(
                key="great_hall",
                name="The Great Hall",
                summary="Main hall",
                description="Vaulted hall.",
                is_starting_location=True,
            ),
        ],
    )
    char = seed_character(repo, owner_id=user_id, world_id=world.id, name="Zoe Ashworth")
    camp = seed_campaign(repo, owner_id=user_id, world_id=world.id, character_id=char.id)
    great_hall = world.locations[0]
    root_id = camp.active_leaf_turn_id
    assert root_id is not None

    turn_unfinalized = repo.save_turn_node(
        turn_id="turn_unfin_1",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        user_message="Walk to the Student Council Office.",
        actor_id=char.id,
        raw_prose="Zoe opens Room 14C — Student Council Office.",
        cognition=CognitionBlock(
            recall="Walked", feeling="Calm", want="Show office", plan="Open door"
        ),
        pre_turn=PreTurnAnalysis(
            user_sentiment="curious",
            subtext_interpretation="Exploring",
            spatial_intent="explore_new",
            mechanics_check=MechanicsTrigger(requires_roll=False),
        ),
        world_snapshot=WorldStateSnapshot(
            turn_id="turn_unfin_1",
            world_timestamp="2024-09-02 11:20",
            active_location_id=great_hall.id,
            campaign_elapsed_minutes=12,
            visited_location_ids=[great_hall.id],
        ),
        character_state=CharacterStateSnapshot(
            turn_id="turn_unfin_1",
            character_id=char.id,
            current_location_id=great_hall.id,
            mood_label="Poised",
            valence=0.0,
            arousal=0.2,
            active_want="Show office",
            active_plan="Open door",
        ),
        recalled_items=[],
    )

    captured_kwargs: dict[str, Any] = {}

    async def _capture_runner(**kwargs):
        captured_kwargs.update(kwargs)
        return await run_phase5_post_turn_clerk(**kwargs)

    monkeypatch.setattr(campaigns_facade, "run_phase5_post_turn_clerk", _capture_runner)
    monkeypatch.setattr(settings, "allow_offline_fallback", True)

    async def _fail_llm(*_args, **_kwargs):
        raise RuntimeError("Offline retry test")

    monkeypatch.setattr(llm_client, "complete_structured", _fail_llm)
    resp = client.post(f"/api/campaigns/{camp.id}/turns/{turn_unfinalized.id}/retry-phase5")
    assert resp.status_code == 200
    assert (
        captured_kwargs.get("improvise_location_prompt_template")
        == FACTORY_DEFAULT_PROMPTS[PROMPT_KEY_CLERK_IMPROVISE_LOCATION]
    )



@pytest.mark.asyncio
async def test_mode_b_unvisited_secret_target_blocked_without_hydration(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mode B targeting an unvisited hidden secret room not in neighbors/candidates must NOT hydrate a duplicate."""
    _user, world, char, camp, by_name = _setup_academy_world(empty_repo)
    great_hall = by_name["The Great Hall"]
    rose_garden = by_name["The Rose Garden"]
    bell_tower = by_name["The Bell Tower"]
    root_id = camp.active_leaf_turn_id
    assert root_id is not None

    # Bell Tower is unvisited and reachable only via a secret edge from Rose Garden -> hidden from candidates
    turn = _make_turn(
        empty_repo,
        turn_id="turn_secret_leak_guard",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Slip up to The Bell Tower.",
        raw_prose="You look for a hidden way toward The Bell Tower.",
        active_location_id=rose_garden.id,
        visited_ids=[great_hall.id, rose_garden.id],
    )
    calls = 0

    async def _mock_secret_target(_msgs, schema_cls, **_kw):
        nonlocal calls
        calls += 1
        assert schema_cls is WorldPostTurnDelta
        return WorldPostTurnDelta(
            elapsed_minutes=2,
            entered_location_name="The Bell Tower",
            transition_type="connect_existing",
            target_location_id=bell_tower.id,
        )

    monkeypatch.setattr(llm_client, "complete_structured", _mock_secret_target)
    nbs = [
        n
        for n in empty_repo.get_neighbor_locations(world.id, rose_garden.id, valid_turn_ids={root_id})
        if not n.is_secret
    ]
    res, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=turn,
        active_location=rose_garden,
        neighbors=nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert calls == 1
    assert res.world_snapshot.active_location_id == rose_garden.id
    assert res.post_turn is not None
    assert res.post_turn.improvised_location is None
    world_after = empty_repo.get_world(world.id, valid_turn_ids={root_id, res.id})
    assert sum(1 for loc in world_after.locations if "bell tower" in loc.name.lower()) == 1


@pytest.mark.asyncio
async def test_narrow_complete_structured_signature_compatibility(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stubs accepting only (messages, schema_cls, *, profile=None) without **kwargs must work for Step 1 & Step 2."""
    _user, world, char, camp, by_name = _setup_academy_world(empty_repo)
    great_hall = by_name["The Great Hall"]
    headmistress = by_name["Headmistress’s Office"]
    root_id = camp.active_leaf_turn_id
    assert root_id is not None
    nbs = [
        n
        for n in empty_repo.get_neighbor_locations(world.id, great_hall.id, valid_turn_ids={root_id})
        if not n.is_secret
    ]

    async def _narrow_mode_a(messages, schema_cls, *, profile=None):
        assert profile is not None
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=2,
                entered_location_name="West Study",
                transition_type="improvise_new",
            )
        assert schema_cls is ImprovisedLocationSpec
        return ImprovisedLocationSpec(
            name="West Study",
            summary="Small study.",
            description="Quiet oak study.",
            compass_direction="W",
            distance_meters=25,
        )

    t_a = _make_turn(
        empty_repo,
        turn_id="turn_narrow_a",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Enter the West Study.",
        raw_prose="You open the West Study.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
    )
    monkeypatch.setattr(llm_client, "complete_structured", _narrow_mode_a)
    res_a, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t_a,
        active_location=great_hall,
        neighbors=nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert res_a.post_turn is not None
    assert res_a.post_turn.improvised_location is not None
    assert res_a.post_turn.improvised_location.name == "West Study"

    async def _narrow_mode_b(messages, schema_cls, *, profile=None):
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=3,
                entered_location_name="Student Council Office",
                transition_type="move_existing",
                target_location_id=headmistress.id,
            )
        assert schema_cls is LocationDisambiguationResult
        return LocationDisambiguationResult(
            decision="improvise_new",
            reason="Distinct office.",
            improvised_location=ImprovisedLocationSpec(
                name="Student Council Office",
                summary="Council room.",
                description="Oak table and banners.",
                compass_direction="NW",
                distance_meters=30,
            ),
        )

    t_b = _make_turn(
        empty_repo,
        turn_id="turn_narrow_b",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Visit Student Council Office.",
        raw_prose="Zoe unlocks the Student Council Office.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
    )
    monkeypatch.setattr(llm_client, "complete_structured", _narrow_mode_b)
    res_b, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t_b,
        active_location=great_hall,
        neighbors=nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert res_b.post_turn is not None
    assert res_b.post_turn.transition_type == "improvise_new"
    assert res_b.post_turn.improvised_location is not None
    assert res_b.post_turn.improvised_location.name == "Student Council Office"


@pytest.mark.asyncio
async def test_custom_prompt_telemetry_scope_and_progress_event_hydrated_payload(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify custom improvise_location_prompt_template, telemetry scopes, and hydrated phase4_agent_complete."""
    _user, world, char, camp, by_name = _setup_academy_world(empty_repo)
    great_hall = by_name["The Great Hall"]
    headmistress = by_name["Headmistress’s Office"]
    root_id = camp.active_leaf_turn_id
    assert root_id is not None
    nbs = [
        n
        for n in empty_repo.get_neighbor_locations(world.id, great_hall.id, valid_turn_ids={root_id})
        if not n.is_secret
    ]
    custom_prompt = "CUSTOM IMPROVISE SYSTEM PROMPT FOR TEST"

    for mode_key, expected_label in (
        ("mode_a", "Location Improviser"),
        ("mode_b", "Location Disambiguator"),
    ):
        scopes_seen: list[tuple[str | None, str | None]] = []
        sys_prompts_seen: list[str] = []
        progress_events: list[Any] = []

        async def _capture_progress(ev, _events=progress_events):
            _events.append(ev)

        async def _mock_llm(messages, schema_cls, _mode=mode_key, _scopes=scopes_seen, _prompts=sys_prompts_seen, **_kw):
            _scopes.append((active_telemetry_phase.get(), active_telemetry_label.get()))
            if schema_cls is WorldPostTurnDelta:
                if _mode == "mode_a":
                    return WorldPostTurnDelta(
                        elapsed_minutes=2,
                        entered_location_name="Chapel Loft",
                        transition_type="improvise_new",
                    )
                return WorldPostTurnDelta(
                    elapsed_minutes=3,
                    entered_location_name="Student Council Office",
                    transition_type="move_existing",
                    target_location_id=headmistress.id,
                )
            _prompts.append(messages[0]["content"])
            if schema_cls is ImprovisedLocationSpec:
                return ImprovisedLocationSpec(
                    name="Chapel Loft",
                    summary="Dusty loft.",
                    description="Wooden rafters above the nave.",
                    compass_direction="N",
                    distance_meters=20,
                    is_vertical=True,
                )
            return LocationDisambiguationResult(
                decision="improvise_new",
                reason="Distinct office.",
                improvised_location=ImprovisedLocationSpec(
                    name="Student Council Office",
                    summary="Council room.",
                    description="Fluorescent office.",
                    compass_direction="NW",
                    distance_meters=30,
                ),
            )

        turn = _make_turn(
            empty_repo,
            turn_id=f"turn_tel_{mode_key}",
            campaign_id=camp.id,
            parent_turn_id=root_id,
            depth_index=1,
            actor_id=char.id,
            user_message="Move onward.",
            raw_prose="You enter the next room.",
            active_location_id=great_hall.id,
            visited_ids=[great_hall.id],
        )
        monkeypatch.setattr(llm_client, "complete_structured", _mock_llm)
        await run_phase5_post_turn_clerk(
            repo=empty_repo,
            campaign_id=camp.id,
            world_id=world.id,
            character=char,
            completed_turn=turn,
            active_location=great_hall,
            neighbors=nbs,
            present_characters=[],
            dispatch_mode="sequential",
            improvise_location_prompt_template=custom_prompt,
            on_progress=_capture_progress,
        )
        assert scopes_seen == [
            ("phase5_clerk", "World Clerk"),
            ("phase5_clerk", expected_label),
        ]
        assert sys_prompts_seen == [custom_prompt]
        clerk_complete = next(
            ev
            for ev in progress_events
            if ev.event == "phase4_agent_complete" and ev.agent_key == "clerk"
        )
        assert clerk_complete.world_delta is not None
        assert clerk_complete.world_delta.transition_type == "improvise_new"
        assert clerk_complete.world_delta.improvised_location is not None


@pytest.mark.asyncio
async def test_mode_b_connect_existing_link_target_curly_skip_and_candidate_snapping(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Mode B improvised_link.to_location_id lookup, curly-apostrophe skip, and candidate retrace vs shortcut."""
    _user, world, char, camp, by_name = _setup_academy_world(empty_repo)
    great_hall = by_name["The Great Hall"]
    headmistress = by_name["Headmistress’s Office"]
    rose_garden = by_name["The Rose Garden"]
    root_id = camp.active_leaf_turn_id
    assert root_id is not None

    # 1. Curly-vs-ASCII apostrophe exact match via connect_existing + improvised_link.to_location_id -> 0 extra calls
    t_link_curly = _make_turn(
        empty_repo,
        turn_id="turn_link_curly",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Cut across to Headmistress's Office.",
        raw_prose="You reach Headmistress's Office.",
        active_location_id=rose_garden.id,
        visited_ids=[great_hall.id, headmistress.id, rose_garden.id],
    )
    calls_1 = 0

    async def _m_link_curly(_msgs, schema_cls, **_kw):
        nonlocal calls_1
        calls_1 += 1
        assert schema_cls is WorldPostTurnDelta
        return WorldPostTurnDelta(
            elapsed_minutes=3,
            entered_location_name="Headmistress's Office",
            transition_type="connect_existing",
            target_location_id=None,
            improvised_link=ImprovisedLinkSpec(
                to_location_id=headmistress.id,
                entry_direction_label="Garden path",
                return_direction_label="Back to garden",
                compass_direction="NW",
                distance_meters=140,
            ),
        )

    monkeypatch.setattr(llm_client, "complete_structured", _m_link_curly)
    rg_nbs = [
        n
        for n in empty_repo.get_neighbor_locations(world.id, rose_garden.id, valid_turn_ids={root_id})
        if not n.is_secret
    ]
    r_curly, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t_link_curly,
        active_location=rose_garden,
        neighbors=rg_nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert calls_1 == 1
    assert r_curly.world_snapshot.active_location_id == headmistress.id
    assert r_curly.post_turn is not None and r_curly.post_turn.transition_type == "connect_existing"

    # 2. Candidate retrace snap ("back through" -> move_existing) vs shortcut snap (connect_existing) with 0 extra calls
    t_retrace = _make_turn(
        empty_repo,
        turn_id="turn_cand_retrace",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Walk back through the Great Hall to Headmistress's Office.",
        raw_prose="You retrace your path through the hall into Headmistress's Office.",
        active_location_id=rose_garden.id,
        visited_ids=[great_hall.id, headmistress.id, rose_garden.id],
    )
    calls_2 = 0

    async def _m_retrace(_msgs, schema_cls, **_kw):
        nonlocal calls_2
        calls_2 += 1
        assert schema_cls is WorldPostTurnDelta
        return WorldPostTurnDelta(
            elapsed_minutes=3,
            entered_location_name="Headmistress's Office",
            transition_type="move_existing",
            target_location_id=great_hall.id,
        )

    monkeypatch.setattr(llm_client, "complete_structured", _m_retrace)
    r_ret, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t_retrace,
        active_location=rose_garden,
        neighbors=rg_nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert calls_2 == 1
    assert r_ret.world_snapshot.active_location_id == headmistress.id
    assert r_ret.post_turn is not None
    assert r_ret.post_turn.transition_type == "move_existing"
    assert r_ret.post_turn.traversed_location_ids == [rose_garden.id, great_hall.id, headmistress.id]


def test_zero_token_overlap_predicate() -> None:
    """Verify has_zero_token_overlap distinguishes disjoint place names from shared tokens/stopwords."""
    assert has_zero_token_overlap("Student Council Office", "East Wing Dormitories Entrance") is True
    assert has_zero_token_overlap("The Boiler Room", "The Rose Garden") is True
    assert has_zero_token_overlap("Student Council Office", "Headmistress’s Office") is False
    assert has_zero_token_overlap("Mrs. Hargrove's Office", "Headmistress’s Office") is False
    assert has_zero_token_overlap("   ", "The Great Hall") is False


@pytest.mark.asyncio
async def test_turn39_connect_existing_regression_bypass_prompt_and_reconciliation(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Turn 39 fixes: Mode A bypass on explore_new+zero-overlap, enriched Mode B context, and contradictory output reconciliation."""
    _user, world, char, camp, by_name = _setup_academy_world(empty_repo)
    great_hall = by_name["The Great Hall"]
    headmistress = by_name["Headmistress’s Office"]
    rose_garden = by_name["The Rose Garden"]
    root_id = camp.active_leaf_turn_id
    assert root_id is not None

    # Seed non-adjacent East Wing Dormitories Entrance (2 hops from Headmistress / Rose Garden, or off corridor)
    east_dorms = empty_repo.add_improvised_location(
        world_id=world.id,
        from_location_id=great_hall.id,
        created_at_turn_id=root_id,
        spec=ImprovisedLocationSpec(
            name="East Wing Dormitories Entrance",
            summary="The more expensive dormitory wing.",
            description="Polished oak doors leading into the east student dorms.",
            compass_direction="E",
            distance_meters=250,
        ),
        valid_turn_ids={root_id},
    )
    side_corridor = empty_repo.add_improvised_location(
        world_id=world.id,
        from_location_id=great_hall.id,
        created_at_turn_id=root_id,
        spec=ImprovisedLocationSpec(
            name="Administrative Wing Side Corridor",
            summary="Narrow service corridor housing the Student Council Office.",
            description="Sterile fluorescent hallway.",
            compass_direction="SW",
            distance_meters=15,
        ),
        valid_turn_ids={root_id},
    )
    corridor_nbs = [
        n
        for n in empty_repo.get_neighbor_locations(world.id, side_corridor.id, valid_turn_ids={root_id})
        if not n.is_secret
    ]

    # 1. Direct Mode A bypass: connect_existing to non-adjacent East Wing Dormitories Entrance
    # while spatial_intent == "explore_new" and entered_location_name has zero token overlap -> Mode A directly.
    t_bypass = _make_turn(
        empty_repo,
        turn_id="turn_39_bypass",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Which room is the student council office?",
        raw_prose="Zoe unlocks Room 14B — Student Council Office, overlooking the east courtyard.",
        active_location_id=side_corridor.id,
        visited_ids=[great_hall.id, east_dorms.id, side_corridor.id],
        spatial_intent="explore_new",
        target_hint="Student Council Office",
    )
    seen_bypass: list[type[Any]] = []

    async def _mock_bypass(_msgs, schema_cls, **_kw):
        seen_bypass.append(schema_cls)
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=5,
                entered_location_name="Student Council Office",
                transition_type="connect_existing",
                target_location_id=east_dorms.id,
                improvised_link=ImprovisedLinkSpec(
                    to_location_id=east_dorms.id,
                    entry_direction_label="East Wing Dormitories Entrance",
                    return_direction_label="Student Council Office",
                    compass_direction="E",
                    distance_meters=261,
                ),
            )
        if schema_cls is ImprovisedLocationSpec:
            return ImprovisedLocationSpec(
                name="Student Council Office",
                summary="Well-appointed council office off the side corridor.",
                description="Oak desk overlooking the east courtyard.",
                compass_direction="S",
                distance_meters=15,
                is_exterior=False,
            )
        raise AssertionError(f"Expected Mode A hydration, got {schema_cls}")

    monkeypatch.setattr(llm_client, "complete_structured", _mock_bypass)
    r_bypass, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t_bypass,
        active_location=side_corridor,
        neighbors=corridor_nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert seen_bypass == [WorldPostTurnDelta, ImprovisedLocationSpec]
    assert r_bypass.post_turn is not None
    assert r_bypass.post_turn.entered_location_name == "Student Council Office"
    assert r_bypass.post_turn.transition_type == "improvise_new"
    assert r_bypass.post_turn.improvised_link is None
    assert r_bypass.post_turn.improvised_location is not None
    assert r_bypass.post_turn.improvised_location.name == "Student Council Office"
    assert r_bypass.world_snapshot.active_location_id not in (side_corridor.id, east_dorms.id)

    # 2. Non-explore_new connect_existing mismatch still invokes Mode B with enriched context
    rg_nbs = [
        n
        for n in empty_repo.get_neighbor_locations(world.id, rose_garden.id, valid_turn_ids={root_id})
        if not n.is_secret
    ]
    t_mode_b_ctx = _make_turn(
        empty_repo,
        turn_id="turn_mode_b_ctx",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Cut across to Mrs. Hargrove's study.",
        raw_prose="You slip through a side gate to Mrs. Hargrove's study.",
        active_location_id=rose_garden.id,
        visited_ids=[great_hall.id, headmistress.id, rose_garden.id],
        spatial_intent="move_known",
        target_hint="Headmistress's Office",
    )
    disambig_prompts: list[str] = []

    async def _mock_ctx_confirm(msgs, schema_cls, **_kw):
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=3,
                entered_location_name="Mrs. Hargrove's Study",
                transition_type="connect_existing",
                target_location_id=headmistress.id,
            )
        assert schema_cls is LocationDisambiguationResult
        disambig_prompts.append(msgs[1]["content"])
        return LocationDisambiguationResult(
            reason="Mrs. Hargrove is the Headmistress, so her study is the same office.",
            decision="confirm_existing",
            improvised_location=None,
        )

    monkeypatch.setattr(llm_client, "complete_structured", _mock_ctx_confirm)
    r_ctx, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t_mode_b_ctx,
        active_location=rose_garden,
        neighbors=rg_nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert len(disambig_prompts) == 1
    assert "Pre-Turn Spatial Intent: move_known (target hint: Headmistress's Office)" in disambig_prompts[0]
    assert "Step 1 Proposal: connect_existing" in disambig_prompts[0]
    assert "Candidate Existing Location: Headmistress’s Office" in disambig_prompts[0]
    assert "Selected Existing Location:" not in disambig_prompts[0]
    assert "non-adjacent shortcut" in disambig_prompts[0]
    assert r_ctx.world_snapshot.active_location_id == headmistress.id
    assert r_ctx.post_turn is not None and r_ctx.post_turn.transition_type == "connect_existing"

    # 3. Contradictory Mode B output: decision="confirm_existing" yet populated distinct improvised_location
    t_contra = _make_turn(
        empty_repo,
        turn_id="turn_contra_promote",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Let's step inside that door.",
        raw_prose="Zoe opens Room 14B — Student Council Office.",
        active_location_id=side_corridor.id,
        visited_ids=[great_hall.id, east_dorms.id, side_corridor.id],
        spatial_intent="stay",
    )
    contra_calls: list[type[Any]] = []

    async def _mock_contra(_msgs, schema_cls, **_kw):
        contra_calls.append(schema_cls)
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=4,
                entered_location_name="Student Council Office",
                transition_type="connect_existing",
                target_location_id=east_dorms.id,
            )
        assert schema_cls is LocationDisambiguationResult
        return LocationDisambiguationResult(
            reason="Entered the unmapped Student Council Office off the corridor.",
            decision="confirm_existing",
            improvised_location=ImprovisedLocationSpec(
                name="Student Council Office",
                summary="Council headquarters.",
                description="Spacious office with oak desk.",
                compass_direction="S",
                distance_meters=12,
            ),
        )

    monkeypatch.setattr(llm_client, "complete_structured", _mock_contra)
    r_contra, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t_contra,
        active_location=side_corridor,
        neighbors=corridor_nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert contra_calls == [WorldPostTurnDelta, LocationDisambiguationResult]
    assert r_contra.post_turn is not None
    assert r_contra.post_turn.transition_type == "improvise_new"
    assert r_contra.post_turn.improvised_link is None
    assert r_contra.post_turn.improvised_location is not None
    assert r_contra.post_turn.improvised_location.name == "Student Council Office"
    assert r_contra.world_snapshot.active_location_id not in (side_corridor.id, east_dorms.id)

    # 4. Negative reconciliation case: decision="confirm_existing" + improvised_location echoing existing target name
    gh_nbs = [
        n
        for n in empty_repo.get_neighbor_locations(world.id, great_hall.id, valid_turn_ids={root_id})
        if not n.is_secret
    ]
    t_echo = _make_turn(
        empty_repo,
        turn_id="turn_contra_echo",
        campaign_id=camp.id,
        parent_turn_id=root_id,
        depth_index=1,
        actor_id=char.id,
        user_message="Go to Mrs. Hargrove's study.",
        raw_prose="You enter Mrs. Hargrove's study.",
        active_location_id=great_hall.id,
        visited_ids=[great_hall.id],
        spatial_intent="move_known",
    )

    async def _mock_echo(_msgs, schema_cls, **_kw):
        if schema_cls is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=2,
                entered_location_name="Mrs. Hargrove's Study",
                transition_type="move_existing",
                target_location_id=headmistress.id,
            )
        assert schema_cls is LocationDisambiguationResult
        return LocationDisambiguationResult(
            reason="Same office.",
            decision="confirm_existing",
            improvised_location=ImprovisedLocationSpec(
                name="Headmistress's Office",
                summary="Existing office.",
                description="Dark mahogany desk.",
                compass_direction="NW",
                distance_meters=30,
            ),
        )

    monkeypatch.setattr(llm_client, "complete_structured", _mock_echo)
    r_echo, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=char,
        completed_turn=t_echo,
        active_location=great_hall,
        neighbors=gh_nbs,
        present_characters=[],
        dispatch_mode="sequential",
    )
    assert r_echo.world_snapshot.active_location_id == headmistress.id
    assert r_echo.post_turn is not None
    assert r_echo.post_turn.transition_type == "move_existing"
    assert r_echo.post_turn.improvised_location is None
