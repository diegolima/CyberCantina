"""Comprehensive tests for Phase 5 post-turn tracked item transfers, handouts, and room drops."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from app.config import settings
from app.db.repository import CantinaRepository
from app.db.repos.turns import resolve_effective_location_props
from app.engine.char_agent.inventory import (
    apply_character_inventory_delta,
    collect_relinquished_item_instances,
    detect_inventory_disputes,
    enforce_permanent_item_locks,
)
from app.engine.character_agent import heuristic_character_agent_delta
from app.engine.clerk.heuristics import heuristic_world_post_turn_delta
from app.engine.llm_client import llm_client
from app.engine.phase5_clerk import run_phase5_post_turn_clerk
from app.schemas.character import (
    CharacterStateSnapshot,
    CognitionBlock,
    ItemInstance,
)
from app.schemas.persona import PersonaCreatePayload, PersonaItemInstance
from app.schemas.turn import (
    CharacterAgentDelta,
    DiceRollResult,
    InventoryClerkDelta,
    InventoryOperationSpec,
    ItemTransferSpec,
    PostTurnStateDelta,
    PreTurnAnalysis,
    PropClaim,
    TurnNodeRecord,
    WorldPostTurnDelta,
    WorldStateSnapshot,
    build_local_character_agent_json_schema,
    build_primary_world_clerk_json_schema,
    build_remote_character_agent_json_schema,
)
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft, WorldGlobalRules
from tests.factories import seed_character, seed_user, seed_world


def _setup_college_scene(
    repo: CantinaRepository,
    *,
    with_persona: bool = True,
    with_second_npc: bool = False,
):
    owner = seed_user(repo, username=f"owner_{uuid.uuid4().hex[:6]}")
    world = seed_world(
        repo,
        owner_id=owner.id,
        name="St. Jude's College",
        global_rules=WorldGlobalRules(
            genre="Dark Academia",
            tone="Grounded",
            setting_overview="An ivy-clad residential college.",
            tech_or_magic_rules="Modern realistic.",
            starting_timestamp="2026-09-01 09:00",
        ),
        locations=[
            LocationNodeDraft(
                key="hall",
                name="Great Hall",
                summary="Oak-paneled hall.",
                description="Tall leaded windows and a long oak table.",
                environmental_tags=["oak table"],
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="west",
                name="Western Wing",
                summary="Faculty corridor.",
                description="Quiet stone corridor.",
                environmental_tags=["corridor"],
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="hall",
                to_key="west",
                direction_label="West Archway",
                reverse_direction_label="Great Hall",
                compass_direction="W",
                reverse_compass_direction="E",
                distance_meters=35,
            )
        ],
    )
    hall = next(loc for loc in world.locations if loc.name == "Great Hall")
    west = next(loc for loc in world.locations if loc.name == "Western Wing")

    veronika = seed_character(
        repo,
        owner_id=owner.id,
        world_id=world.id,
        name="Veronika",
        equipped=[
            ItemInstance(
                id="item_glasses",
                name="Horn-rimmed glasses",
                note="Reading glasses.",
                flags=["permanent"],
            ),
            ItemInstance(
                id="item_shawl",
                name="Woolen Shawl",
                note="Warm charcoal shawl.",
                flags=[],
            ),
        ],
        inventory=[
            ItemInstance(
                id="item_office_key",
                name="Brass office keys",
                note="Keys to Dean's office.",
                flags=["permanent"],
            ),
            ItemInstance(
                id="tpl_inv_apt01",
                name="Keys to Staff Apartment 01",
                note="Keys to a vacant staff apartment in the western wing.",
                flags=[],
            ),
            ItemInstance(
                id="tpl_inv_dorme1",
                name="Keys to Dorm E-1",
                note="Keys to female dorm E-1.",
                flags=[],
            ),
            ItemInstance(
                id="tpl_inv_dormn1",
                name="Keys to Dorm N-1",
                note="Keys to male dorm N-1.",
                flags=[],
            ),
            ItemInstance(
                id="item_tea_flask",
                name="Spiced Tea Flask",
                note="Steaming herbal tea.",
                flags=[],
            ),
        ],
    )
    extra_chars = []
    if with_second_npc:
        claire = seed_character(
            repo,
            owner_id=owner.id,
            world_id=world.id,
            name="Claire",
            inventory=[
                ItemInstance(
                    id="item_notebook",
                    name="Leather Notebook",
                    note="Marked with annotations.",
                    flags=[],
                )
            ],
        )
        extra_chars.append(claire)

    persona = None
    if with_persona:
        persona = repo.create_persona(
            PersonaCreatePayload(
                name="Jake",
                tagline="IT Instructor",
                inventory=[
                    PersonaItemInstance(
                        id="p_badge",
                        name="Staff ID Badge",
                        note="Temporary visitor pass.",
                        flags=[],
                        is_secret=False,
                        trigger_keywords=["staff id badge"],
                    ),
                    PersonaItemInstance(
                        id="p_laptop",
                        name="Work Laptop",
                        note="Encrypted college laptop.",
                        flags=["permanent"],
                        is_secret=False,
                        trigger_keywords=["work laptop"],
                    ),
                ],
            ),
            owner_id=owner.id,
        )

    camp = repo.create_campaign(
        name="Chronicles of St. Jude's College",
        world_id=world.id,
        character_id=veronika.id,
        persona_id=persona.id if persona else None,
        owner_id=owner.id,
        character_ids=[veronika.id, *[c.id for c in extra_chars]],
    )
    bundle = repo.get_campaign_state_bundle(camp.id)
    root_turn = bundle.active_branch_turns[0]
    return owner, world, hall, west, veronika, extra_chars, persona, camp, root_turn


def _make_turn(
    repo: CantinaRepository,
    *,
    campaign_id: str,
    parent_turn: TurnNodeRecord,
    depth: int,
    actor_id: str,
    user_message: str,
    raw_prose: str,
    location_id: str,
    present_chars: list[Any],
    pre_turn: PreTurnAnalysis | None = None,
) -> TurnNodeRecord:
    turn_id = f"turn_{uuid.uuid4().hex[:8]}"
    parent_states = parent_turn.character_states or {}
    snap = WorldStateSnapshot(
        turn_id=turn_id,
        world_timestamp=parent_turn.world_snapshot.world_timestamp,
        campaign_elapsed_minutes=parent_turn.world_snapshot.campaign_elapsed_minutes,
        active_location_id=location_id,
        scene_flags=list(parent_turn.world_snapshot.scene_flags),
        visited_location_ids=list(parent_turn.world_snapshot.visited_location_ids),
        claimed_prop_ids=list(parent_turn.world_snapshot.claimed_prop_ids),
        spawned_props=list(parent_turn.world_snapshot.spawned_props),
    )
    char_states = {
        ch.id: (
            parent_states[ch.id].model_copy(update={"turn_id": turn_id})
            if ch.id in parent_states
            else CharacterStateSnapshot(
                turn_id=turn_id,
                character_id=ch.id,
                current_location_id=location_id,
                mood_label="Composed",
                active_want="Maintain order",
                active_plan="Observe the hall",
                equipped=list(ch.equipped),
                inventory=list(ch.inventory),
            )
        )
        for ch in present_chars
    }
    primary_state = char_states.get(actor_id)
    extra_states = [st for cid, st in char_states.items() if cid != actor_id]
    return repo.save_turn_node(
        turn_id=turn_id,
        campaign_id=campaign_id,
        parent_turn_id=parent_turn.id,
        depth_index=depth,
        user_message=user_message,
        actor_id=actor_id,
        raw_prose=raw_prose,
        cognition=CognitionBlock(feeling="Calm", want="Proceed", plan="Respond"),
        pre_turn=pre_turn or PreTurnAnalysis(spatial_intent="stay"),
        world_snapshot=snap,
        character_state=primary_state,
        extra_character_states=extra_states,
        recalled_items=[],
    )


def test_schema_required_keys_and_remote_exclusion() -> None:
    primary_schema = build_primary_world_clerk_json_schema()
    assert "items_changed" in primary_schema["required"]
    assert "item_transfers" not in primary_schema["properties"]
    assert "claimed_props" not in primary_schema["properties"]

    inv_schema = InventoryClerkDelta.model_json_schema()
    op_spec = inv_schema["$defs"]["InventoryOperationSpec"]
    assert "op" in op_spec["required"]
    assert "holder_id" in op_spec["required"]

    char_schema = CharacterAgentDelta.model_json_schema()
    assert "items_consumed" in char_schema["required"]

    local_schema = build_local_character_agent_json_schema()
    for omitted in ("items_equipped", "items_unequipped", "items_obtained", "items_removed", "items_consumed"):
        assert omitted not in local_schema["properties"]
        assert omitted not in local_schema["required"]

    remote_schema = build_remote_character_agent_json_schema()
    assert "items_consumed" not in remote_schema["properties"]
    assert "items_consumed" not in remote_schema["required"]


def test_enforce_permanent_locks_and_consumed_isolation() -> None:
    perm_item = ItemInstance(id="it_perm", name="College Seal", flags=["permanent"])
    flask = ItemInstance(id="it_flask", name="Tea Flask", flags=[])
    ch = type("Ch", (), {"id": "c1", "name": "Veronika"})()
    other = type("Ch", (), {"id": "c2", "name": "Claire"})()
    prev_states = {
        "c1": CharacterStateSnapshot(
            turn_id="t0",
            character_id="c1",
            current_location_id="loc1",
            mood_label="Calm",
            active_want="Hold key",
            active_plan="Wait",
            inventory=[perm_item, flask],
        ),
        "c2": CharacterStateSnapshot(
            turn_id="t0",
            character_id="c2",
            current_location_id="loc1",
            mood_label="Calm",
            active_want="Watch",
            active_plan="Listen",
            inventory=[],
        ),
    }
    deltas = {
        "c1": CharacterAgentDelta(
            mood_label="Calm",
            items_consumed=["College Seal", "Tea Flask"],
        ),
        "c2": CharacterAgentDelta(
            mood_label="Curious",
            items_obtained=["Tea Flask"],
        ),
    }
    notes = enforce_permanent_item_locks(
        scene_characters=[ch, other],  # type: ignore[list-item]
        prev_states_by_char=prev_states,
        character_deltas=deltas,
    )
    assert any("College Seal" in n for n in notes)
    assert deltas["c1"].items_consumed == ["Tea Flask"]

    # Consumed items never enter donor_pool and still trigger dispute if another NPC tries to claim them
    assert collect_relinquished_item_instances(
        scene_characters=[ch, other],  # type: ignore[list-item]
        prev_states_by_char=prev_states,
        character_deltas=deltas,
    ) == []
    disputes = detect_inventory_disputes(
        scene_characters=[ch, other],  # type: ignore[list-item]
        prev_states_by_char=prev_states,
        character_deltas=deltas,
    )
    assert len(disputes) == 1 and disputes[0].display_name == "Tea Flask"

    eq, inv = apply_character_inventory_delta(
        existing_equipped=[],
        existing_inventory=[perm_item, flask],
        delta=deltas["c1"],
    )
    assert eq == []
    assert [it.id for it in inv] == ["it_perm"]


@pytest.mark.asyncio
async def test_npc_to_player_offer_handoff_and_cross_turn_return_skipping_arrival(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, world, hall, _, veronika, _, persona, camp, root_turn = _setup_college_scene(empty_repo)
    player_state_0 = empty_repo.get_campaign_persona_turn_state(root_turn.id)
    assert persona is not None

    # Turn 1: Uncontested offer transfers Keys to Staff Apartment 01 to player immediately
    turn1 = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=veronika.id,
        user_message="Have I been assigned an apartment already?",
        raw_prose='Veronika withdraws a small brass key and holds it out toward you. "Staff Apartment 01."',
        location_id=hall.id,
        present_chars=[veronika],
    )
    captured_prompts: list[str] = []

    async def llm_offer(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=2, items_changed=True)
        if response_model is InventoryClerkDelta:
            captured_prompts.append(messages[1]["content"])
            return InventoryClerkDelta(
                operations=[
                    InventoryOperationSpec(
                        op="transfer",
                        from_holder_id=veronika.id,
                        to_holder_id="player",
                        item_id="tpl_inv_apt01",
                    )
                ]
            )
        if response_model is CharacterAgentDelta:
            return CharacterAgentDelta(mood_label="Composed")
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", llm_offer)
    updated_t1, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=veronika,
        completed_turn=turn1,
        active_location=hall,
        neighbors=empty_repo.get_neighbor_locations(world.id, hall.id),
        present_characters=[veronika],
        persona_snapshot=persona,
        current_player_state=player_state_0,
    )
    assert "tpl_inv_apt01" in captured_prompts[0]
    assert "item_office_key" in captured_prompts[0]
    assert "[permanent]" in captured_prompts[0]
    assert updated_t1.post_turn is not None
    assert len(updated_t1.post_turn.item_transfers) == 1
    assert updated_t1.post_turn.item_transfers[0].item_name == "Keys to Staff Apartment 01"
    assert updated_t1.post_turn.item_transfers[0].from_holder_id == veronika.id
    assert updated_t1.post_turn.item_transfers[0].to_holder_id == "player"

    t1_npc_inv = {it.id for it in updated_t1.character_states[veronika.id].inventory}
    assert "tpl_inv_apt01" not in t1_npc_inv
    t1_player = empty_repo.get_campaign_persona_turn_state(updated_t1.id)
    assert t1_player is not None
    apt_key = next(it for it in t1_player.inventory if it.id == "tpl_inv_apt01")
    assert apt_key.note == "Keys to a vacant staff apartment in the western wing."
    assert apt_key.is_secret is False

    # Insert a synthetic __arrival__ turn after Turn 1, then Turn 2 returning the key
    arrival_turn = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=updated_t1,
        depth=2,
        actor_id="__arrival__",
        user_message="",
        raw_prose="Someone enters the hall.",
        location_id=hall.id,
        present_chars=[veronika],
    )
    turn2 = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=arrival_turn,
        depth=3,
        actor_id=veronika.id,
        user_message="Actually, I already have quarters—I push the key back across the desk.",
        raw_prose="Veronika inclines her head and slips the key back into her pocket.",
        location_id=hall.id,
        present_chars=[veronika],
    )
    captured_t2_prompts: list[str] = []

    async def llm_return(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=True)
        if response_model is InventoryClerkDelta:
            captured_t2_prompts.append(messages[1]["content"])
            return InventoryClerkDelta(
                operations=[
                    InventoryOperationSpec(
                        op="transfer",
                        from_holder_id="player",
                        to_holder_id=veronika.id,
                        item_id="tpl_inv_apt01",
                    )
                ]
            )
        if response_model is CharacterAgentDelta:
            return CharacterAgentDelta(mood_label="Composed")
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", llm_return)
    updated_t2, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=veronika,
        completed_turn=turn2,
        active_location=hall,
        neighbors=empty_repo.get_neighbor_locations(world.id, hall.id),
        present_characters=[veronika],
        persona_snapshot=persona,
        current_player_state=t1_player,
    )
    # Previous turn disambiguation skipped __arrival__ and included Turn 1's context
    assert "<previous_turn_context>" in captured_t2_prompts[0]
    assert "Staff Apartment 01" in captured_t2_prompts[0]
    assert "Someone enters the hall" not in captured_t2_prompts[0]
    # Returned to Veronika's inventory without duplicate arbitration
    assert updated_t2.post_turn is not None
    assert updated_t2.post_turn.arbitration_rulings == []
    assert "tpl_inv_apt01" in {it.id for it in updated_t2.character_states[veronika.id].inventory}
    t2_player = empty_repo.get_campaign_persona_turn_state(updated_t2.id)
    assert t2_player is not None
    assert "tpl_inv_apt01" not in {it.id for it in t2_player.inventory}


@pytest.mark.asyncio
async def test_npc_to_npc_transfer_strips_parallel_deltas_and_avoids_arbitration(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, world, hall, _, veronika, extra, persona, camp, root_turn = _setup_college_scene(
        empty_repo, with_second_npc=True
    )
    claire = extra[0]
    turn1 = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=veronika.id,
        user_message="Pass Claire the woolen shawl.",
        raw_prose="Veronika takes off her woolen shawl and drapes it over Claire's shoulders.",
        location_id=hall.id,
        present_chars=[veronika, claire],
    )

    async def llm_npc_to_npc(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=1,
                item_transfers=[
                    ItemTransferSpec(
                        item_id="item_shawl",
                        from_holder_id=veronika.id,
                        to_holder_id=claire.id,
                    )
                ],
            )
        if response_model is CharacterAgentDelta:
            if "Veronika" in messages[0]["content"]:
                # Intentionally omit items_removed to verify Clerk authority skips unrelinquished dispute
                return CharacterAgentDelta(mood_label="Generous")
            return CharacterAgentDelta(mood_label="Grateful", items_obtained=["Woolen Shawl"])
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", llm_npc_to_npc)
    updated, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=veronika,
        completed_turn=turn1,
        active_location=hall,
        neighbors=empty_repo.get_neighbor_locations(world.id, hall.id),
        present_characters=[veronika, claire],
        persona_snapshot=persona,
        current_player_state=empty_repo.get_campaign_persona_turn_state(root_turn.id),
    )
    assert updated.post_turn is not None
    assert updated.post_turn.arbitration_rulings == []
    assert "item_shawl" not in {
        it.id for it in updated.character_states[veronika.id].equipped
    }
    claire_inv = {it.id: it for it in updated.character_states[claire.id].inventory}
    assert "item_shawl" in claire_inv
    assert claire_inv["item_shawl"].note == "Warm charcoal shawl."


@pytest.mark.asyncio
async def test_solo_player_drop_unclaimed_npc_drop_consumed_and_redrop_collision(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, world, hall, west, veronika, _, persona, camp, root_turn = _setup_college_scene(empty_repo)
    player_state_0 = empty_repo.get_campaign_persona_turn_state(root_turn.id)

    # 1. Solo turn: player -> "location" drop spawns visible prop at resolved destination
    solo_turn = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id="__solo__",
        user_message="I walk into the Western Wing and set my Staff ID Badge on a bench.",
        raw_prose="You step through the west archway and leave your Staff ID Badge on the stone bench.",
        location_id=hall.id,
        present_chars=[],
        pre_turn=PreTurnAnalysis(spatial_intent="move_known", target_location_hint=west.id),
    )

    async def llm_solo_drop(_messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        assert response_model is WorldPostTurnDelta
        return WorldPostTurnDelta(
            elapsed_minutes=2,
            transition_type="move_existing",
            target_location_id=west.id,
            item_transfers=[
                ItemTransferSpec(
                    item_id="p_badge",
                    from_holder_id="player",
                    to_holder_id="location",
                )
            ],
        )

    monkeypatch.setattr(llm_client, "complete_structured", llm_solo_drop)
    updated_solo, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=None,
        completed_turn=solo_turn,
        active_location=hall,
        neighbors=empty_repo.get_neighbor_locations(world.id, hall.id),
        present_characters=[],
        persona_snapshot=persona,
        current_player_state=player_state_0,
    )
    assert updated_solo.post_turn is not None
    assert len(updated_solo.post_turn.item_transfers) == 1
    assert updated_solo.post_turn.item_transfers[0].to_holder_name == "Western Wing"
    spawned_prop_id = updated_solo.post_turn.item_transfers[0].spawned_prop_id
    assert spawned_prop_id is not None and spawned_prop_id != "p_badge"
    assert len(updated_solo.post_turn.dropped_item_props) == 1
    assert updated_solo.post_turn.dropped_item_props[0].location_id == west.id

    west_props = resolve_effective_location_props(west, updated_solo.world_snapshot)
    assert any(p.id == spawned_prop_id and p.name == "Staff ID Badge" for p in west_props)
    p_after_drop = empty_repo.get_campaign_persona_turn_state(updated_solo.id)
    assert p_after_drop is not None
    assert "p_badge" not in {it.id for it in p_after_drop.inventory}

    # 2. Claim that spawned prop back, then re-drop it on the next turn (must NOT collide with claimed_prop_ids!)
    claim_turn = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=updated_solo,
        depth=2,
        actor_id="__solo__",
        user_message="I pick the Staff ID Badge back up.",
        raw_prose="You scoop the Staff ID Badge off the bench.",
        location_id=west.id,
        present_chars=[],
    )

    async def llm_claim(_messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        return WorldPostTurnDelta(
            elapsed_minutes=1,
            claimed_props=[PropClaim(prop_id=spawned_prop_id, holder_id="player")],
        )

    monkeypatch.setattr(llm_client, "complete_structured", llm_claim)
    updated_claim, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=None,
        completed_turn=claim_turn,
        active_location=west,
        neighbors=empty_repo.get_neighbor_locations(world.id, west.id),
        present_characters=[],
        persona_snapshot=persona,
        current_player_state=p_after_drop,
    )
    assert spawned_prop_id in updated_claim.world_snapshot.claimed_prop_ids
    p_after_claim = empty_repo.get_campaign_persona_turn_state(updated_claim.id)
    assert p_after_claim is not None
    reclaimed = next(it for it in p_after_claim.inventory if it.id == spawned_prop_id)

    redrop_turn = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=updated_claim,
        depth=3,
        actor_id="__solo__",
        user_message="I drop the Staff ID Badge again.",
        raw_prose="You drop the Staff ID Badge onto the floor.",
        location_id=west.id,
        present_chars=[],
    )

    async def llm_redrop(_messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        return WorldPostTurnDelta(
            elapsed_minutes=1,
            item_transfers=[
                ItemTransferSpec(
                    item_id=reclaimed.id,
                    from_holder_id="player",
                    to_holder_id="location",
                )
            ],
        )

    monkeypatch.setattr(llm_client, "complete_structured", llm_redrop)
    updated_redrop, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=None,
        completed_turn=redrop_turn,
        active_location=west,
        neighbors=empty_repo.get_neighbor_locations(world.id, west.id),
        present_characters=[],
        persona_snapshot=persona,
        current_player_state=p_after_claim,
    )
    assert updated_redrop.post_turn is not None
    redrop_prop_id = updated_redrop.post_turn.item_transfers[0].spawned_prop_id
    assert redrop_prop_id is not None and redrop_prop_id != spawned_prop_id
    assert any(
        p.id == redrop_prop_id
        for p in resolve_effective_location_props(west, updated_redrop.world_snapshot)
    )

    # 3. Unclaimed NPC items_removed spawns prop, while items_consumed does NOT
    npc_drop_turn = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=veronika.id,
        user_message="What do you do with your shawl and tea?",
        raw_prose="Veronika drains her spiced tea flask empty and leaves her woolen shawl on the chair.",
        location_id=hall.id,
        present_chars=[veronika],
    )

    async def llm_npc_drop_consume(_messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=2, items_changed=True)
        if response_model is InventoryClerkDelta:
            return InventoryClerkDelta(
                operations=[
                    InventoryOperationSpec(op="drop", holder_id=veronika.id, item_id="item_shawl"),
                    InventoryOperationSpec(op="consume", holder_id=veronika.id, item_id="item_tea_flask"),
                ]
            )
        return CharacterAgentDelta(mood_label="Calm")

    monkeypatch.setattr(llm_client, "complete_structured", llm_npc_drop_consume)
    updated_npc_drop, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=veronika,
        completed_turn=npc_drop_turn,
        active_location=hall,
        neighbors=empty_repo.get_neighbor_locations(world.id, hall.id),
        present_characters=[veronika],
        persona_snapshot=persona,
        current_player_state=player_state_0,
    )
    assert updated_npc_drop.post_turn is not None
    assert "Woolen Shawl" in updated_npc_drop.post_turn.inventory_removed
    assert "Spiced Tea Flask" in updated_npc_drop.post_turn.inventory_removed
    dropped_names = [d.item_name for d in updated_npc_drop.post_turn.dropped_item_props]
    assert dropped_names == ["Woolen Shawl"]
    hall_props = resolve_effective_location_props(hall, updated_npc_drop.world_snapshot)
    assert [p.name for p in hall_props] == ["Woolen Shawl"]


@pytest.mark.asyncio
async def test_permanent_lock_failed_grab_roll_and_dormant_npc_exclusion(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, world, hall, _, veronika, extra, persona, camp, root_turn = _setup_college_scene(
        empty_repo, with_second_npc=True
    )
    claire = extra[0]
    turn1 = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=veronika.id,
        user_message="I lunge to snatch the dorm key and office keys while eyeing Claire's notebook.",
        raw_prose="Veronika jerks her hand back; you miss completely.",
        location_id=hall.id,
        present_chars=[veronika, claire],
        pre_turn=PreTurnAnalysis(
            spatial_intent="stay",
            character_rolls={
                veronika.id: DiceRollResult(
                    character_id=veronika.id,
                    character_name=veronika.name,
                    check_role="contested_reaction",
                    action_description="Veronika resists player attempting to snatch the dorm key",
                    skill_or_approach="Sleight of Hand",
                    d20_raw=17,
                    modifier=1,
                    total=18,
                    difficulty_class=12,
                    outcome_tier="Clean Success",
                    narrative_directive="Veronika blocks the grab cleanly.",
                )
            },
        ),
    )

    async def llm_bad_proposals(_messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=1,
                item_transfers=[
                    ItemTransferSpec(item_id="item_office_key", from_holder_id=veronika.id, to_holder_id="player"),
                    ItemTransferSpec(item_id="tpl_inv_dorme1", from_holder_id=veronika.id, to_holder_id="player"),
                    ItemTransferSpec(item_id="item_notebook", from_holder_id=claire.id, to_holder_id="player"),
                ],
            )
        return CharacterAgentDelta(mood_label="Guarded")

    monkeypatch.setattr(llm_client, "complete_structured", llm_bad_proposals)
    updated, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=veronika,
        completed_turn=turn1,
        active_location=hall,
        neighbors=empty_repo.get_neighbor_locations(world.id, hall.id),
        present_characters=[veronika, claire],
        persona_snapshot=persona,
        current_player_state=empty_repo.get_campaign_persona_turn_state(root_turn.id),
        dormant_bundled_character_ids={claire.id},
    )
    assert updated.post_turn is not None
    assert updated.post_turn.item_transfers == []
    # Stage 2 veto audit notes survived Stage 3!
    assert any("Permanent flag protected custody" in n for n in updated.post_turn.arbitration_notes)
    assert any("Failed roll blocked unwilling transfer" in n for n in updated.post_turn.arbitration_notes)
    p_state = empty_repo.get_campaign_persona_turn_state(updated.id)
    assert p_state is not None
    assert "item_notebook" not in {it.id for it in p_state.inventory}
    assert "tpl_inv_dorme1" not in {it.id for it in p_state.inventory}


@pytest.mark.asyncio
@pytest.mark.parametrize("with_persona", [True, False])
async def test_whisper_only_npc_to_player_transfer_sets_secret_and_unlocks_donor_only(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch, with_persona: bool
) -> None:
    _, world, hall, _, veronika, extra, persona, camp, root_turn = _setup_college_scene(
        empty_repo, with_persona=with_persona, with_second_npc=True
    )
    claire = extra[0]
    turn1 = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=veronika.id,
        user_message="@Veronika: Quietly pass me the key to Dorm N-1.",
        raw_prose="Without drawing Claire's attention, Veronika slips the Dorm N-1 key into your palm.",
        location_id=hall.id,
        present_chars=[veronika, claire],
    )

    async def llm_whisper(_messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=1,
                item_transfers=[
                    ItemTransferSpec(
                        item_id="tpl_inv_dormn1",
                        from_holder_id=veronika.id,
                        to_holder_id="player",
                    )
                ],
            )
        return CharacterAgentDelta(mood_label="Discreet")

    monkeypatch.setattr(llm_client, "complete_structured", llm_whisper)
    updated, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=veronika,
        completed_turn=turn1,
        active_location=hall,
        neighbors=empty_repo.get_neighbor_locations(world.id, hall.id),
        present_characters=[veronika, claire],
        persona_snapshot=persona,
        current_player_state=empty_repo.get_campaign_persona_turn_state(root_turn.id),
    )
    p_state = empty_repo.get_campaign_persona_turn_state(updated.id)
    assert p_state is not None
    dorm_key = next(it for it in p_state.inventory if it.id == "tpl_inv_dormn1")
    assert dorm_key.is_secret is True
    assert "tpl_inv_dormn1" in updated.character_states[veronika.id].unlocked_persona_keys
    assert "tpl_inv_dormn1" not in updated.character_states[claire.id].unlocked_persona_keys


def test_post_clerk_live_merge_removal_and_retry_idempotency(empty_repo: CantinaRepository) -> None:
    _, world, hall, _, veronika, _, persona, camp, root_turn = _setup_college_scene(empty_repo)
    assert persona is not None
    turn1 = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=veronika.id,
        user_message="I hand over my badge and take the key.",
        raw_prose="Done.",
        location_id=hall.id,
        present_chars=[veronika],
    )
    # Simulate an existing live persona_turn_states row with a manual edit added by the player
    manual_item = PersonaItemInstance(
        id="p_manual_flashdrive",
        name="USB Flash Drive",
        note="Manual edit",
        flags=[],
        is_secret=True,
        trigger_keywords=["usb flash drive"],
    )
    live_pts = empty_repo.get_campaign_persona_turn_state(root_turn.id)
    assert live_pts is not None
    conn = empty_repo._connect()
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO persona_turn_states (turn_id, equipped_json, inventory_json, physical_stance, physical_context)
            VALUES (?, ?, ?, 'standing', '')
            """,
            (
                turn1.id,
                json.dumps([it.model_dump() for it in live_pts.equipped]),
                json.dumps([it.model_dump() for it in [*live_pts.inventory, manual_item]]),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    claimed_in = [
        PersonaItemInstance(
            id="tpl_inv_apt01",
            name="Keys to Staff Apartment 01",
            note="Apartment key",
            flags=[],
            is_secret=False,
            trigger_keywords=["keys to staff apartment 01"],
        )
    ]
    for _ in range(2):  # Simulate /retry-phase5 idempotency
        empty_repo.update_turn_post_clerk(
            turn_id=turn1.id,
            post_turn=PostTurnStateDelta(elapsed_minutes=1),
            updated_world_snapshot=turn1.world_snapshot,
            updated_character_state=turn1.character_state,
            updated_persona_turn_state=live_pts.model_copy(update={"turn_id": turn1.id}),
            claimed_player_items=claimed_in,
            removed_player_item_ids={"p_badge", "p_laptop"},  # p_laptop is permanent so must stay!
        )

    final_pts = empty_repo.get_campaign_persona_turn_state(turn1.id)
    assert final_pts is not None
    inv_ids = [it.id for it in final_pts.inventory]
    assert "p_badge" not in inv_ids
    assert "p_laptop" in inv_ids
    assert "p_manual_flashdrive" in inv_ids
    assert inv_ids.count("tpl_inv_apt01") == 1


@pytest.mark.asyncio
async def test_heuristic_fallback_only_runs_on_llm_error_never_overrides_empty_llm(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, world, hall, _, veronika, _, persona, camp, root_turn = _setup_college_scene(empty_repo)
    player_state_0 = empty_repo.get_campaign_persona_turn_state(root_turn.id)
    turn1 = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=veronika.id,
        user_message="Do I have an apartment?",
        raw_prose='Veronika holds out the Keys to Staff Apartment 01 toward you, then pulls them back. "Not yet."',
        location_id=hall.id,
        present_chars=[veronika],
    )

    # 1. Valid LLM response returning [] must NOT be overridden by regex heuristics
    async def llm_empty(_messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=False)
        if response_model is InventoryClerkDelta:
            return InventoryClerkDelta(operations=[])
        return CharacterAgentDelta(mood_label="Guarded")

    monkeypatch.setattr(llm_client, "complete_structured", llm_empty)
    updated, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=veronika,
        completed_turn=turn1,
        active_location=hall,
        neighbors=empty_repo.get_neighbor_locations(world.id, hall.id),
        present_characters=[veronika],
        persona_snapshot=persona,
        current_player_state=player_state_0,
    )
    assert updated.post_turn is not None
    assert updated.post_turn.item_transfers == []
    assert "tpl_inv_apt01" not in {
        it.id for it in empty_repo.get_campaign_persona_turn_state(updated.id).inventory  # type: ignore[union-attr]
    }

    # 2. Offline fallback (LLM error with allow_offline_fallback=True) does extract explicit handoff
    monkeypatch.setattr(settings, "allow_offline_fallback", True)
    h_delta = heuristic_world_post_turn_delta(
        user_message="Have I been assigned an apartment?",
        raw_prose="Veronika hands you the Keys to Staff Apartment 01 across the desk.",
        pre_turn=turn1.pre_turn,
        active_location=hall,
        neighbors=empty_repo.get_neighbor_locations(world.id, hall.id),
        present_characters=[veronika],
        prev_states_by_char=turn1.character_states,
        current_player_state=player_state_0,
        persona_snapshot=persona,
    )
    assert any(
        tr.item_id == "tpl_inv_apt01" and tr.to_holder_id == "player"
        for tr in h_delta.item_transfers
    )


