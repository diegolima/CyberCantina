"""End-to-end tests for Unified Step-2 Inventory Clerk & item persistence hardening."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.auth import generate_session_token
from app.config import settings
from app.db.repository import CantinaRepository
from app.db.repos.turns import resolve_effective_location_props
from app.engine.char_agent.matching import items_near_duplicate
from app.engine.character_agent import run_character_post_turn_agent
from app.engine.clerk.context import ClerkTurnContext
from app.engine.clerk.inventory_clerk import (
    build_inventory_clerk_json_schema,
    resolve_inventory_clerk_step2,
    should_run_inventory_clerk,
)
from app.engine.llm_client import llm_client
from app.engine.phase5_clerk import run_phase5_post_turn_clerk
from app.main import app
from app.prompts import PROMPT_KEY_CLERK_INVENTORY
from app.routers.campaign_routes.turn_exec.context_helpers import build_player_state_fallback
from app.schemas.character import CharacterStateSnapshot, CognitionBlock, ItemInstance
from app.schemas.persona import PersonaCreatePayload, PersonaItemInstance
from app.schemas.turn import (
    CharacterAgentDelta,
    DiceRollResult,
    InventoryClerkDelta,
    InventoryOperationSpec,
    ItemTransferSpec,
    PreTurnAnalysis,
    PropClaim,
    SpatialAccessMutationSpec,
    TurnNodeRecord,
    WorldPostTurnDelta,
    WorldStateSnapshot,
)
from app.schemas.world import LocationEdgeDraft, LocationNodeDraft, LocationProp, WorldGlobalRules
from tests.factories import seed_character, seed_user, seed_world


def _seed_scene(
    repo: CantinaRepository,
    *,
    with_persona: bool = True,
    with_second_npc: bool = False,
    room_props: list[LocationProp] | None = None,
):
    owner = seed_user(repo, username=f"u_{uuid.uuid4().hex[:6]}")
    world = seed_world(
        repo,
        owner_id=owner.id,
        name="Meridian Station",
        global_rules=WorldGlobalRules(
            genre="Sci-Fi Noir",
            tone="Grounded",
            setting_overview="An orbital dockyard.",
            tech_or_magic_rules="Hard sci-fi.",
            starting_timestamp="2140-04-12 18:00",
        ),
        locations=[
            LocationNodeDraft(
                key="dock",
                name="Docking Bay 4",
                summary="Grease and floodlights.",
                description="Heavy steel deck with cargo lockers.",
                props=room_props or [],
                is_starting_location=True,
            ),
            LocationNodeDraft(
                key="vault",
                name="Customs Vault",
                summary="Armored locker room.",
                description="Reinforced bulkhead behind mag-lock.",
            ),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="dock",
                to_key="vault",
                direction_label="Mag-Lock Hatch",
                reverse_direction_label="Docking Bay",
                compass_direction="N",
                reverse_compass_direction="S",
                distance_meters=20,
                is_blocked=True,
            )
        ],
    )
    dock = next(loc for loc in world.locations if loc.name == "Docking Bay 4")
    vault = next(loc for loc in world.locations if loc.name == "Customs Vault")

    vera = seed_character(
        repo,
        owner_id=owner.id,
        world_id=world.id,
        name="Vera Sato",
        equipped=[
            ItemInstance(id="it_sidearm", name="Arc Pistol", note="Standard sidearm.", flags=[]),
            ItemInstance(id="it_implant", name="Neural Rig", note="Wired implant.", flags=["permanent"]),
        ],
        inventory=[
            ItemInstance(
                id="it_apt_key",
                name="Brass Vault Keycard",
                note="Clears Customs Vault mag-lock.",
                directives="Hand over only if cleared.",
                flags=[],
                is_secret=True,
            ),
            ItemInstance(id="it_rations", name="Protein Ration Pack", note="Sealed foil bar.", flags=[]),
        ],
    )
    with repo._connect() as conn:
        conn.execute(
            "UPDATE characters SET address_aliases_json = ? WHERE id = ?",
            ('["Quartermaster", "V.S."]', vera.id),
        )
    reloaded_vera = repo.get_character(vera.id)
    assert reloaded_vera is not None
    vera = reloaded_vera
    extras = []
    if with_second_npc:
        cole = seed_character(
            repo,
            owner_id=owner.id,
            world_id=world.id,
            name="Cole Mercer",
            inventory=[ItemInstance(id="it_wrench", name="Torque Wrench", note="Heavy tool.", flags=[])],
        )
        extras.append(cole)

    persona = None
    if with_persona:
        persona = repo.create_persona(
            PersonaCreatePayload(
                name="Rowan",
                tagline="Inspector",
                equipped=[
                    PersonaItemInstance(id="p_coat", name="Duster Coat", note="Rainproof coat.", flags=[], is_secret=False),
                ],
                inventory=[
                    PersonaItemInstance(
                        id="p_credstick", name="Credit Stick", note="Prepaid chip.", flags=[], is_secret=False
                    ),
                    PersonaItemInstance(
                        id="p_tonic", name="Stimulant Vial", note="Single-use tonic.", flags=[], is_secret=False
                    ),
                    PersonaItemInstance(
                        id="p_badge", name="Inspector Badge", note="Permanent warrant.", flags=["permanent"], is_secret=False
                    ),
                ],
            ),
            owner_id=owner.id,
        )

    camp = repo.create_campaign(
        name="Dockyard Audit",
        world_id=world.id,
        character_id=vera.id,
        persona_id=persona.id if persona else None,
        owner_id=owner.id,
        character_ids=[vera.id, *[c.id for c in extras]],
    )
    bundle = repo.get_campaign_state_bundle(camp.id)
    return owner, world, dock, vault, vera, extras, persona, camp, bundle.active_branch_turns[0]


def _save_turn(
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
    cognitions: dict[str, CognitionBlock] | None = None,
    pov_actor_id: str | None = None,
) -> TurnNodeRecord:
    tid = f"t_{uuid.uuid4().hex[:8]}"
    parent_states = parent_turn.character_states or {}
    snap = WorldStateSnapshot(
        turn_id=tid,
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
            parent_states[ch.id].model_copy(update={"turn_id": tid})
            if ch.id in parent_states
            else CharacterStateSnapshot(
                turn_id=tid,
                character_id=ch.id,
                current_location_id=location_id,
                mood_label="Steady",
                active_want="Watch",
                active_plan="Hold",
                equipped=list(ch.equipped),
                inventory=list(ch.inventory),
            )
        )
        for ch in present_chars
    }
    primary = char_states.get(actor_id)
    extras = [st for cid, st in char_states.items() if cid != actor_id]
    return repo.save_turn_node(
        turn_id=tid,
        campaign_id=campaign_id,
        parent_turn_id=parent_turn.id,
        depth_index=depth,
        user_message=user_message,
        actor_id=actor_id,
        raw_prose=raw_prose,
        cognition=(cognitions or {}).get(actor_id) or CognitionBlock(),
        cognitions=cognitions or {},
        pre_turn=pre_turn or PreTurnAnalysis(),
        world_snapshot=snap,
        character_state=primary,
        extra_character_states=extras,
        pov_actor_id=pov_actor_id,
        recalled_items=[],
    )


def _assert_no_empty_enums(node: Any) -> None:
    if isinstance(node, dict):
        if "enum" in node:
            assert len(node["enum"]) > 0
            assert "null" not in node["enum"] or node.get("type") != "string"
        for val in node.values():
            _assert_no_empty_enums(val)
    elif isinstance(node, list):
        for item in node:
            _assert_no_empty_enums(item)


def test_dynamic_schema_boundaries_and_near_duplicate_matcher(empty_repo: CantinaRepository) -> None:
    _, world, dock, _, vera, _, persona, camp, root_turn = _seed_scene(
        empty_repo,
        room_props=[LocationProp(id="prop_crowbar", name="Steel Crowbar", note="By the crate.")],
    )
    assert items_near_duplicate("brass vault keycard", "Vera's Brass Vault Keycard")
    assert not items_near_duplicate("Arc Pistol", "Torque Wrench")

    empty_vera = vera.model_copy(update={"equipped": [], "inventory": []})
    empty_persona = persona.model_copy(update={"equipped": [], "inventory": []})

    for has_items, has_props in [(False, False), (True, False), (False, True), (True, True)]:
        props = dock.props if has_props else []
        p_state = (
            empty_repo.get_campaign_persona_turn_state(root_turn.id)
            if has_items
            else empty_repo.get_campaign_persona_turn_state(root_turn.id).model_copy(
                update={"equipped": [], "inventory": []}
            )
        )
        ctx = ClerkTurnContext(
            repo=empty_repo,
            campaign_id=camp.id,
            world_id=world.id,
            character=None if not has_items else vera,
            completed_turn=root_turn,
            active_location=dock,
            neighbors=[],
            present_characters=[] if not has_items else [vera],
            all_participants=[empty_vera] if not has_items else [vera],
            persona_snapshot=p_state and (persona if has_items else empty_persona),
            current_player_state=p_state,
            visible_room_props=props,
            visible_prop_by_id={p.id: p for p in props},
        )
        ctx.scene_characters = [] if not has_items else [vera]
        ctx.prev_states_by_char = (
            {vera.id: root_turn.character_states[vera.id]} if has_items else {}
        )
        schema = build_inventory_clerk_json_schema(ctx)
        _assert_no_empty_enums(schema)
        op_props = schema["properties"]["operations"]["items"]["properties"]
        assert "acquire_new" in op_props["op"]["enum"]
        if not has_items and not has_props:
            assert op_props["item_id"] == {"type": "null", "description": op_props["item_id"]["description"]}
            assert op_props["prop_id"] == {"type": "null", "description": op_props["prop_id"]["description"]}
            assert "transfer" not in op_props["op"]["enum"]

    # Permanent-only items: equip/unequip/acquire_new stay enabled, while transfer/drop/consume are omitted
    perm_vera_st = root_turn.character_states[vera.id].model_copy(
        update={
            "equipped": [ItemInstance(id="it_implant", name="Neural Rig", flags=["permanent"])],
            "inventory": [],
        }
    )
    perm_p_st = empty_repo.get_campaign_persona_turn_state(root_turn.id).model_copy(
        update={
            "equipped": [],
            "inventory": [PersonaItemInstance(id="p_badge", name="Inspector Badge", flags=["permanent"], is_secret=False)],
        }
    )
    perm_ctx = ClerkTurnContext(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=root_turn,
        active_location=dock,
        neighbors=[],
        present_characters=[vera],
        all_participants=[vera],
        persona_snapshot=persona,
        current_player_state=perm_p_st,
    )
    perm_ctx.scene_characters = [vera]
    perm_ctx.prev_states_by_char = {vera.id: perm_vera_st}
    perm_schema = build_inventory_clerk_json_schema(perm_ctx)
    _assert_no_empty_enums(perm_schema)
    perm_ops = set(perm_schema["properties"]["operations"]["items"]["properties"]["op"]["enum"])
    assert {"equip", "unequip", "acquire_new"}.issubset(perm_ops)
    assert not (perm_ops & {"transfer", "drop", "consume"})


@pytest.mark.asyncio
async def test_narrow_complete_structured_without_json_schema(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, world, dock, _, vera, _, persona, camp, root_turn = _seed_scene(empty_repo)
    turn1 = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=vera.id,
        user_message="Hand me the keycard.",
        raw_prose="Vera hands you the Brass Vault Keycard.",
        location_id=dock.id,
        present_chars=[vera],
    )

    async def narrow_llm(messages: list[dict[str, str]], schema_cls: type[Any], temperature: float | None = None, profile: Any = None) -> Any:
        assert messages
        if schema_cls is CharacterAgentDelta:
            return CharacterAgentDelta(mood_label="Calm")
        if schema_cls is InventoryClerkDelta:
            return InventoryClerkDelta(operations=[])
        return WorldPostTurnDelta(elapsed_minutes=1, items_changed=True)

    monkeypatch.setattr(llm_client, "complete_structured", narrow_llm)
    monkeypatch.setattr("app.engine.char_agent.agent.llm_client.complete_structured", narrow_llm)
    await run_character_post_turn_agent(
        character=vera,
        prev_state=turn1.character_states[vera.id],
        completed_turn=turn1,
        active_location=dock,
        neighbors=[],
        present_characters=[vera],
        all_participants=[vera],
        active_shards=[],
    )
    ctx = ClerkTurnContext(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=turn1,
        active_location=dock,
        neighbors=[],
        present_characters=[vera],
        all_participants=[vera],
        persona_snapshot=persona,
        current_player_state=empty_repo.get_campaign_persona_turn_state(root_turn.id),
    )
    ctx.scene_characters = [vera]
    ctx.prev_states_by_char = {vera.id: turn1.character_states[vera.id]}
    ctx.world_delta = WorldPostTurnDelta(elapsed_minutes=1, items_changed=True)
    await resolve_inventory_clerk_step2(ctx, used_live_llm=True)
    assert ctx.inventory_clerk_ran is True


@pytest.mark.asyncio
async def test_cognition_disambiguation_and_near_duplicate_retry(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    prop = LocationProp(id="prop_wrench", name="Magnetic Wrench", note="On the tool bench.")
    _, world, dock, _, vera, _, persona, camp, root_turn = _seed_scene(empty_repo, room_props=[prop])
    p0 = empty_repo.get_campaign_persona_turn_state(root_turn.id)

    # 1. Cognition mentions wanting to hand over keycard, prose does NOT -> Step 2 skipped or returns []
    t_unacted = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=vera.id,
        user_message="Good evening, Vera.",
        raw_prose="Vera nods stiffly and leans against the bulkhead.",
        location_id=dock.id,
        present_chars=[vera],
        cognitions={
            vera.id: CognitionBlock(
                feeling="Cautious",
                want="Consider handing Rowan the Brass Vault Keycard later.",
                plan="Wait before giving any keycard.",
            )
        },
    )

    step2_calls = 0

    async def llm_unacted(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        nonlocal step2_calls
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=False)
        if response_model is InventoryClerkDelta:
            step2_calls += 1
            # Safety net fired because cognition + prose mentioned keycard + give/hand; LLM correctly returns []
            return InventoryClerkDelta(operations=[])
        return CharacterAgentDelta(mood_label="Cautious")

    monkeypatch.setattr(llm_client, "complete_structured", llm_unacted)
    res_unacted, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=t_unacted,
        active_location=dock,
        neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
        present_characters=[vera],
        persona_snapshot=persona,
        current_player_state=p0,
    )
    assert step2_calls == 1
    assert res_unacted.post_turn is not None and res_unacted.post_turn.item_transfers == []
    assert "it_apt_key" in {it.id for it in res_unacted.character_states[vera.id].inventory}

    # 2. Pure dialogue without any item verb/token skips Step 2 completely
    t_chat = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=res_unacted,
        depth=2,
        actor_id=vera.id,
        user_message="How is the air circulation tonight?",
        raw_prose="The scrubbers are humming normally.",
        location_id=dock.id,
        present_chars=[vera],
    )
    chat_step2_calls = 0

    async def llm_chat(_m: Any, response_model: type[Any], **_: Any) -> Any:
        nonlocal chat_step2_calls
        if response_model is InventoryClerkDelta:
            chat_step2_calls += 1
            return InventoryClerkDelta()
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=False)
        return CharacterAgentDelta(mood_label="Steady")

    monkeypatch.setattr(llm_client, "complete_structured", llm_chat)
    await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=t_chat,
        active_location=dock,
        neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
        present_characters=[vera],
        persona_snapshot=persona,
        current_player_state=p0,
    )
    assert chat_step2_calls == 0

    # 3. Near-duplicate acquire_new triggers single corrective retry and converts to transfer + claim_prop
    t_dup = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t_chat,
        depth=3,
        actor_id=vera.id,
        user_message="Take the keycard and grab the wrench.",
        raw_prose="Vera hands over her Brass Vault Keycard as you snatch the Magnetic Wrench.",
        location_id=dock.id,
        present_chars=[vera],
    )
    retry_prompts: list[str] = []

    async def llm_dup_retry(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=True)
        if response_model is InventoryClerkDelta:
            retry_prompts.append(messages[1]["content"])
            if len(retry_prompts) == 1:
                return InventoryClerkDelta(
                    operations=[InventoryOperationSpec(op="acquire_new", holder_id="player", name="Vault Keycard")]
                )
            return InventoryClerkDelta(
                operations=[
                    InventoryOperationSpec(op="transfer", from_holder_id=vera.id, to_holder_id="player", item_id="it_apt_key"),
                    InventoryOperationSpec(op="claim_prop", holder_id="player", prop_id="prop_wrench"),
                ]
            )
        return CharacterAgentDelta(mood_label="Steady")

    monkeypatch.setattr(llm_client, "complete_structured", llm_dup_retry)
    res_dup, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=t_dup,
        active_location=dock,
        neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
        present_characters=[vera],
        persona_snapshot=persona,
        current_player_state=p0,
    )
    assert len(retry_prompts) == 2
    assert "CORRECTION REQUIRED FROM VALIDATOR" in retry_prompts[1]
    assert "it_apt_key" in retry_prompts[1]
    p_dup = empty_repo.get_campaign_persona_turn_state(res_dup.id)
    assert p_dup is not None
    p_ids = {it.id for it in p_dup.inventory}
    assert "it_apt_key" in p_ids and "prop_wrench" in p_ids
    assert "it_apt_key" not in {it.id for it in res_dup.character_states[vera.id].inventory}

    # 4. Retry confirming distinct=True permits creating a genuinely distinct near-named item
    t_distinct = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=res_dup,
        depth=4,
        actor_id=vera.id,
        user_message="I grab the spare ration pack from the crate.",
        raw_prose="You slip a second Protein Ration Pack into your coat.",
        location_id=dock.id,
        present_chars=[vera],
    )
    distinct_calls = 0

    async def llm_distinct(_m: Any, response_model: type[Any], **_: Any) -> Any:
        nonlocal distinct_calls
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=True)
        if response_model is InventoryClerkDelta:
            distinct_calls += 1
            return InventoryClerkDelta(
                operations=[
                    InventoryOperationSpec(
                        op="acquire_new",
                        holder_id="player",
                        name="Protein Ration Pack",
                        distinct=(distinct_calls == 2),
                    )
                ]
            )
        return CharacterAgentDelta(mood_label="Steady")

    monkeypatch.setattr(llm_client, "complete_structured", llm_distinct)
    res_dist, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=t_distinct,
        active_location=dock,
        neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
        present_characters=[vera],
        persona_snapshot=persona,
        current_player_state=p_dup,
    )
    assert distinct_calls == 2
    p_dist = empty_repo.get_campaign_persona_turn_state(res_dist.id)
    assert p_dist is not None
    assert any(it.name == "Protein Ration Pack" and it.id.startswith("item_") for it in p_dist.inventory)


@pytest.mark.asyncio
async def test_solo_compound_ops_permanent_guards_and_bind_item_key(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, world, dock, vault, vera, _, persona, camp, root_turn = _seed_scene(empty_repo)
    p0 = empty_repo.get_campaign_persona_turn_state(root_turn.id)

    # 1. Compound transfer -> equip AND conflicting drop + consume (drop succeeds, consume ignored) + permanent veto + bind_item_key
    turn1 = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=vera.id,
        user_message="Hand me the keycard, holster my pistol, drop my credit stick, and drink the vial.",
        raw_prose="Vera reluctantly gives you the Brass Vault Keycard which unlocks the hatch while you drop your Credit Stick.",
        location_id=dock.id,
        present_chars=[vera],
    )

    async def llm_compound(_m: Any, response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=2,
                items_changed=True,
                spatial_access_mutations=[
                    SpatialAccessMutationSpec(
                        kind="bind_item_key",
                        from_location_id=dock.id,
                        to_location_id=vault.id,
                        bidirectional=True,
                        actor_id="player",
                        item_id="it_apt_key",
                        reason="Keycard unlocked the hatch.",
                    )
                ],
            )
        if response_model is InventoryClerkDelta:
            return InventoryClerkDelta(
                operations=[
                    InventoryOperationSpec(op="transfer", from_holder_id=vera.id, to_holder_id="player", item_id="it_apt_key", unwilling=True),
                    InventoryOperationSpec(op="equip", holder_id="player", item_id="it_apt_key"),
                    InventoryOperationSpec(op="unequip", holder_id="player", item_id="p_coat"),
                    InventoryOperationSpec(op="drop", holder_id="player", item_id="p_credstick"),
                    InventoryOperationSpec(op="consume", holder_id="player", item_id="p_credstick"),
                    InventoryOperationSpec(op="consume", holder_id="player", item_id="p_tonic"),
                    InventoryOperationSpec(op="drop", holder_id="player", item_id="p_badge"),  # permanent veto!
                    InventoryOperationSpec(op="equip", holder_id="player", item_id="p_badge"),  # permanent same-holder equip allowed!
                    InventoryOperationSpec(op="acquire_new", holder_id="player", name="Dock Pass", bucket="equipped"),
                ]
            )
        return CharacterAgentDelta(mood_label="Annoyed")

    monkeypatch.setattr(llm_client, "complete_structured", llm_compound)
    res1, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=turn1,
        active_location=dock,
        neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
        present_characters=[vera],
        persona_snapshot=persona,
        current_player_state=p0,
    )
    p1 = empty_repo.get_campaign_persona_turn_state(res1.id)
    assert p1 is not None
    p1_eq = {it.id: it for it in p1.equipped}
    p1_inv = {it.id: it for it in p1.inventory}
    assert "it_apt_key" in p1_eq
    assert p1_eq["it_apt_key"].unlocks_links  # bind_item_key bound newly transferred key!
    assert "p_badge" in p1_eq  # permanent kept and allowed equip
    assert "p_coat" in p1_inv  # unequipped
    assert "p_credstick" not in p1_eq and "p_credstick" not in p1_inv  # dropped
    assert "p_tonic" not in p1_inv  # consumed
    assert any(it.name == "Dock Pass" for it in p1.equipped)
    assert res1.post_turn is not None
    assert "Brass Vault Keycard" in res1.post_turn.player_items_equipped
    assert "Duster Coat" in res1.post_turn.player_items_unequipped
    assert "Stimulant Vial" in res1.post_turn.player_items_consumed
    assert "Credit Stick" in res1.post_turn.player_items_removed
    assert any("Permanent lock" in note for note in res1.post_turn.arbitration_notes)
    # 3b. Safety-net negative idiom: generic adjective 'Small' in 'Small Iron Key' + 'give me a small smile' must NOT trigger
    idiom_turn = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=res1,
        depth=3,
        actor_id=vera.id,
        user_message="Please give me a small smile and take a deep breath.",
        raw_prose="Vera gives a small smile.",
        location_id=dock.id,
        present_chars=[vera],
    )
    idiom_p = p1.model_copy(
        update={
            "inventory": [
                PersonaItemInstance(id="p_small_key", name="Small Iron Key", note="Key.", flags=[], is_secret=False)
            ]
        }
    )
    idiom_ctx = ClerkTurnContext(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=idiom_turn,
        active_location=dock,
        neighbors=[],
        present_characters=[vera],
        all_participants=[vera],
        persona_snapshot=persona,
        current_player_state=idiom_p,
    )
    idiom_ctx.world_delta = WorldPostTurnDelta(elapsed_minutes=1, items_changed=False)
    assert should_run_inventory_clerk(idiom_ctx) is False

    # unwilling=True generated strong distrust & grievance toward active POV in Vera's CARE state
    vera_care = res1.character_states[vera.id].care_state
    assert vera_care is not None
    camp_rec = empty_repo.get_campaign(camp.id)
    assert camp_rec is not None
    pov_key = camp_rec.persona_character_id or "user"
    assert pov_key in vera_care.relations
    assert vera_care.relations[pov_key].grievance >= 0.30
    assert vera_care.relations[pov_key].trust < -0.10
    # p_credstick dropped -> spawned room prop
    assert any(p.name == "Credit Stick" for p in resolve_effective_location_props(dock, res1.world_snapshot))

    # 2. Solo turn acquire_new + equip + unequip + drop without any NPCs
    solo = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=res1,
        depth=2,
        actor_id="__solo__",
        user_message="I buy a flare gun and drop my coat.",
        raw_prose="You purchase a Flare Gun and leave your Duster Coat on the crate.",
        location_id=dock.id,
        present_chars=[],
    )

    async def llm_solo(_m: Any, response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=True)
        if response_model is InventoryClerkDelta:
            return InventoryClerkDelta(
                operations=[
                    InventoryOperationSpec(op="acquire_new", holder_id="user", name="Flare Gun", bucket="equipped"),
                    InventoryOperationSpec(op="drop", holder_id="player", item_id="Duster Coat"),  # name-to-ID fallback!
                ]
            )
        raise AssertionError(response_model)

    monkeypatch.setattr(llm_client, "complete_structured", llm_solo)
    res_solo, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=None,
        completed_turn=solo,
        active_location=dock,
        neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
        present_characters=[],
        persona_snapshot=persona,
        current_player_state=p1,
    )
    p2 = empty_repo.get_campaign_persona_turn_state(res_solo.id)
    assert p2 is not None
    assert any(it.name == "Flare Gun" and it.id.startswith("item_") for it in p2.equipped)
    assert "p_coat" not in {it.id for it in [*p2.equipped, *p2.inventory]}
    assert any(p.name == "Duster Coat" for p in resolve_effective_location_props(dock, res_solo.world_snapshot))


@pytest.mark.asyncio
async def test_hydration_live_merge_whispers_and_retry_phase5(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Persona POV missing persona_turn_states falls back to character_states[persona_char_id]
    owner, world, dock, vault, vera, extras, persona, camp, root_turn = _seed_scene(
        empty_repo, with_second_npc=True
    )
    cole = extras[0]
    p_char = seed_character(
        empty_repo,
        owner_id=owner.id,
        world_id=world.id,
        name="Rowan Alt",
        inventory=[ItemInstance(id="it_pers_saved", name="Saved Compendium", flags=[])],
    )
    empty_repo.add_character_to_campaign(camp.id, p_char.id)
    camp_row = empty_repo.get_campaign(camp.id)
    assert camp_row is not None
    with empty_repo._connect() as conn:
        conn.execute(
            "UPDATE campaigns SET persona_character_id = ? WHERE id = ?",
            (p_char.id, camp.id),
        )
    t_hydrated = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=vera.id,
        user_message="Let me check my compendium and grab Cole's wrench.",
        raw_prose="Vera whispers while passing her keycard; nobody else hears.",
        location_id=dock.id,
        present_chars=[vera, cole, p_char],
    )
    with empty_repo._connect() as conn:
        conn.execute("DELETE FROM persona_turn_states WHERE turn_id = ?", (t_hydrated.id,))
    parent_reloaded = empty_repo.get_turn_node(t_hydrated.id)
    assert parent_reloaded is not None
    fb_state = build_player_state_fallback(
        empty_repo,
        turn_id="t_next_fb",
        parent_turn=parent_reloaded,
        persona_snapshot=persona,
        pov_actor_id=p_char.id,
        persona_character_id=p_char.id,
        pov_actor_record=p_char,
    )
    assert fb_state is not None
    assert "it_pers_saved" in {it.id for it in fb_state.inventory}

    # 2. Live-merge delta preserves manual edits + bind_item_key unlocks_links across /retry-phase5 idempotently
    owner2, world2, dock2, vault2, vera2, extras2, persona2, camp2, root2 = _seed_scene(
        empty_repo, with_second_npc=True
    )
    cole2 = extras2[0]
    turn_no_pts = _save_turn(
        empty_repo,
        campaign_id=camp2.id,
        parent_turn=root2,
        depth=1,
        actor_id=vera2.id,
        user_message="Grab Cole's wrench and drink the tonic.",
        raw_prose="Vera nods toward Cole's wrench.",
        location_id=dock2.id,
        present_chars=[vera2, cole2],
    )
    manual_eq = [*persona2.equipped]
    manual_inv = [
        PersonaItemInstance(id="it_manual_ui", name="Manual UI Note", note="Added mid-turn.", flags=[], is_secret=False),
        *persona2.inventory,
    ]
    empty_repo.save_campaign_persona_turn_state(
        turn_no_pts.id,
        manual_eq,
        manual_inv,
    )
    raw_owner_tok, owner_sess_hash = generate_session_token()
    empty_repo.create_session(session_id_hash=owner_sess_hash, user_id=owner2.id)
    auth_h = {"Authorization": f"Bearer {raw_owner_tok}"}
    empty_repo.upsert_system_prompt_override(PROMPT_KEY_CLERK_INVENTORY, "CUSTOM INV PROMPT: {character_name}")
    seen_inv_sys_prompts: list[str] = []

    async def llm_retry(messages: list[dict[str, str]], response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=1,
                items_changed=True,
                spatial_access_mutations=[
                    SpatialAccessMutationSpec(
                        kind="bind_item_key",
                        from_location_id=dock2.id,
                        to_location_id=vault2.id,
                        bidirectional=True,
                        actor_id="player",
                        item_id="p_badge",
                    )
                ],
            )
        if response_model is InventoryClerkDelta:
            seen_inv_sys_prompts.append(messages[0]["content"])
            return InventoryClerkDelta(
                operations=[
                    InventoryOperationSpec(op="transfer", from_holder_id=cole2.id, to_holder_id="player", item_id="it_wrench"),
                    InventoryOperationSpec(op="consume", holder_id="player", item_id="p_tonic"),
                ]
            )
        return CharacterAgentDelta(mood_label="Steady")

    monkeypatch.setattr(llm_client, "complete_structured", llm_retry)
    client = TestClient(app)
    r1 = client.post(
        f"/api/campaigns/{camp2.id}/turns/{turn_no_pts.id}/retry-phase5",
        headers=auth_h,
    )
    assert r1.status_code == 200
    assert seen_inv_sys_prompts and seen_inv_sys_prompts[0].startswith("CUSTOM INV PROMPT:")
    p_after_r1 = empty_repo.get_campaign_persona_turn_state(turn_no_pts.id)
    assert p_after_r1 is not None
    r1_inv_ids = {it.id: it for it in p_after_r1.inventory}
    assert "it_manual_ui" in r1_inv_ids  # manual UI edit preserved!
    assert "it_wrench" in r1_inv_ids  # transferred via delta!
    assert "p_tonic" not in r1_inv_ids  # consumed via delta!
    assert r1_inv_ids["p_badge"].unlocks_links  # bind_item_key preserved!
    # Idempotent replay on second /retry-phase5 call
    r2 = client.post(
        f"/api/campaigns/{camp2.id}/turns/{turn_no_pts.id}/retry-phase5",
        headers=auth_h,
    )
    assert r2.status_code == 200
    p_after_r2 = empty_repo.get_campaign_persona_turn_state(turn_no_pts.id)
    assert p_after_r2 is not None
    assert [it.id for it in p_after_r2.inventory].count("it_wrench") == 1

    # 3. Whisper-only secrecy unlock (with AND without persona_snapshot) + non-whisper public_text control
    t_whisper = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=t_hydrated,
        depth=2,
        actor_id=vera.id,
        user_message="@Vera Sato: I quietly slip you a blank cipher chip and take your ration pack.",
        raw_prose="Vera quietly slips the Protein Ration Pack across under the table.",
        location_id=dock.id,
        present_chars=[vera, p_char],
    )

    async def llm_whisper(_m: Any, response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=True)
        if response_model is InventoryClerkDelta:
            return InventoryClerkDelta(
                operations=[
                    InventoryOperationSpec(op="transfer", from_holder_id=vera.id, to_holder_id="player", item_id="it_rations"),
                    InventoryOperationSpec(op="acquire_new", holder_id="player", name="Cipher Chip"),
                ]
            )
        return CharacterAgentDelta(mood_label="Secretive")

    monkeypatch.setattr(llm_client, "complete_structured", llm_whisper)
    # Cast POV without persona_snapshot
    res_wh, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=t_whisper,
        active_location=dock,
        neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
        present_characters=[vera, p_char],
        persona_snapshot=None,
        pov_actor_id=p_char.id,
    )
    vera_disc = res_wh.character_states[vera.id].actor_disclosures.get(p_char.id, [])
    assert "it_rations" in vera_disc
    assert any(it.name == "Cipher Chip" and it.is_secret for it in res_wh.character_states[p_char.id].inventory)

    # Mixed public + whisper (non-whisper-only) stays is_secret=False
    t_mixed = _save_turn(
        empty_repo,
        campaign_id=camp2.id,
        parent_turn=turn_no_pts,
        depth=2,
        actor_id=vera2.id,
        user_message="Everyone watches as @Vera Sato: hand me the arc pistol.",
        raw_prose="Everyone sees Vera pass you her Arc Pistol.",
        location_id=dock2.id,
        present_chars=[vera2],
    )

    async def llm_mixed(_m: Any, response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=True)
        if response_model is InventoryClerkDelta:
            return InventoryClerkDelta(
                operations=[
                    InventoryOperationSpec(op="transfer", from_holder_id=vera2.id, to_holder_id="player", item_id="it_sidearm"),
                ]
            )
        return CharacterAgentDelta(mood_label="Steady")

    monkeypatch.setattr(llm_client, "complete_structured", llm_mixed)
    res_mix, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp2.id,
        world_id=world2.id,
        character=vera2,
        completed_turn=t_mixed,
        active_location=dock2,
        neighbors=empty_repo.get_neighbor_locations(world2.id, dock2.id),
        present_characters=[vera2],
        persona_snapshot=persona2,
        current_player_state=empty_repo.get_campaign_persona_turn_state(turn_no_pts.id),
    )
    mix_p = empty_repo.get_campaign_persona_turn_state(res_mix.id)
    assert mix_p is not None
    sidearm_p = next(it for it in mix_p.inventory if it.id == "it_sidearm")
    assert sidearm_p.is_secret is False


@pytest.mark.asyncio
async def test_failed_grab_roll_and_offline_fallback_on_step2_error(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, world, dock, _, vera, _, persona, camp, root_turn = _seed_scene(empty_repo)
    p0 = empty_repo.get_campaign_persona_turn_state(root_turn.id)

    # 1. Failed grab roll vetoes transfer even if Step-2 LLM emits it
    t_fail_grab = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=vera.id,
        user_message="I snatch Vera Sato's Brass Vault Keycard!",
        raw_prose="You swipe at the Brass Vault Keycard, but she jerks out of reach.",
        location_id=dock.id,
        present_chars=[vera],
        pre_turn=PreTurnAnalysis(
            character_rolls={
                "__player__": DiceRollResult(
                    character_id=None,
                    action_description="Snatch the Brass Vault Keycard from Vera",
                    skill_or_approach="Sleight of Hand",
                    d20_raw=4,
                    modifier=0,
                    total=4,
                    difficulty_class=14,
                    outcome_tier="Simple Failure",
                    narrative_directive="Grab fails cleanly.",
                )
            }
        ),
    )

    async def llm_bad_steal(_m: Any, response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=True)
        if response_model is InventoryClerkDelta:
            return InventoryClerkDelta(
                operations=[
                    InventoryOperationSpec(op="transfer", from_holder_id="Quartermaster", to_holder_id="player", item_id="it_apt_key")
                ]
            )
        return CharacterAgentDelta(mood_label="Alert")

    monkeypatch.setattr(llm_client, "complete_structured", llm_bad_steal)
    res_fail, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=t_fail_grab,
        active_location=dock,
        neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
        present_characters=[vera],
        persona_snapshot=persona,
        current_player_state=p0,
    )
    assert res_fail.post_turn is not None and res_fail.post_turn.item_transfers == []
    assert "it_apt_key" in {it.id for it in res_fail.character_states[vera.id].inventory}

    # 2. Step-2 LLM error with allow_offline_fallback=True falls back to deterministic heuristic ops
    monkeypatch.setattr(settings, "allow_offline_fallback", True)
    t_err = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=res_fail,
        depth=2,
        actor_id=vera.id,
        user_message="Pass me the keycard.",
        raw_prose="Vera hands you the Brass Vault Keycard across the crate.",
        location_id=dock.id,
        present_chars=[vera],
    )

    async def llm_step2_crash(_m: Any, response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=True)
        if response_model is InventoryClerkDelta:
            raise RuntimeError("transient connection reset")
        return CharacterAgentDelta(mood_label="Calm")

    monkeypatch.setattr(llm_client, "complete_structured", llm_step2_crash)
    res_fb, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=t_err,
        active_location=dock,
        neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
        present_characters=[vera],
        persona_snapshot=persona,
        current_player_state=p0,
    )
    assert res_fb.post_turn is not None
    assert any(tr.item_id == "it_apt_key" and tr.to_holder_id == "player" for tr in res_fb.post_turn.item_transfers)
    p_fb = empty_repo.get_campaign_persona_turn_state(res_fb.id)
    assert p_fb is not None and "it_apt_key" in {it.id for it in p_fb.inventory}

    # Legacy mock guard sanity check
    ctx_guard = ClerkTurnContext(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=t_err,
        active_location=dock,
        neighbors=[],
    )
    ctx_guard.world_delta = WorldPostTurnDelta(
        elapsed_minutes=1,
        items_changed=True,
        item_transfers=[ItemTransferSpec(item_id="it_apt_key", from_holder_id=vera.id, to_holder_id="player")],
    )
    assert should_run_inventory_clerk(ctx_guard) is False
    ctx_guard.world_delta = WorldPostTurnDelta(
        elapsed_minutes=1,
        claimed_props=[PropClaim(prop_id="p1", holder_id="player")],
    )
    assert should_run_inventory_clerk(ctx_guard) is False


@pytest.mark.asyncio
async def test_unconfirmed_collision_block_order_independent_id_fail_closed_and_cast_pov(
    empty_repo: CantinaRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, world, dock, vault, vera, extras, persona, camp, root_turn = _seed_scene(
        empty_repo, with_second_npc=True
    )
    cole = extras[0]
    p0 = empty_repo.get_campaign_persona_turn_state(root_turn.id)

    # 1. Persistent unconfirmed collision (distinct=False after retry) is blocked on commit
    t_block = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=vera.id,
        user_message="Hand me a vault keycard.",
        raw_prose="You hold out a hand for a vault keycard.",
        location_id=dock.id,
        present_chars=[vera],
    )
    calls_dup = 0

    async def llm_never_confirms(_m: Any, response_model: type[Any], **_: Any) -> Any:
        nonlocal calls_dup
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=True)
        if response_model is InventoryClerkDelta:
            calls_dup += 1
            return InventoryClerkDelta(
                operations=[
                    InventoryOperationSpec(op="acquire_new", holder_id="player", name="Vault Keycard", distinct=False)
                ]
            )
        return CharacterAgentDelta(mood_label="Steady")

    monkeypatch.setattr(llm_client, "complete_structured", llm_never_confirms)
    res_block, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=t_block,
        active_location=dock,
        neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
        present_characters=[vera],
        persona_snapshot=persona,
        current_player_state=p0,
    )
    assert calls_dup == 2
    p_block = empty_repo.get_campaign_persona_turn_state(res_block.id)
    assert p_block is not None
    assert not any("keycard" in it.name.lower() for it in [*p_block.equipped, *p_block.inventory])

    # 2. Order-independent deterministic acquire_new ID across reordered operations on /retry-phase5
    t_reorder = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=vera.id,
        user_message="Pocket a datachip and inspect the badge.",
        raw_prose="You pocket a silver datachip while holstering your coat.",
        location_id=dock.id,
        present_chars=[vera],
    )
    pass_idx = 0

    async def llm_reordered(_m: Any, response_model: type[Any], **_: Any) -> Any:
        nonlocal pass_idx
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=True)
        if response_model is InventoryClerkDelta:
            pass_idx += 1
            ops = [
                InventoryOperationSpec(op="unequip", holder_id="player", item_id="p_coat"),
                InventoryOperationSpec(op="acquire_new", holder_id="player", name="Silver Datachip"),
            ]
            if pass_idx > 1:
                ops = list(reversed(ops))
            return InventoryClerkDelta(operations=ops)
        return CharacterAgentDelta(mood_label="Steady")

    monkeypatch.setattr(llm_client, "complete_structured", llm_reordered)
    res_o1, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=t_reorder,
        active_location=dock,
        neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
        present_characters=[vera],
        persona_snapshot=persona,
        current_player_state=p0,
    )
    p_o1 = empty_repo.get_campaign_persona_turn_state(res_o1.id)
    assert p_o1 is not None
    chip_o1 = next(it for it in p_o1.inventory if it.name == "Silver Datachip")
    assert len(chip_o1.id) == 15  # 'item_' + 10 hex chars
    res_o2, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=t_reorder,
        active_location=dock,
        neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
        present_characters=[vera],
        persona_snapshot=persona,
        current_player_state=p0,
    )
    p_o2 = empty_repo.get_campaign_persona_turn_state(res_o2.id)
    assert p_o2 is not None
    chips_o2 = [it for it in p_o2.inventory if it.name == "Silver Datachip"]
    assert [it.id for it in chips_o2] == [chip_o1.id]

    # 3. Step-2 error with allow_offline_fallback=False emits curated phase4_agent_error & re-raises
    monkeypatch.setattr(settings, "allow_offline_fallback", False)
    seen_events: list[Any] = []

    async def _cap_ev(ev: Any) -> None:
        seen_events.append(ev)

    async def llm_err_strict(_m: Any, response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(elapsed_minutes=1, items_changed=True)
        if response_model is InventoryClerkDelta:
            raise RuntimeError("secret upstream trace token")
        return CharacterAgentDelta(mood_label="Steady")

    monkeypatch.setattr(llm_client, "complete_structured", llm_err_strict)
    with pytest.raises(RuntimeError, match="secret upstream trace token"):
        await run_phase5_post_turn_clerk(
            repo=empty_repo,
            campaign_id=camp.id,
            world_id=world.id,
            character=vera,
            completed_turn=t_reorder,
            active_location=dock,
            neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
            present_characters=[vera],
            persona_snapshot=persona,
            current_player_state=p0,
            on_progress=_cap_ev,
        )
    err_evs = [ev for ev in seen_events if getattr(ev, "event", "") == "phase4_agent_error"]
    assert len(err_evs) == 1
    assert err_evs[0].agent_key == "clerk"
    assert err_evs[0].error == "Inventory clerk failed."

    # 4. Cast-POV (is_persona_pov=False) live-merge preserves concurrent manual UI item alongside delta
    cast_pov = cole
    t_cast = _save_turn(
        empty_repo,
        campaign_id=camp.id,
        parent_turn=root_turn,
        depth=1,
        actor_id=vera.id,
        user_message="Vera gives me the keycard while my wrench binds the hatch.",
        raw_prose="Vera hands Cole the Brass Vault Keycard.",
        location_id=dock.id,
        present_chars=[vera, cast_pov],
        pov_actor_id=cast_pov.id,
    )
    with empty_repo._connect() as conn:
        live_cast_inv = [
            it.model_dump()
            for it in [
                *cast_pov.inventory,
                ItemInstance(id="it_cast_manual", name="Manual Cast Pocketbook", note="Live edit", flags=[]),
            ]
        ]
        import json as _json

        conn.execute(
            "UPDATE character_states SET inventory_json = ? WHERE turn_id = ? AND character_id = ?",
            (_json.dumps(live_cast_inv), t_cast.id, cast_pov.id),
        )

    async def llm_cast(_m: Any, response_model: type[Any], **_: Any) -> Any:
        if response_model is WorldPostTurnDelta:
            return WorldPostTurnDelta(
                elapsed_minutes=1,
                items_changed=True,
                spatial_access_mutations=[
                    SpatialAccessMutationSpec(
                        kind="bind_item_key",
                        from_location_id=dock.id,
                        to_location_id=vault.id,
                        bidirectional=True,
                        actor_id="player",
                        item_id="it_apt_key",
                    )
                ],
            )
        if response_model is InventoryClerkDelta:
            return InventoryClerkDelta(
                operations=[
                    InventoryOperationSpec(op="transfer", from_holder_id=vera.id, to_holder_id="player", item_id="it_apt_key"),
                    InventoryOperationSpec(op="consume", holder_id="player", item_id="it_wrench"),
                ]
            )
        return CharacterAgentDelta(mood_label="Focused")

    monkeypatch.setattr(llm_client, "complete_structured", llm_cast)
    res_cast, _ = await run_phase5_post_turn_clerk(
        repo=empty_repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=vera,
        completed_turn=t_cast,
        active_location=dock,
        neighbors=empty_repo.get_neighbor_locations(world.id, dock.id),
        present_characters=[vera, cast_pov],
        persona_snapshot=persona,
        pov_actor_id=cast_pov.id,
    )
    reloaded_cast = empty_repo.get_turn_node(res_cast.id)
    assert reloaded_cast is not None
    cast_inv = {it.id: it for it in reloaded_cast.character_states[cast_pov.id].inventory}
    assert "it_cast_manual" in cast_inv  # concurrent live edit preserved!
    assert "it_apt_key" in cast_inv and cast_inv["it_apt_key"].unlocks_links  # transferred + bound!
    assert "it_wrench" not in cast_inv  # consumed!
