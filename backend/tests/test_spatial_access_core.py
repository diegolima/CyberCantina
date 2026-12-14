"""Comprehensive tests for Spatial Access Core (Increment #1 / Issue #27)."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from app.db.repository import CantinaRepository
from app.db.repos.base import _merge_live_clerk_state_items
from app.engine.clerk.context import ClerkTurnContext
from app.engine.clerk.pipeline import run_phase5_post_turn_clerk
from app.engine.clerk.spatial_access_mutations import (
    apply_spatial_access_mutations,
    build_spatial_access_candidates_prompt_block,
    settle_player_post_turn_state,
)
from app.engine.context.zone4_ephemeral import build_zone4_ephemeral_tail_frame
from app.engine.movement.orchestration import advance_all_offscreen_movements
from app.engine.phase1_pre.analysis import run_phase1_pre_analysis
from app.engine.spatial_access import (
    apply_edge_block_overrides,
    collect_player_party_escort_access,
    format_exit_access_tag,
    format_phase1_neighbor_summary,
    override_matches_edge,
    resolve_actor_edge_access,
    resolve_unit_traversable_edges,
)
from app.schemas.character import CharacterStateSnapshot, CognitionBlock, ItemInstance
from app.schemas.party import MovementPlan, PartyRecord, RouteStop, USER_PARTY_MEMBER_ID
from app.schemas.persona import PersonaCreatePayload, PersonaItemInstance, PersonaTurnStateSnapshot
from app.schemas.spatial_links import MovementLinkOverride, directed_edge_key
from app.schemas.turn import (
    CampaignMapUpdatePayload,
    CampaignWorldSettings,
    CharacterAgentDelta,
    PostTurnStateDelta,
    PreTurnAnalysis,
    PropClaim,
    SpatialAccessMutationSpec,
    WorldPostTurnDelta,
)
from app.schemas.world import (
    CampaignSaveWorldRequest,
    LocationEdge,
    LocationEdgeDraft,
    LocationNode,
    LocationNodeDraft,
    LocationProp,
    WorldUpdatePayload,
)
from tests.factories import seed_character, seed_linear_world, seed_user, seed_world


def _edge(
    from_id: str,
    to_id: str,
    *,
    edge_id: str = "edge_1",
    is_blocked: bool = False,
    is_secret: bool = False,
) -> LocationEdge:
    return LocationEdge(
        id=edge_id,
        world_id="w1",
        from_location_id=from_id,
        to_location_id=to_id,
        direction_label=f"To {to_id}",
        compass_direction="N",
        distance_meters=15,
        speed_modifier=1.0,
        obstacles=[],
        is_blocked=is_blocked,
        is_secret=is_secret,
    )


def _loc(loc_id: str, name: str) -> LocationNode:
    return LocationNode(
        id=loc_id,
        world_id="w1",
        name=name,
        summary=f"{name} summary.",
        description=f"Interior of {name}.",
    )


def _char_state(
    cid: str,
    loc_id: str,
    *,
    equipped: list[ItemInstance] | None = None,
    inventory: list[ItemInstance] | None = None,
    movement_plan: MovementPlan | None = None,
) -> CharacterStateSnapshot:
    return CharacterStateSnapshot(
        character_id=cid,
        turn_id="turn_stub",
        current_location_id=loc_id,
        mood_label="Steady",
        active_want="Hold position",
        active_plan="Observe exits",
        equipped=equipped or [],
        inventory=inventory or [],
        movement_plan=movement_plan,
    )


def test_world_post_turn_delta_and_spatial_mutation_json_schemas_mark_required_fields() -> None:
    world_schema = WorldPostTurnDelta.model_json_schema()
    assert "spatial_access_mutations" in world_schema.get("required", [])

    mut_schema = SpatialAccessMutationSpec.model_json_schema()
    expected_keys = {
        "kind",
        "from_location_id",
        "to_location_id",
        "bidirectional",
        "actor_id",
        "item_id",
        "reason",
    }
    assert expected_keys.issubset(set(mut_schema.get("required", [])))


def test_pure_resolver_precedence_directionality_and_projection() -> None:
    a, b = "loc_courtyard", "loc_archive"
    key_item = ItemInstance(
        id="it_brass_key",
        name="Archive Brass Key",
        unlocks_links=[MovementLinkOverride(from_location_id=a, to_location_id=b, bidirectional=False)],
    )
    clearance_forward = MovementLinkOverride(from_location_id=a, to_location_id=b, bidirectional=False)
    escort_bidir = MovementLinkOverride(from_location_id=a, to_location_id=b, bidirectional=True)

    # 1. Open base edge beats everything else
    res_open = resolve_actor_edge_access(
        a,
        b,
        base_is_blocked=False,
        edge_block_overrides={},
        actor_items=[key_item],
        actor_bypass_links=[clearance_forward],
        escort_bypass_links=[escort_bidir],
    )
    assert res_open.status == "open"
    assert res_open.traversable is True
    assert format_exit_access_tag(res_open) is None

    # 2. Branch unlocked beats key / clearance / escort
    res_unblocked = resolve_actor_edge_access(
        a,
        b,
        base_is_blocked=True,
        edge_block_overrides={directed_edge_key(a, b): False},
        actor_items=[key_item],
    )
    assert res_unblocked.status == "branch_unlocked"
    assert format_exit_access_tag(res_unblocked) == "UNLOCKED"

    # 3. Item key beats clearance, which beats escort, which beats blocked
    res_item = resolve_actor_edge_access(
        a,
        b,
        base_is_blocked=True,
        actor_items=[key_item],
        actor_bypass_links=[clearance_forward],
        escort_bypass_links=[escort_bidir],
    )
    assert res_item.status == "accessible_item"
    assert format_exit_access_tag(res_item) == "ACCESSIBLE (via Archive Brass Key)"

    # Forward clearance matches a->b; reverse b->a does NOT match forward-only clearance or key
    res_clearance = resolve_actor_edge_access(
        a,
        b,
        base_is_blocked=True,
        actor_bypass_links=[clearance_forward],
        escort_bypass_links=[escort_bidir],
    )
    assert res_clearance.status == "accessible_clearance"
    assert format_exit_access_tag(res_clearance) == "ACCESSIBLE (clearance)"

    res_rev_escort = resolve_actor_edge_access(
        b,
        a,
        base_is_blocked=True,
        actor_items=[key_item],
        actor_bypass_links=[clearance_forward],
        escort_bypass_links=[escort_bidir],
    )
    assert res_rev_escort.status == "accessible_escort"
    assert format_exit_access_tag(res_rev_escort) == "ACCESSIBLE (escort)"

    # 4. world_relocked (override True) re-blocks an open base edge unless actor holds access
    res_relocked = resolve_actor_edge_access(
        a,
        b,
        base_is_blocked=False,
        edge_block_overrides={directed_edge_key(a, b): True},
    )
    assert res_relocked.status == "blocked"
    assert res_relocked.traversable is False
    assert format_exit_access_tag(res_relocked) == "BLOCKED"

    # 5. Edge projection helpers
    edges = [_edge(a, b, edge_id="e_ab", is_blocked=True), _edge(b, a, edge_id="e_ba", is_blocked=False)]
    projected = apply_edge_block_overrides(
        edges,
        {directed_edge_key(a, b): False, directed_edge_key(b, a): True},
    )
    assert projected[0].is_blocked is False
    assert projected[1].is_blocked is True

    unit_edges = resolve_unit_traversable_edges(
        [_edge(a, b, edge_id="e_ab", is_blocked=True)],
        edge_block_overrides=None,
        member_states=[_char_state("npc_1", a, inventory=[key_item])],
    )
    assert unit_edges[0].is_blocked is False


def test_escort_party_member_grants_access_while_non_party_bystander_does_not() -> None:
    a, b = "loc_courtyard", "loc_archive"
    key_item = ItemInstance(
        id="it_warden_key",
        name="Warden Ring",
        unlocks_links=[MovementLinkOverride(from_location_id=a, to_location_id=b, bidirectional=True)],
    )
    bystander_state = _char_state(
        "char_bystander",
        a,
        inventory=[key_item],
        movement_plan=MovementPlan(
            mode="manual",
            status="arrived",
            route_stops=[],
            bypass_blocked_links=[MovementLinkOverride(from_location_id=a, to_location_id=b, bidirectional=True)],
        ),
    )
    companion_state = _char_state("char_companion", a, equipped=[key_item])

    # Bystander only (no player party containing char_bystander)
    escort_items, escort_bypass = collect_player_party_escort_access(
        [],
        {"char_bystander": bystander_state},
        active_location_id=a,
    )
    assert escort_items == []
    assert escort_bypass == []
    blocked_res = resolve_actor_edge_access(
        a,
        b,
        base_is_blocked=True,
        escort_items=escort_items,
        escort_bypass_links=escort_bypass,
    )
    assert blocked_res.status == "blocked"
    assert blocked_res.traversable is False

    # Active co-located player party companion grants escort access
    active_party = PartyRecord(
        id="party_player",
        name="Player Party",
        location_id=a,
        member_ids=[USER_PARTY_MEMBER_ID, "char_companion"],
    )
    escort_items_p, escort_bypass_p = collect_player_party_escort_access(
        [active_party],
        {"char_bystander": bystander_state, "char_companion": companion_state},
        active_location_id=a,
    )
    escort_res = resolve_actor_edge_access(
        a,
        b,
        base_is_blocked=True,
        escort_items=escort_items_p,
        escort_bypass_links=escort_bypass_p,
    )
    assert escort_res.status == "accessible_escort"
    assert escort_res.traversable is True
    assert format_exit_access_tag(escort_res) == "ACCESSIBLE (escort; via Warden Ring)"


@pytest.mark.asyncio
async def test_st_judes_turn5_to_turn6_bind_item_key_roundtrip_and_prop_claim(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Turn 5 bind_item_key binds an unbound key so Turn 6 return exit resolves ACCESSIBLE instead of BLOCKED."""
    repo = empty_repo
    user = seed_user(repo)
    unbound_key = PersonaItemInstance(
        id="key_archive_01",
        name="Silver Archive Key",
        note="Old brass tag says Archive.",
        unlocks_links=[],
    )
    persona = repo.create_persona(
        PersonaCreatePayload(name="Rowan", inventory=[unbound_key]),
        owner_id=user.id,
    )
    world, locs = seed_linear_world(
        repo,
        owner_id=user.id,
        names=("Cloister Courtyard", "College Archive"),
        locked_edges=(0,),
    )
    courtyard, archive = locs[0], locs[1]
    warden = seed_character(repo, owner_id=user.id, world_id=world.id, name="Sister Agnes")
    camp = repo.create_campaign(
        name="St. Jude's College",
        world_id=world.id,
        character_id=warden.id,
        persona_id=persona.id,
        owner_id=user.id,
    )
    b0 = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    root_turn = b0.active_branch_turns[-1]

    # Add a claimable room prop in Courtyard that already carries unlocks_links
    archive_key_prop = LocationProp(
        id="prop_bell_key",
        name="Bell Tower Key",
        note="Tagged with a copper bell.",
        unlocks_links=[
            MovementLinkOverride(from_location_id=archive.id, to_location_id=courtyard.id, bidirectional=True)
        ],
    )
    repo.update_campaign_world_settings(camp.id, CampaignWorldSettings(unlock_lore=True), owner_id=user.id)
    repo.update_campaign_location_props(camp.id, courtyard.id, [archive_key_prop], owner_id=user.id)
    repo.update_campaign_world_settings(camp.id, CampaignWorldSettings(unlock_lore=False), owner_id=user.id)
    b_props = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    root_turn = b_props.active_branch_turns[-1]

    turn5 = repo.save_turn_node(
        turn_id="turn_st_jude_5",
        campaign_id=camp.id,
        parent_turn_id=root_turn.id,
        depth_index=1,
        user_message="I unlock the heavy Archive door with my Silver Archive Key and step inside, picking up the Bell Tower Key.",
        actor_id=warden.id,
        raw_prose="Rowan turns the Silver Archive Key in the lock, swings the oaken door open, and steps into the College Archive, pocketing the Bell Tower Key from the desk.",
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=root_turn.world_snapshot,
        character_state=root_turn.character_state,
        recalled_items=[],
        extra_character_states=list(root_turn.character_states.values()),
    )
    player_turn0_state = repo.get_campaign_persona_turn_state(root_turn.id)
    assert player_turn0_state is not None

    mocked_world_delta = WorldPostTurnDelta(
        elapsed_minutes=3,
        entered_location_name=archive.name,
        transition_type="move_existing",
        target_location_id=archive.id,
        claimed_props=[PropClaim(prop_id="prop_bell_key", holder_id="player")],
        spatial_access_mutations=[
            SpatialAccessMutationSpec(
                kind="bind_item_key",
                from_location_id=courtyard.id,
                to_location_id=archive.id,
                bidirectional=True,
                actor_id="player",
                item_id=unbound_key.id,
                reason="Silver Archive Key unlocked the Archive door.",
            )
        ],
    )

    async def _fake_dispatch(ctx: ClerkTurnContext) -> None:
        ctx.world_delta = mocked_world_delta
        ctx.char_deltas = {warden.id: CharacterAgentDelta(mood_label="Vigilant")}

    monkeypatch.setattr(
        "app.engine.clerk.pipeline.dispatch_clerk_and_character_agents",
        _fake_dispatch,
    )

    courtyard_neighbors = repo.get_neighbor_locations(
        world.id, courtyard.id, campaign_id=camp.id, valid_turn_ids={root_turn.id, turn5.id}
    )
    updated_t5, _chunks = await run_phase5_post_turn_clerk(
        repo=repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=warden,
        completed_turn=turn5,
        active_location=courtyard,
        neighbors=courtyard_neighbors,
        present_characters=[warden],
        persona_snapshot=persona,
        current_player_state=player_turn0_state,
    )

    assert updated_t5.post_turn is not None
    assert len(updated_t5.post_turn.spatial_access_changes) == 1
    assert updated_t5.post_turn.spatial_access_changes[0].kind == "bind_item_key"
    assert updated_t5.post_turn.spatial_access_changes[0].item_id == unbound_key.id

    t5_player = repo.get_campaign_persona_turn_state(turn5.id)
    assert t5_player is not None
    silver_after = next(it for it in t5_player.inventory if it.id == unbound_key.id)
    assert override_matches_edge(archive.id, courtyard.id, silver_after.unlocks_links)
    bell_claimed = next(it for it in t5_player.inventory if it.id == "prop_bell_key")
    assert override_matches_edge(archive.id, courtyard.id, bell_claimed.unlocks_links)

    # Turn 6: Player inside Archive looking at blocked return exit to Courtyard
    valid_ids = {root_turn.id, turn5.id}
    world_t6 = repo.get_world(world.id, valid_turn_ids=valid_ids, campaign_id=camp.id)
    archive_t6 = next(loc for loc in world_t6.locations if loc.id == archive.id)
    archive_neighbors = repo.get_neighbor_locations(
        world.id, archive.id, campaign_id=camp.id, valid_turn_ids=valid_ids
    )
    z4 = build_zone4_ephemeral_tail_frame(
        user_message="I head back to the Cloister Courtyard.",
        character=warden,
        world_snapshot=updated_t5.world_snapshot,
        character_state=updated_t5.character_state,
        active_location=archive_t6,
        neighbors=archive_neighbors,
        recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        persona_snapshot=persona,
        current_player_state=t5_player,
        world=world_t6,
    )
    assert "ACCESSIBLE (via Silver Archive Key)" in z4
    assert "Do not walk casually through" not in z4

    p1_summary = format_phase1_neighbor_summary(
        archive_neighbors,
        active_location_id=archive_t6.id,
        edge_block_overrides=updated_t5.world_snapshot.edge_block_overrides,
        player_items=[*t5_player.equipped, *t5_player.inventory],
        player_bypass_blocked_links=t5_player.player_bypass_blocked_links,
    )
    assert "ACCESSIBLE (via Silver Archive Key)" in p1_summary

    # Verify Phase 1 prompt receives the resolved tag (via offline fallback path)
    captured_prompts: list[str] = []

    def _capture_offline(*a: object, **kw: object) -> object:
        captured_prompts.append(repr(a) + " " + repr(kw))
        raise RuntimeError("offline")

    monkeypatch.setattr(
        "app.engine.phase1_pre.analysis.llm_client.complete_structured",
        AsyncMock(side_effect=_capture_offline),
    )
    await run_phase1_pre_analysis(
        user_message="Walk back to the Cloister Courtyard",
        character=warden,
        active_location=archive_t6,
        neighbors=archive_neighbors,
        known_entities=[courtyard.name],
        persona_snapshot=persona,
        current_player_items=[*t5_player.equipped, *t5_player.inventory],
        edge_block_overrides=updated_t5.world_snapshot.edge_block_overrides,
        player_bypass_blocked_links=t5_player.player_bypass_blocked_links,
    )
    assert captured_prompts and "ACCESSIBLE (via Silver Archive Key)" in captured_prompts[0]

    # Dropping both keys reverts exit to BLOCKED
    dropped_z4 = build_zone4_ephemeral_tail_frame(
        user_message="I look at the door back to the courtyard.",
        character=warden,
        world_snapshot=updated_t5.world_snapshot,
        character_state=updated_t5.character_state,
        active_location=archive_t6,
        neighbors=archive_neighbors,
        recalled_items=[],
        pre_turn=PreTurnAnalysis(),
        persona_snapshot=persona,
        current_player_state=t5_player.model_copy(update={"equipped": [], "inventory": []}),
        world=world_t6,
    )
    assert "BLOCKED" in dropped_z4
    assert "ACCESSIBLE (via Silver Archive Key)" not in dropped_z4