@pytest.mark.asyncio
async def test_player_failed_roll_blocks_while_failed_npc_defense_or_voluntary_removal_allows(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, world, hall, _, veronika, _, persona, camp, root_turn = _setup_college_scene(empty_repo)
    player_state_0 = empty_repo.get_campaign_persona_turn_state(root_turn.id)

    # 1. Player-side solo failed grab roll (character_id=None, Simple Failure) blocks transfer
    solo_fail = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id="__solo__",
        user_message="I try to snatch the dorm key.",
        raw_prose="You miss.",
        location_id=hall.id,
        present_chars=[veronika],
        pre_turn=PreTurnAnalysis(
            spatial_intent="stay",
            active_speaker_id="__solo__",
            resolved_roll=DiceRollResult(
                character_id=None,
                action_description="Grab the dorm key",
                skill_or_approach="Sleight of Hand",
                d20_raw=4,
                modifier=0,
                total=4,
                difficulty_class=12,
                outcome_tier="Simple Failure",
                narrative_directive="Grab fails.",
            ),
        ),
    )

    async def llm_grab(_messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=1,
                item_transfers=[
                    ItemTransferSpec(item_id="tpl_inv_dorme1", from_holder_id=veronika.id, to_holder_id="player")
                ],
            )
        return CharacterAgentDelta(mood_label="Wary")

    monkeypatch.setattr(llm_client, "complete_structured", llm_grab)
    upd_fail, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=veronika,
        completed_turn=solo_fail,
        active_location=hall,
        neighbors=empty_repo.get_neighbor_locations(world.id, hall.id),
        present_characters=[veronika],
        persona_snapshot=persona,
        current_player_state=player_state_0,
    )
    assert upd_fail.post_turn is not None
    assert upd_fail.post_turn.item_transfers == []
    assert any("Failed roll blocked unwilling transfer" in n for n in upd_fail.post_turn.arbitration_notes)

    # 2. Contrast: NPC contested_reaction fails (Simple Failure) -> transfer succeeds!
    npc_fail_def = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=veronika.id,
        user_message="I swipe the dorm key before she reacts.",
        raw_prose="Veronika fumbles; you pluck the key from her pocket.",
        location_id=hall.id,
        present_chars=[veronika],
        pre_turn=PreTurnAnalysis(
            spatial_intent="stay",
            character_rolls={
                veronika.id: DiceRollResult(
                    character_id=veronika.id,
                    character_name=veronika.name,
                    check_role="contested_reaction",
                    action_description="Veronika resists player attempting to snatch the dorm key",
                    skill_or_approach="Perception",
                    d20_raw=3,
                    modifier=0,
                    total=3,
                    difficulty_class=14,
                    outcome_tier="Simple Failure",
                    narrative_directive="Defense fails.",
                )
            },
        ),
    )
    upd_succ, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=veronika,
        completed_turn=npc_fail_def,
        active_location=hall,
        neighbors=empty_repo.get_neighbor_locations(world.id, hall.id),
        present_characters=[veronika],
        persona_snapshot=persona,
        current_player_state=player_state_0,
    )
    assert upd_succ.post_turn is not None
    assert [t.item_id for t in upd_succ.post_turn.item_transfers] == ["tpl_inv_dorme1"]