def test_standing_clearance_any_turn_and_spoiler_boundary(empty_repo: CantinaRepository) -> None:
    repo = empty_repo
    user = seed_user(repo)
    world, locs = seed_linear_world(
        repo,
        owner_id=user.id,
        names=("Hall", "Vault", "Secret Crypt"),
        locked_edges=(0, 1),
    )
    hall, vault, crypt = locs
    secret_edge = next(
        e for e in world.edges if e.from_location_id == vault.id and e.to_location_id == crypt.id
    )
    npc = seed_character(repo, owner_id=user.id, world_id=world.id, name="Mira")
    camp = repo.create_campaign(name="Access Camp", world_id=world.id, character_id=npc.id, owner_id=user.id)
    repo.update_campaign_world_settings(camp.id, CampaignWorldSettings(unlock_lore=True), owner_id=user.id)
    repo.update_campaign_edge(camp.id, edge_id=secret_edge.id, is_secret=True, owner_id=user.id)
    repo.update_campaign_world_settings(camp.id, CampaignWorldSettings(unlock_lore=False), owner_id=user.id)
    bundle = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    root = bundle.active_branch_turns[-1]

    world_now = repo.get_world(world.id, valid_turn_ids={root.id}, campaign_id=camp.id)
    hall_neighbors = repo.get_neighbor_locations(world.id, hall.id, campaign_id=camp.id, valid_turn_ids={root.id})
    assert all(n.destination.id != crypt.id for n in hall_neighbors)

    npc_state = root.character_states[npc.id].model_copy(update={"movement_plan": None})
    ctx = ClerkTurnContext(
        repo=repo,
        campaign_id=camp.id,
        world_id=world.id,
        character=npc,
        completed_turn=root.model_copy(
            update={"id": "t_access", "parent_turn_id": root.id, "depth_index": 1}
        ),
        active_location=hall,
        neighbors=hall_neighbors,
        scene_characters=[npc],
        known_participants=[npc],
        world_for_secrets=world_now,
        world_rec=world_now,
        updated_states_by_char={npc.id: npc_state},
        prev_states_by_char={npc.id: npc_state},
        updated_world_snapshot=root.world_snapshot,
        current_player_state=PersonaTurnStateSnapshot(turn_id=root.id),
    )

    # Spoiler check: prompt candidates block only lists Hall <-> Vault, never Crypt
    cand_block = build_spatial_access_candidates_prompt_block(ctx, visible_props=[])
    assert vault.id in cand_block
    assert crypt.id not in cand_block

    ctx.world_delta = WorldPostTurnDelta(
        transition_type="stay",
        spatial_access_mutations=[
            SpatialAccessMutationSpec(
                kind="actor_access_granted",
                from_location_id=hall.id,
                to_location_id=vault.id,
                bidirectional=True,
                actor_id="player",
                reason="Given Vault passcode.",
            ),
            SpatialAccessMutationSpec(
                kind="actor_access_granted",
                from_location_id=hall.id,
                to_location_id=vault.id,
                bidirectional=True,
                actor_id=npc.id,
                reason="Mira knows the Vault passcode.",
            ),
            # Hidden/non-adjacent secret edge MUST be rejected
            SpatialAccessMutationSpec(
                kind="world_unblocked",
                from_location_id=vault.id,
                to_location_id=crypt.id,
                bidirectional=True,
                reason="Spoiler attempt.",
            ),
        ],
    )
    settle_player_post_turn_state(ctx)
    apply_spatial_access_mutations(ctx)

    assert len(ctx.spatial_access_changes) == 2
    assert ctx.updated_world_snapshot.edge_block_overrides == {}
    assert ctx.current_player_state is not None
    assert override_matches_edge(hall.id, vault.id, ctx.current_player_state.player_bypass_blocked_links)
    assert override_matches_edge(vault.id, hall.id, ctx.current_player_state.player_bypass_blocked_links)

    npc_plan = ctx.updated_states_by_char[npc.id].movement_plan
    assert npc_plan is not None
    assert npc_plan.status == "arrived"
    assert npc_plan.route_stops == []
    assert override_matches_edge(hall.id, vault.id, npc_plan.bypass_blocked_links)

    # Off-screen routing does NOT start unintended movement for idle clearance-only plan
    _, _, moved_idle, _ = advance_all_offscreen_movements(
        parties=[],
        character_states=ctx.updated_states_by_char,
        character_names={npc.id: npc.name},
        edges=world_now.edges,
        locations=world_now.locations,
        start_player_location_id=hall.id,
        new_player_location_id=hall.id,
        elapsed_minutes=15,
    )
    assert moved_idle.get(npc.id) is None

    # Asymmetric revocation on forward direction keeps reverse direction intact
    ctx.world_delta = WorldPostTurnDelta(
        transition_type="stay",
        spatial_access_mutations=[
            SpatialAccessMutationSpec(
                kind="actor_access_revoked",
                from_location_id=hall.id,
                to_location_id=vault.id,
                bidirectional=False,
                actor_id="player",
                reason="Front keypad code rotated.",
            )
        ],
    )
    apply_spatial_access_mutations(ctx)
    assert not override_matches_edge(hall.id, vault.id, ctx.current_player_state.player_bypass_blocked_links)
    assert override_matches_edge(vault.id, hall.id, ctx.current_player_state.player_bypass_blocked_links)


@pytest.mark.asyncio
async def test_directional_is_blocked_put_map_and_props_unlocks_links_roundtrip(
    empty_repo: CantinaRepository,
) -> None:
    repo = empty_repo
    user = seed_user(repo)
    world, locs = seed_linear_world(repo, owner_id=user.id, names=("Foyer", "Basement"))
    foyer, basement = locs
    npc = seed_character(repo, owner_id=user.id, world_id=world.id, name="Caretaker")
    camp = repo.create_campaign(name="Directional Test", world_id=world.id, character_id=npc.id, owner_id=user.id)
    b0 = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    fwd_edge = next(
        e for e in b0.visible_edges if e.from_location_id == foyer.id and e.to_location_id == basement.id
    )

    # Asymmetric update: Foyer->Basement blocked, Basement->Foyer open
    b1 = repo.update_campaign_edge(
        camp.id,
        edge_id=fwd_edge.id,
        is_blocked=True,
        reciprocal_is_blocked=False,
        owner_id=user.id,
    )
    f_to_b = next(e for e in b1.visible_edges if e.from_location_id == foyer.id and e.to_location_id == basement.id)
    b_to_f = next(e for e in b1.visible_edges if e.from_location_id == basement.id and e.to_location_id == foyer.id)
    assert f_to_b.is_blocked is True
    assert b_to_f.is_blocked is False

    # Legacy update (reciprocal_is_blocked=None) mirrors is_blocked
    b2 = repo.update_campaign_edge(
        camp.id,
        edge_id=f_to_b.id,
        is_blocked=True,
        owner_id=user.id,
    )
    b_to_f_mirrored = next(
        e for e in b2.visible_edges if e.from_location_id == basement.id and e.to_location_id == foyer.id
    )
    assert b_to_f_mirrored.is_blocked is True

    # PUT /map preserves directional is_blocked and location_props.unlocks_links_json
    prop_with_link = LocationProp(
        id="prop_master_key",
        name="Caretaker Master Key",
        unlocks_links=[
            MovementLinkOverride(from_location_id=foyer.id, to_location_id=basement.id, bidirectional=True)
        ],
    )
    repo.update_campaign_world_settings(camp.id, CampaignWorldSettings(unlock_lore=True), owner_id=user.id)
    b3 = repo.update_campaign_map(
        camp.id,
        CampaignMapUpdatePayload(
            locations=[foyer.model_copy(update={"props": [prop_with_link]}), basement],
            edges=[
                f_to_b.model_copy(update={"is_blocked": True}),
                b_to_f.model_copy(update={"is_blocked": False}),
            ],
        ),
        owner_id=user.id,
    )
    f_to_b_map = next(
        e for e in b3.visible_edges if e.from_location_id == foyer.id and e.to_location_id == basement.id
    )
    b_to_f_map = next(
        e for e in b3.visible_edges if e.from_location_id == basement.id and e.to_location_id == foyer.id
    )
    assert f_to_b_map.is_blocked is True
    assert b_to_f_map.is_blocked is False
    saved_foyer = next(loc for loc in b3.visible_locations if loc.id == foyer.id)
    saved_prop = next(p for p in saved_foyer.props if p.id == "prop_master_key")
    assert override_matches_edge(foyer.id, basement.id, saved_prop.unlocks_links)

    # Save World from Campaign preserves unlocks_links_json on created world template
    saved_resp = await repo.asave_world_from_campaign(
        camp.id,
        CampaignSaveWorldRequest(mode="save_as", name="Directional Exported World"),
        owner_id=user.id,
    )
    saved_world = saved_resp.world
    exp_foyer = next(loc for loc in saved_world.locations if loc.props)
    assert exp_foyer.props[0].unlocks_links[0].from_location_id

    # update_world preserves unlocks_links_json
    refreshed_world = repo.update_world(
        saved_world.id,
        WorldUpdatePayload(
            name=saved_world.name,
            global_rules=saved_world.global_rules,
            containers=saved_world.containers,
            locations=saved_world.locations,
            edges=saved_world.edges,
            lore_nodes=saved_world.lore_nodes,
        ),
        owner_id=user.id,
    )
    exp_foyer_2 = next(loc for loc in refreshed_world.locations if loc.props)
    assert len(exp_foyer_2.props[0].unlocks_links) == 1

    # create_world_from_draft prop roundtrip
    prop_world = seed_world(
        repo,
        owner_id=user.id,
        name="Draft Prop World",
        locations=[
            LocationNodeDraft(
                key="k1",
                name="Gatehouse",
                summary="Gate.",
                description="Iron gate.",
                is_starting_location=True,
                props=[
                    LocationProp(
                        id="p1",
                        name="Gate Key",
                        unlocks_links=[
                            MovementLinkOverride(from_location_id="k1", to_location_id="k2", bidirectional=True)
                        ],
                    )
                ],
            ),
            LocationNodeDraft(key="k2", name="Yard", summary="Yard.", description="Open yard."),
        ],
        edges=[
            LocationEdgeDraft(
                from_key="k1",
                to_key="k2",
                direction_label="Gate",
                reverse_direction_label="Back",
                compass_direction="N",
                distance_meters=20,
            )
        ],
    )
    gh = next(loc for loc in prop_world.locations if loc.name == "Gatehouse")
    assert len(gh.props) == 1
    assert gh.props[0].unlocks_links[0].bidirectional is True