@pytest.mark.asyncio
async def test_narrator_and_static_describe_skip_transfer_prompts_and_validation(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, world, hall, _, veronika, _, persona, camp, root_turn = _setup_college_scene(empty_repo)
    player_state_0 = empty_repo.get_campaign_persona_turn_state(root_turn.id)
    prompts_seen: list[str] = []

    for msg in ("[Look around]", "[Describe the Great Hall]"):
        nturn = _make_turn(
            empty_repo,
            campaign_id=camp.id,
            parent_turn=root_turn,
            depth=1,
            actor_id="__narrator__",
            user_message=msg,
            raw_prose="The hall is quiet.",
            location_id=hall.id,
            present_chars=[veronika],
        )

        async def llm_narr(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
            assert response_model is WorldPostTurnDelta
            prompts_seen.append(messages[1]["content"])
            return WorldPostTurnDelta(
                elapsed_minutes=0,
                item_transfers=[
                    ItemTransferSpec(item_id="tpl_inv_apt01", from_holder_id=veronika.id, to_holder_id="player")
                ],
            )

        monkeypatch.setattr(llm_client, "complete_structured", llm_narr)
        updated, _ = await run_phase5_post_turn_clerk(
            repo=empty_repo,
            campaign_id=camp.id,
            world_id=world.id,
            character=veronika,
            completed_turn=nturn,
            active_location=hall,
            neighbors=empty_repo.get_neighbor_locations(world.id, hall.id),
            present_characters=[veronika],
            persona_snapshot=persona,
            current_player_state=player_state_0,
        )
        assert updated.post_turn is not None
        assert updated.post_turn.item_transfers == []

    assert all("Transferable Held Items" not in p for p in prompts_seen)


def test_heuristic_consumed_items_multi_character_and_player_scoping(
    empty_repo: CantinaRepository,
) -> None:
    _, _, hall, _, veronika, extra, _, camp, root_turn = _setup_college_scene(
        empty_repo, with_second_npc=True
    )
    claire = extra[0]
    neighbors = empty_repo.get_neighbor_locations(veronika.world_id or "", hall.id)

    # Player says "I drink my spiced tea flask" and prose says "Claire drinks her spiced tea flask"
    turn = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=veronika.id,
        user_message="I drink my spiced tea flask and nod.",
        raw_prose="Claire drinks her spiced tea flask while Veronika watches quietly.",
        location_id=hall.id,
        present_chars=[veronika, claire],
    )
    delta = heuristic_character_agent_delta(
        character=veronika,
        prev_state=turn.character_states[veronika.id],
        completed_turn=turn,
        active_location=hall,
        neighbors=neighbors,
        present_characters=[veronika, claire],
    )
    assert delta.items_consumed == []


@pytest.mark.asyncio
async def test_npc_location_drop_at_moved_destination_and_invalid_transfer_specs(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, world, hall, west, veronika, extra, persona, camp, root_turn = _setup_college_scene(
        empty_repo, with_second_npc=True
    )
    claire = extra[0]
    # Persist a parent turn where both Veronika and Claire hold item_shared_torch
    shared_id_item = ItemInstance(id="item_shared_torch", name="Brass Torch", flags=[])
    veronika_with_torch = veronika.model_copy(
        update={"inventory": [*veronika.inventory, shared_id_item]}
    )
    claire_with_torch = claire.model_copy(
        update={"inventory": [*claire.inventory, shared_id_item]}
    )
    # Build turn0 directly from char definitions without inheriting root_turn's stripped states
    turn0 = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn.model_copy(update={"character_states": {}}),
        depth=1,
        actor_id=veronika.id,
        user_message="Grab the torches.",
        raw_prose="Both carry a torch.",
        location_id=hall.id,
        present_chars=[veronika_with_torch, claire_with_torch],
    )
    player_state_0 = empty_repo.get_campaign_persona_turn_state(turn0.id)

    turn1 = _make_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=turn0,
        depth=2,
        actor_id=veronika.id,
        user_message="Veronika goes to the Western Wing and drops the shawl.",
        raw_prose="Veronika walks to the Western Wing and sets down her woolen shawl; both torches change hands.",
        location_id=hall.id,
        present_chars=[veronika_with_torch, claire_with_torch],
    )

    async def llm_edge_cases(_messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=2,
                item_transfers=[
                    # Invalid specs that must be ignored:
                    ItemTransferSpec(item_id="item_shawl", from_holder_id=veronika.id, to_holder_id=veronika.id),  # self
                    ItemTransferSpec(item_id="item_shawl", from_holder_id="location", to_holder_id="player"),  # location donor
                    ItemTransferSpec(item_id="missing_id", from_holder_id=veronika.id, to_holder_id="player"),  # unknown item
                    # Valid NPC drop after moving to Western Wing + duplicate in same turn (only 1 applied):
                    ItemTransferSpec(item_id="item_shawl", from_holder_id=veronika.id, to_holder_id="location"),
                    ItemTransferSpec(item_id="item_shawl", from_holder_id=veronika.id, to_holder_id="player"),
                    # Distinct holders sharing item_id="item_shared_torch" must BOTH succeed:
                    ItemTransferSpec(item_id="item_shared_torch", from_holder_id=veronika.id, to_holder_id="player"),
                    ItemTransferSpec(item_id="item_shared_torch", from_holder_id=claire.id, to_holder_id=veronika.id),
                ],
            )
        if response_model is CharacterAgentDelta:
            # Veronika independently moves to Western Wing
            return CharacterAgentDelta(
                mood_label="Focused",
                location_transition="move_to_neighbor",
                target_location_id=west.id,
            )
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", llm_edge_cases)
    updated, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=veronika,
        completed_turn=turn1,
        active_location=hall,
        neighbors=empty_repo.get_neighbor_locations(world.id, hall.id),
        present_characters=[veronika, claire],
        persona_snapshot=persona,
        current_player_state=player_state_0,
    )
    assert updated.post_turn is not None
    # Shawl dropped in Western Wing (NPC's resolved_end_loc), NOT Great Hall
    shawl_tr = next(t for t in updated.post_turn.item_transfers if t.item_id == "item_shawl")
    assert shawl_tr.to_holder_id == "location"
    assert shawl_tr.to_holder_name == "Western Wing"
    assert len(updated.post_turn.dropped_item_props) == 1
    assert updated.post_turn.dropped_item_props[0].location_id == west.id
    assert any(p.name == "Woolen Shawl" for p in resolve_effective_location_props(west, updated.world_snapshot))
    assert resolve_effective_location_props(hall, updated.world_snapshot) == []
    # Both distinct-donor shared-ID transfers succeeded
    assert len(updated.post_turn.item_transfers) == 3
    p_state = empty_repo.get_campaign_persona_turn_state(updated.id)
    assert p_state is not None
    assert "item_shared_torch" in {it.id for it in p_state.inventory}
    assert "item_shared_torch" in {it.id for it in updated.character_states[veronika.id].inventory}
    assert "item_shared_torch" not in {it.id for it in updated.character_states[claire.id].inventory}