def test_full_persistence_branch_rewind_solo_and_live_merge_parity(
    empty_repo: CantinaRepository,
) -> None:
    repo = empty_repo
    user = seed_user(repo)
    world, locs = seed_linear_world(repo, owner_id=user.id, names=("Atrium", "Lab"), locked_edges=(0,))
    atrium, lab = locs
    npc = seed_character(repo, owner_id=user.id, world_id=world.id, name="Dr. Vance")
    # Test Solo (persona_id=None) persona_turn_states persistence as well
    camp = repo.create_campaign(
        name="Solo & Branch Persistence",
        world_id=world.id,
        character_id=npc.id,
        persona_id=None,
        owner_id=user.id,
    )
    repo.update_campaign_world_settings(camp.id, CampaignWorldSettings(unlock_lore=True), owner_id=user.id)
    b0 = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    root = b0.active_branch_turns[-1]

    # Drop a prop with unlocks_links at Atrium and transfer it to player on a Solo (persona_id=None) campaign
    gm_prop = LocationProp(
        id="prop_solo_card",
        name="Lab Keycard",
        unlocks_links=[MovementLinkOverride(from_location_id=atrium.id, to_location_id=lab.id, bidirectional=True)],
    )
    repo.update_campaign_map(
        camp.id,
        CampaignMapUpdatePayload(
            locations=[atrium.model_copy(update={"props": [gm_prop]}), lab],
            edges=b0.visible_edges,
        ),
        owner_id=user.id,
    )
    b_after_transfer = repo.transfer_campaign_prop(camp.id, "prop_solo_card", holder_id="player", owner_id=user.id)
    assert b_after_transfer.current_persona_turn_state is not None
    card_in_inv = next(
        it for it in b_after_transfer.current_persona_turn_state.inventory if it.id == "prop_solo_card"
    )
    assert override_matches_edge(atrium.id, lab.id, card_in_inv.unlocks_links)

    # Save turn branch A with edge_block_overrides and player_bypass_blocked_links
    key_edge = directed_edge_key(atrium.id, lab.id)
    clear_ov = MovementLinkOverride(from_location_id=atrium.id, to_location_id=lab.id, bidirectional=True)
    t_branch_a = repo.save_turn_node(
        turn_id="turn_branch_a",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        user_message="Open Lab",
        actor_id="__solo__",
        raw_prose="Opened.",
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=root.world_snapshot.model_copy(update={"edge_block_overrides": {key_edge: False}}),
        character_state=root.character_state,
        recalled_items=[],
        extra_character_states=list(root.character_states.values()),
    )
    repo.save_campaign_persona_turn_state(
        t_branch_a.id,
        [],
        [card_in_inv],
        player_bypass_blocked_links=[clear_ov],
    )

    # Slim bundle & full bundle hydration both restore edge_block_overrides and player_bypass_blocked_links
    slim_a = repo.get_slim_campaign_state_bundle(camp.id, owner_id=user.id)
    assert slim_a.current_world_snapshot.edge_block_overrides == {key_edge: False}
    assert slim_a.current_persona_turn_state is not None
    assert override_matches_edge(atrium.id, lab.id, slim_a.current_persona_turn_state.player_bypass_blocked_links)

    # mutate_campaign_persona_item preserves unlocks_links AND player_bypass_blocked_links
    b_mut = repo.mutate_campaign_persona_item(
        camp.id,
        item_id="prop_solo_card",
        action="equip",
        owner_id=user.id,
    )
    assert b_mut.current_persona_turn_state is not None
    assert any(it.id == "prop_solo_card" and it.unlocks_links for it in b_mut.current_persona_turn_state.equipped)
    assert override_matches_edge(atrium.id, lab.id, b_mut.current_persona_turn_state.player_bypass_blocked_links)

    # save_campaign_persona_turn_state with player_bypass_blocked_links=None preserves existing bypass links
    repo.save_campaign_persona_turn_state(
        t_branch_a.id,
        list(b_mut.current_persona_turn_state.equipped),
        list(b_mut.current_persona_turn_state.inventory),
        physical_stance="standing",
        physical_context="by console",
        player_bypass_blocked_links=None,
    )
    reloaded_pts = repo.get_campaign_persona_turn_state(t_branch_a.id, campaign_id=camp.id)
    assert reloaded_pts is not None
    assert override_matches_edge(atrium.id, lab.id, reloaded_pts.player_bypass_blocked_links)

    # Rewind/create sibling branch B from root: Branch A's edge_block_overrides MUST NOT leak into Branch B!
    t_branch_b = repo.save_turn_node(
        turn_id="turn_branch_b",
        campaign_id=camp.id,
        parent_turn_id=root.id,
        depth_index=1,
        user_message="Stay in Atrium",
        actor_id="__solo__",
        raw_prose="Stayed.",
        cognition=CognitionBlock(),
        pre_turn=PreTurnAnalysis(),
        world_snapshot=root.world_snapshot,
        character_state=root.character_state,
        recalled_items=[],
        extra_character_states=list(root.character_states.values()),
    )
    assert t_branch_b.world_snapshot.edge_block_overrides == {}
    b_sibling = repo.get_campaign_state_bundle(camp.id, owner_id=user.id)
    assert b_sibling.current_world_snapshot.edge_block_overrides == {}

    # Live-merge parity across BOTH branches of _merge_live_clerk_persona_items AND _merge_live_clerk_state_items
    clerk_item = PersonaItemInstance(id="it_p1", name="Pass", unlocks_links=[clear_ov])
    live_item = PersonaItemInstance(id="it_p1", name="Pass", unlocks_links=[])
    m_eq1, m_inv1 = repo._merge_live_clerk_persona_items(
        [], [clerk_item], [], [live_item], claimed_player_items=[], removed_player_item_ids=None
    )
    assert m_eq1 == [] and override_matches_edge(atrium.id, lab.id, m_inv1[0].unlocks_links)

    m_eq2, m_inv2 = repo._merge_live_clerk_persona_items(
        [], [clerk_item], [], [live_item], claimed_player_items=None, removed_player_item_ids=None
    )
    assert m_eq2 == [] and override_matches_edge(atrium.id, lab.id, m_inv2[0].unlocks_links)

    npc_clerk_item = ItemInstance(id="it_n1", name="NPC Key", unlocks_links=[clear_ov])
    npc_live_item = ItemInstance(id="it_n1", name="NPC Key", unlocks_links=[])
    n_eq, n_inv = _merge_live_clerk_state_items([], [npc_clerk_item], [], [npc_live_item])
    assert n_eq == [] and override_matches_edge(atrium.id, lab.id, n_inv[0].unlocks_links)

    # /retry-phase5 update_turn_post_clerk persists spatial overrides deterministically
    updated_b = repo.update_turn_post_clerk(
        turn_id=t_branch_b.id,
        post_turn=PostTurnStateDelta(transition_type="stay"),
        updated_world_snapshot=t_branch_b.world_snapshot.model_copy(
            update={"edge_block_overrides": {key_edge: False}}
        ),
        updated_character_state=t_branch_b.character_state,
        updated_persona_turn_state=PersonaTurnStateSnapshot(
            turn_id=t_branch_b.id,
            player_bypass_blocked_links=[clear_ov],
        ),
        claimed_player_items=[],
    )
    assert updated_b.world_snapshot.edge_block_overrides == {key_edge: False}


def test_offscreen_routing_honors_held_keys_and_world_unlocks() -> None:
    a, b = "loc_a", "loc_b"
    locs = [_loc(a, "A"), _loc(b, "B")]
    edges = [_edge(a, b, edge_id="e_ab", is_blocked=True), _edge(b, a, edge_id="e_ba", is_blocked=True)]
    key = ItemInstance(
        id="it_k",
        name="Gate Key",
        unlocks_links=[MovementLinkOverride(from_location_id=a, to_location_id=b, bidirectional=True)],
    )
    plan_to_b = MovementPlan(mode="manual", status="moving", route_stops=[RouteStop(location_id=b)])

    st_no_key = _char_state("npc_nokey", a, movement_plan=plan_to_b)
    st_with_key = _char_state("npc_key", a, inventory=[key], movement_plan=plan_to_b)

    # 1. Without key or override -> npc_nokey stays blocked, npc_key traverses into B!
    _, _, moved_chars, _ = advance_all_offscreen_movements(
        parties=[],
        character_states={"npc_nokey": st_no_key, "npc_key": st_with_key},
        character_names={"npc_nokey": "NoKey", "npc_key": "KeyHolder"},
        edges=edges,
        locations=locs,
        start_player_location_id="other_loc",
        new_player_location_id="other_loc",
        elapsed_minutes=10.0,
    )
    assert moved_chars.get("npc_nokey") is None
    assert moved_chars.get("npc_key") == b

    # 2. With world_unblocked override -> npc_nokey also traverses into B!
    _, _, moved_unblocked, _ = advance_all_offscreen_movements(
        parties=[],
        character_states={"npc_nokey": st_no_key},
        character_names={"npc_nokey": "NoKey"},
        edges=edges,
        locations=locs,
        start_player_location_id="other_loc",
        new_player_location_id="other_loc",
        elapsed_minutes=10.0,
        edge_block_overrides={directed_edge_key(a, b): False},
    )
    assert moved_unblocked.get("npc_nokey") == b
