"""Campaign CRUD, branching, character membership, inventory equip, and turn deletion endpoints."""

from __future__ import annotations

import asyncio
from typing import Any

from app.auth import get_current_user
from app.db.repository import (
    UNSET,
    ChapterBoundaryConflictError,
    CharacterAlreadyInBranchError,
    ForbiddenMovementPlanError,
    LeafCharacterRemovalForbiddenError,
)
from app.dependencies import (
    get_effective_user_model_settings,
    get_repo,
    resolve_effective_models,
    run_entity_pruner,
)
from app.engine.clerk_placement import generate_clerk_starting_placement
from app.engine.llm_client import ContentFilterBlockedError
from app.engine.movement import (
    compute_non_secret_reachable_location_ids,
    is_world_clock_parseable,
)
from app.engine.parties import default_party_name, find_member_party
from app.engine.phase5_clerk import summarize_turn_for_bookmark
from app.engine.routine_extractor import suggest_unit_movement_plan
from app.providers.local_relay import (
    RelayRemoteError,
    RelayUnavailableError,
    relay_tab_context,
    relay_user_context,
)
from app.prompts.defaults import (
    PROMPT_KEY_CLERK_BOOKMARK_SUMMARY,
    PROMPT_KEY_CLERK_WORLD_START_PLACEMENT,
)
from app.schemas.auth import UserProfile
from app.schemas.character import (
    CharacterObjectiveOverrideRequest,
    CharacterRecord,
)
from app.schemas.party import (
    MovementPlanSuggestRequest,
    MovementPlanSuggestResponse,
    USER_PARTY_MEMBER_ID,
)
from app.schemas.persona import PersonaTurnStateSnapshot
from app.schemas.physical import PhysicalStateOverrideRequest
from app.schemas.turn import (
    CampaignCharacterMemoriesUpdateRequest,
    CampaignRecord,
    CampaignStateBundle,
    CampaignWorldSettings,
    TurnNodeRecord,
)
from app.schemas.world import resolve_revealed_edge_pairs
from app.security.log_sanitize import sanitize_log_value
from app.routers.campaign_routes.turn_streaming import (
    _RELAY_ERROR_MESSAGES,
    _assert_parent_turn_finalized,
)
from fastapi import (
    BackgroundTasks,
    Depends,
    HTTPException,
)
from app.routers.campaign_routes.schemas_and_gate import (
    BranchCheckoutRequest,
    CampaignAddCharacterRequest,
    CampaignCreateRequest,
    CampaignWorldSettingsPatchRequest,
    CharacterLocationOverrideRequest,
    ItemEquipToggleRequest,
    LocationOverrideRequest,
    MovementPlanUpdateRequest,
    PartyCreateRequest,
    TurnBookmarkSummaryResponse,
    TurnBookmarkUpdateRequest,
    _resolve_facade_attr,
    campaign_turn_gate,
    logger,
    router,
)

@router.get("/api/campaigns", response_model=list[CampaignRecord])
def list_campaigns(
    current_user: UserProfile = Depends(get_current_user),
) -> list[CampaignRecord]:
    return _resolve_facade_attr("get_repo", get_repo)().list_campaigns(owner_id=current_user.id)


@router.post("/api/campaigns", response_model=CampaignStateBundle)
async def create_campaign(
    req: CampaignCreateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    repo = _resolve_facade_attr("get_repo", get_repo)()

    primary_char_id = req.focus_character_id or req.character_id or (req.character_ids[0] if req.character_ids else None)
    if not primary_char_id:
        raise HTTPException(status_code=400, detail="At least one character must be selected for the campaign.")

    all_char_ids = list(dict.fromkeys(req.character_ids or []))
    if primary_char_id not in all_char_ids:
        all_char_ids.insert(0, primary_char_id)
    if req.character_id and req.character_id not in all_char_ids:
        all_char_ids.append(req.character_id)

    try:
        world = repo.get_world(req.world_id, owner_id=current_user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="World not found.") from exc
    if world.pending_deletion:
        raise HTTPException(
            status_code=400,
            detail="The selected world is archived or deleted and cannot be used to start a new campaign.",
        )

    start_loc = next(
        (loc for loc in world.locations if loc.is_starting_location),
        world.locations[0] if world.locations else None,
    )
    if not start_loc:
        raise HTTPException(status_code=400, detail="The selected world has no locations.")

    loaded_chars: dict[str, CharacterRecord] = {}
    for cid in all_char_ids:
        try:
            char_rec = repo.get_character(cid, owner_id=current_user.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Character not found.") from exc
        if char_rec.pending_deletion:
            raise HTTPException(
                status_code=400,
                detail="Archived or deleted characters cannot be used to start a new campaign.",
            )
        loaded_chars[cid] = char_rec

    raw_loc_map = dict(req.character_locations or {})
    valid_loc_ids = {loc.id for loc in world.locations}
    for cid, lid in raw_loc_map.items():
        if lid not in valid_loc_ids:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown starting location '{lid}' for character '{cid}'.",
            )
    loc_map = {cid: lid for cid, lid in raw_loc_map.items() if cid in all_char_ids}

    start_party_ids = [
        cid for cid in dict.fromkeys(req.start_in_party_character_ids or []) if cid in all_char_ids
    ]
    assigned_party_members: set[str] = set(start_party_ids)
    normalized_npc_parties = []
    for spec in req.starting_npc_parties or []:
        for mid in spec.member_ids:
            if mid not in all_char_ids:
                raise HTTPException(
                    status_code=422,
                    detail=f"Starting NPC party references non-participant character '{mid}'.",
                )
            if mid in assigned_party_members:
                raise HTTPException(
                    status_code=422,
                    detail=f"Character '{mid}' cannot belong to multiple starting parties.",
                )
        assigned_party_members.update(spec.member_ids)
        party_loc_id = spec.location_id or start_loc.id
        if party_loc_id not in valid_loc_ids:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown starting location '{party_loc_id}' for starting NPC party.",
            )
        party_leader_id = spec.leader_id or spec.member_ids[0]
        if party_leader_id not in spec.member_ids:
            raise HTTPException(
                status_code=422,
                detail=f"Starting NPC party leader '{party_leader_id}' must be a member of that party.",
            )
        normalized_spec = spec.model_copy(
            update={"location_id": party_loc_id, "leader_id": party_leader_id}
        )
        normalized_npc_parties.append(normalized_spec)
        for mid in normalized_spec.member_ids:
            loc_map[mid] = party_loc_id

    for pid in start_party_ids:
        loc_map[pid] = start_loc.id

    # Pre-LLM validation for Mode 2 Step 3 starting routines (spoiler-safe spawn pool & clock check)
    spawn_pool_ids = {start_loc.id} | {
        loc.id for loc in world.locations if getattr(loc, "is_character_starting_location", False)
    }
    has_any_routine = bool(req.character_routines) or any(
        spec.routine is not None for spec in normalized_npc_parties
    )
    if has_any_routine:
        if not is_world_clock_parseable(world.global_rules.starting_timestamp):
            raise HTTPException(
                status_code=422,
                detail="Clock-driven routines require a world with a canonical YYYY-MM-DD HH:MM starting clock.",
            )
        if len(spawn_pool_ids) < 2:
            raise HTTPException(
                status_code=422,
                detail="Starting routines require at least 2 starting locations in this world.",
            )

    def _validate_api_starting_routine(routine_spec: Any) -> None:
        for entry in routine_spec.routine_entries:
            if entry.location_id not in valid_loc_ids:
                raise HTTPException(
                    status_code=422,
                    detail=f"Unknown starting routine location '{entry.location_id}'.",
                )
            if entry.location_id not in spawn_pool_ids:
                raise HTTPException(
                    status_code=403,
                    detail="Starting routine stops are restricted to character starting locations.",
                )

    for npc_spec in normalized_npc_parties:
        if npc_spec.routine is not None:
            _validate_api_starting_routine(npc_spec.routine)

    for r_cid, r_spec in (req.character_routines or {}).items():
        if r_cid not in all_char_ids:
            raise HTTPException(
                status_code=422,
                detail=f"Starting routine references non-participant character '{r_cid}'.",
            )
        if r_cid in assigned_party_members:
            raise HTTPException(
                status_code=422,
                detail=f"Character '{r_cid}' belongs to a starting party and cannot take a solo starting routine.",
            )
        _validate_api_starting_routine(r_spec)

    if req.start_focus == "character":
        focused_loc_id = loc_map.get(primary_char_id, start_loc.id)
        if focused_loc_id != start_loc.id:
            raise HTTPException(
                status_code=422,
                detail="Character Greeting requires the focused character to start in the same location as the player.",
            )

    opening_prose = req.opening_prose
    actor_id: str | None = None

    if req.start_focus == "world":
        actor_id = "__narrator__"
        world_starting_msg = (start_loc.starting_message or "").strip()
        if not world_starting_msg:
            world_starting_msg = f"*{start_loc.name} serves as the starting threshold. {start_loc.description}*"

        present_char_ids = [
            cid for cid in all_char_ids
            if loc_map.get(cid, start_loc.id) == start_loc.id
        ]
        present_npcs = [loaded_chars[cid] for cid in present_char_ids if cid in loaded_chars]

        if present_npcs:
            eff_actor, eff_clerk, _, _ = get_effective_user_model_settings(current_user.id)
            effective_prompts = repo.resolve_effective_prompts(user_id=current_user.id)
            prompt_tpl = effective_prompts.get(PROMPT_KEY_CLERK_WORLD_START_PLACEMENT)
            co_located_npc_parties = [
                p for p in normalized_npc_parties if p.location_id == start_loc.id
            ]
            staging_kwargs: dict[str, Any] = {
                "world": world,
                "location": start_loc,
                "participant_characters": present_npcs,
                "profile": eff_clerk,
                "prompt_template": prompt_tpl,
                "party_character_ids": start_party_ids,
                "timeout_seconds": 10.0,
            }
            if co_located_npc_parties:
                staging_kwargs["starting_npc_parties"] = co_located_npc_parties
            staging_text = await _resolve_facade_attr(
                "generate_clerk_starting_placement", generate_clerk_starting_placement
            )(**staging_kwargs)
            opening_prose = f"{world_starting_msg}{staging_text}".strip()
        else:
            opening_prose = world_starting_msg
    else:
        actor_id = primary_char_id

    try:
        camp = repo.create_campaign(
            name=req.name,
            world_id=req.world_id,
            character_id=primary_char_id,
            character_ids=all_char_ids,
            character_locations=loc_map,
            opening_prose=opening_prose,
            persona_id=req.persona_id,
            owner_id=current_user.id,
            actor_id=actor_id,
            start_focus=req.start_focus,
            skip_turn_0_cognition=True,
            start_in_party_character_ids=start_party_ids,
            starting_npc_parties=normalized_npc_parties,
            character_routines=req.character_routines,
            narrative_voice=req.narrative_voice,
        )
        return repo.get_campaign_state_bundle(camp.id, owner_id=current_user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ForbiddenMovementPlanError as exc:
        raise HTTPException(
            status_code=403,
            detail="Starting routine stops are restricted to character starting locations.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/campaigns/{campaign_id}/characters", response_model=CampaignStateBundle)
async def add_campaign_character(
    campaign_id: str,
    req: CampaignAddCharacterRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Add an additional character to a campaign with location, initial state, and optional movement plan."""
    async with campaign_turn_gate.lock_for(campaign_id):
        repo = _resolve_facade_attr("get_repo", get_repo)()
        fields_set = req.model_fields_set

        def _run() -> CampaignStateBundle:
            camp = repo.get_campaign(campaign_id, owner_id=current_user.id)
            if camp.active_leaf_turn_id:
                leaf_turn = repo.get_turn_node(camp.active_leaf_turn_id)
                _assert_parent_turn_finalized(leaf_turn)
            return repo.add_character_to_campaign(
                campaign_id=campaign_id,
                character_id=req.character_id,
                location_id=req.location_id,
                entry_mode=req.entry_mode,
                arc_objective_summary=req.arc_objective_summary,
                arc_objective_deadline=req.arc_objective_deadline,
                arc_objective_set=("arc_objective_summary" in fields_set),
                active_want=req.active_want,
                active_plan=req.active_plan,
                movement_plan_spec=(
                    req.movement_plan.model_dump() if req.movement_plan is not None else None
                ),
                owner_id=current_user.id,
            )

        try:
            return await asyncio.to_thread(_run)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Campaign, character, or location not found.") from exc
        except CharacterAlreadyInBranchError as exc:
            raise HTTPException(status_code=409, detail="Character is already active on this branch.") from exc
        except ForbiddenMovementPlanError as exc:
            raise HTTPException(
                status_code=403,
                detail="Secret locations, secret links, or link overrides require GM Mode.",
            ) from exc
        except ValueError as exc:
            msg = str(exc)
            if "archived or deleted" in msg:
                raise HTTPException(
                    status_code=400,
                    detail="Archived or deleted characters cannot be added to a campaign.",
                ) from exc
            if "does not belong to world" in msg:
                raise HTTPException(
                    status_code=422,
                    detail="Target location does not belong to this campaign's world.",
                ) from exc
            if "present_for_stay" in msg:
                raise HTTPException(
                    status_code=422,
                    detail="Continuous-stay context is only valid when placing a character in the current location.",
                ) from exc
            if "current room" in msg:
                raise HTTPException(
                    status_code=422,
                    detail="Off-screen movement plans cannot be assigned when placing a character in the current room.",
                ) from exc
            raise HTTPException(
                status_code=422,
                detail="Invalid character placement or movement plan request.",
            ) from exc


@router.delete("/api/campaigns/{campaign_id}/characters/{character_id}", response_model=CampaignStateBundle)
async def remove_campaign_character(
    campaign_id: str,
    character_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Undo adding a character on the active leaf turn before any subsequent turn advances."""
    async with campaign_turn_gate.lock_for(campaign_id):
        repo = _resolve_facade_attr("get_repo", get_repo)()

        def _run() -> CampaignStateBundle:
            camp = repo.get_campaign(campaign_id, owner_id=current_user.id)
            if camp.active_leaf_turn_id:
                leaf_turn = repo.get_turn_node(camp.active_leaf_turn_id)
                _assert_parent_turn_finalized(leaf_turn)
            return repo.remove_leaf_added_character(
                campaign_id=campaign_id,
                character_id=character_id,
                owner_id=current_user.id,
            )

        try:
            return await asyncio.to_thread(_run)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Campaign or character not found on active turn.") from exc
        except LeafCharacterRemovalForbiddenError as exc:
            raise HTTPException(
                status_code=409,
                detail="Only characters added on the active leaf turn can be removed.",
            ) from exc


@router.get("/api/campaigns/{campaign_id}/persona-state", response_model=PersonaTurnStateSnapshot | None)
def get_campaign_player_turn_state(
    campaign_id: str,
    turn_id: str | None = None,
    current_user: UserProfile = Depends(get_current_user),
) -> PersonaTurnStateSnapshot | None:
    """Retrieve player dynamic inventory & equipment for the campaign's active (or target) turn."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        camp = repo.get_campaign(campaign_id, owner_id=current_user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Campaign not found.") from exc
    target_turn_id = turn_id or camp.active_leaf_turn_id
    if not target_turn_id:
        return None
    if turn_id and not repo.turn_belongs_to_campaign(camp.id, target_turn_id):
        raise HTTPException(
            status_code=404,
            detail=f"Turn '{target_turn_id}' not found in campaign '{campaign_id}'.",
        )
    return repo.get_campaign_persona_turn_state(target_turn_id, campaign_id=camp.id)


@router.delete("/api/campaigns/{campaign_id}")
def delete_campaign(
    campaign_id: str,
    background_tasks: BackgroundTasks,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, str]:
    """Delete a campaign and its entire timeline, then prune any unreferenced pending_deletion characters and worlds."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        repo.delete_campaign(campaign_id, owner_id=current_user.id)
        background_tasks.add_task(run_entity_pruner)
        return {"status": "deleted", "campaign_id": campaign_id}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/campaigns/{campaign_id}/state", response_model=CampaignStateBundle)
def get_campaign_state(
    campaign_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    try:
        return _resolve_facade_attr("get_repo", get_repo)().get_campaign_state_bundle(
            campaign_id, owner_id=current_user.id
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/campaigns/{campaign_id}/checkout", response_model=CampaignStateBundle)
async def checkout_campaign_branch(
    campaign_id: str,
    req: BranchCheckoutRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    async with campaign_turn_gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().checkout_turn_branch,
                campaign_id,
                req.turn_id,
                owner_id=current_user.id,
            )
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/campaigns/{campaign_id}/location-override", response_model=CampaignStateBundle)
async def override_campaign_location(
    campaign_id: str,
    req: LocationOverrideRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Override the current active location on the leaf turn with party-aware movement semantics."""
    async with campaign_turn_gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().override_campaign_location,
                campaign_id,
                req.location_id,
                move_mode=req.move_mode,
                accompanying_character_ids=req.accompanying_character_ids,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Campaign or target location not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid location override parameters.") from exc


@router.post(
    "/api/campaigns/{campaign_id}/characters/{character_id}/location-override",
    response_model=CampaignStateBundle,
)
async def override_campaign_character_location(
    campaign_id: str,
    character_id: str,
    req: CharacterLocationOverrideRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Relocate a single campaign NPC in-place on the leaf turn without triggering arrival/visited side effects."""
    async with campaign_turn_gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().override_character_location,
                campaign_id,
                character_id,
                req.location_id,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Campaign, character, or location not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid character location override request.") from exc


@router.post(
    "/api/campaigns/{campaign_id}/characters/{character_id}/physical-state-override",
    response_model=CampaignStateBundle,
)
async def override_campaign_character_physical_state(
    campaign_id: str,
    character_id: str,
    req: PhysicalStateOverrideRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Override a participant NPC's physical stance and context in-place on the active leaf turn."""
    async with campaign_turn_gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().override_character_physical_state,
                campaign_id,
                character_id,
                physical_stance=req.physical_stance,
                physical_context=req.physical_context,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Campaign or character not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid character physical state override request.") from exc


@router.post(
    "/api/campaigns/{campaign_id}/characters/{character_id}/objective-override",
    response_model=CampaignStateBundle,
)
async def override_campaign_character_objective(
    campaign_id: str,
    character_id: str,
    req: CharacterObjectiveOverrideRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Override or clear a participant NPC's active Arc Objective in-place on the active leaf turn."""
    async with campaign_turn_gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().override_character_objective,
                campaign_id,
                character_id,
                summary=req.summary,
                deadline_cue=req.deadline_cue,
                clear=req.clear,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Campaign or character not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid character objective override request.") from exc


@router.post(
    "/api/campaigns/{campaign_id}/player-physical-state-override",
    response_model=CampaignStateBundle,
)
async def override_campaign_player_physical_state(
    campaign_id: str,
    req: PhysicalStateOverrideRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Override the player's physical stance and context in-place on the active leaf turn."""
    async with campaign_turn_gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().override_player_physical_state,
                campaign_id,
                physical_stance=req.physical_stance,
                physical_context=req.physical_context,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Campaign not found.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid player physical state override request.") from exc


@router.post("/api/campaigns/{campaign_id}/parties", response_model=CampaignStateBundle)
async def create_campaign_npc_party(
    campaign_id: str,
    req: PartyCreateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Create a co-located NPC-only party in-place on the active leaf turn."""
    async with campaign_turn_gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().create_npc_party,
                campaign_id,
                req.member_ids,
                name=req.name,
                shared_goal=req.shared_goal,
                movement_plan_spec=(
                    req.movement_plan.model_dump() if req.movement_plan is not None else None
                ),
                inherit_leader_movement_plan=req.inherit_leader_movement_plan,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Campaign not found.") from exc
        except ForbiddenMovementPlanError as exc:
            raise HTTPException(
                status_code=403,
                detail="Secret route targets or link overrides require GM Mode.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid NPC party creation request.") from exc


@router.patch(
    "/api/campaigns/{campaign_id}/parties/{party_id}/movement-plan",
    response_model=CampaignStateBundle,
)
async def update_campaign_party_movement_plan(
    campaign_id: str,
    party_id: str,
    req: MovementPlanUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Assign, replace, or clear an off-screen NPC party's movement plan."""
    async with campaign_turn_gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().update_party_movement_plan,
                campaign_id,
                party_id,
                clear=req.clear,
                mode=req.mode,
                target_location_ids=req.target_location_ids,
                routine_entries=req.routine_entries,
                loop=req.loop,
                dwell_minutes=req.dwell_minutes,
                unit_speed_modifier=req.unit_speed_modifier,
                known_secret_links=req.known_secret_links,
                bypass_blocked_links=req.bypass_blocked_links,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Campaign or party not found.") from exc
        except ForbiddenMovementPlanError as exc:
            raise HTTPException(
                status_code=403,
                detail="Secret route targets or link overrides require GM Mode.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail="Invalid party movement plan request.",
            ) from exc


@router.patch(
    "/api/campaigns/{campaign_id}/characters/{character_id}/movement-plan",
    response_model=CampaignStateBundle,
)
async def update_campaign_character_movement_plan(
    campaign_id: str,
    character_id: str,
    req: MovementPlanUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Assign, replace, or clear a solo NPC's off-screen movement plan."""
    async with campaign_turn_gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().update_character_movement_plan,
                campaign_id,
                character_id,
                clear=req.clear,
                mode=req.mode,
                target_location_ids=req.target_location_ids,
                routine_entries=req.routine_entries,
                loop=req.loop,
                dwell_minutes=req.dwell_minutes,
                unit_speed_modifier=req.unit_speed_modifier,
                known_secret_links=req.known_secret_links,
                bypass_blocked_links=req.bypass_blocked_links,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Campaign or character not found.") from exc
        except ForbiddenMovementPlanError as exc:
            raise HTTPException(
                status_code=403,
                detail="Secret route targets or link overrides require GM Mode.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail="Invalid character movement plan request.",
            ) from exc


@router.delete("/api/campaigns/{campaign_id}/parties/{party_id}", response_model=CampaignStateBundle)
async def delete_campaign_party(
    campaign_id: str,
    party_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Instant OOC disband of an NPC-only party (rejects player parties with 422)."""
    async with campaign_turn_gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().disband_party,
                campaign_id,
                party_id,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Campaign or party not found.") from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail="Player parties must be disbanded in-character via /party disband.",
            ) from exc


@router.patch("/api/campaigns/{campaign_id}/world-settings", response_model=CampaignStateBundle)
def update_campaign_world_settings(
    campaign_id: str,
    req: CampaignWorldSettingsPatchRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Update campaign-scoped world settings forward-only without modifying base worlds."""
    try:
        repo = _resolve_facade_attr("get_repo", get_repo)()
        existing = repo.get_campaign(campaign_id, owner_id=current_user.id).world_settings
        next_routing_mode = (
            req.routing_mode
            if req.routing_mode is not None
            else existing.routing_mode
        )
        if next_routing_mode in ("auto", "off"):
            next_pinned_rule_id = None
        elif req.pinned_routing_rule_id is not None:
            next_pinned_rule_id = req.pinned_routing_rule_id.strip() or None
        else:
            next_pinned_rule_id = existing.pinned_routing_rule_id
        next_settings = CampaignWorldSettings(
            describe_on_first_visit=(
                req.describe_on_first_visit
                if req.describe_on_first_visit is not None
                else existing.describe_on_first_visit
            ),
            unlock_lore=(
                req.unlock_lore
                if req.unlock_lore is not None
                else existing.unlock_lore
            ),
            auto_spawn_props_on_search_crit=(
                req.auto_spawn_props_on_search_crit
                if req.auto_spawn_props_on_search_crit is not None
                else existing.auto_spawn_props_on_search_crit
            ),
            auto_extract_party_routines=(
                req.auto_extract_party_routines
                if req.auto_extract_party_routines is not None
                else existing.auto_extract_party_routines
            ),
            narrative_voice=existing.narrative_voice,
            routing_mode=next_routing_mode,
            pinned_routing_rule_id=next_pinned_rule_id,
        )
        return repo.update_campaign_world_settings(
            campaign_id,
            next_settings,
            owner_id=current_user.id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/api/campaigns/{campaign_id}/movement-plan/suggest",
    response_model=MovementPlanSuggestResponse,
)
async def suggest_campaign_movement_plan(
    campaign_id: str,
    req: MovementPlanSuggestRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> MovementPlanSuggestResponse:
    """Draft a constrained Clerk movement/routine suggestion for an in-campaign party or solo NPC."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Campaign '{campaign_id}' not found.") from None

    valid_turn_ids = {t.id for t in bundle.active_branch_turns}
    try:
        world_rec = repo.get_world(
            bundle.campaign.world_id,
            owner_id=current_user.id,
            valid_turn_ids=valid_turn_ids,
            campaign_id=campaign_id,
        )
        full_locations = list(world_rec.locations)
        world_edges = list(world_rec.edges)
    except Exception:
        full_locations = list(bundle.visible_locations)
        world_edges = list(bundle.visible_edges)

    unlock_lore = bool(bundle.campaign.world_settings.unlock_lore)
    snap = bundle.current_world_snapshot
    if unlock_lore:
        allowed_locations = full_locations
    else:
        rev_ids = set(snap.revealed_edge_ids or ())
        rev_pairs = resolve_revealed_edge_pairs(world_edges, rev_ids)
        start_id = next(
            (loc.id for loc in full_locations if loc.is_starting_location),
            full_locations[0].id if full_locations else bundle.active_location.id,
        )
        reachable_ids = compute_non_secret_reachable_location_ids(
            full_locations,
            world_edges,
            start_location_id=start_id,
            revealed_edge_ids=rev_ids,
            revealed_edge_pairs=rev_pairs,
            visited_location_ids=snap.visited_location_ids or (),
            current_location_id=bundle.active_location.id,
        )
        allowed_locations = [loc for loc in full_locations if loc.id in reachable_ids]

    allowed_ids = {loc.id for loc in allowed_locations}
    if not allowed_locations:
        raise HTTPException(status_code=422, detail="No routable locations available on this branch.")

    unit_name = (req.unit_name or "").strip()
    start_loc_id = (req.start_location_id or "").strip() or None
    shared_goal = (req.shared_goal or "").strip() or None
    char_summaries: list[str] = []

    if req.unit_kind == "party":
        party_obj = next(
            (p for p in (snap.parties or []) if req.unit_id and p.id == req.unit_id),
            None,
        )
        if req.unit_id and party_obj is None:
            raise HTTPException(status_code=404, detail=f"Party '{req.unit_id}' not found on current turn.")
        if party_obj is not None and USER_PARTY_MEMBER_ID in party_obj.member_ids:
            raise HTTPException(status_code=422, detail="Cannot generate an autonomous route for the player's party.")
        eff_members = (
            list(party_obj.member_ids)
            if party_obj is not None
            else [
                m
                for m in req.member_ids
                if m != USER_PARTY_MEMBER_ID and m in bundle.character_records
            ]
        )
        if party_obj is not None:
            unit_name = unit_name or party_obj.name or default_party_name(
                party_obj.member_ids,
                {cid: c.name for cid, c in bundle.character_records.items()},
            )
            if not start_loc_id and party_obj.location_id in allowed_ids:
                start_loc_id = party_obj.location_id
            shared_goal = shared_goal or party_obj.shared_goal
        for mid in eff_members:
            ch = bundle.character_records.get(mid)
            if ch is not None:
                char_summaries.append(f"{ch.name}: {ch.tagline or ch.core_persona[:140]}")
        unit_name = unit_name or default_party_name(
            eff_members, {cid: c.name for cid, c in bundle.character_records.items()}
        )
    else:
        cid = (req.unit_id or "").strip()
        ch = bundle.character_records.get(cid)
        if ch is None and cid:
            try:
                ch = repo.get_character(cid, owner_id=current_user.id)
            except KeyError as exc:
                raise HTTPException(
                    status_code=404,
                    detail=f"Character '{cid}' not found.",
                ) from exc
            if ch.pending_deletion:
                raise HTTPException(
                    status_code=400,
                    detail="Archived or deleted characters cannot be routed.",
                )
        if ch is not None:
            c_party = find_member_party(snap.parties or [], ch.id)
            if c_party is not None and USER_PARTY_MEMBER_ID in c_party.member_ids:
                raise HTTPException(
                    status_code=422,
                    detail="Cannot generate an autonomous route for a player-party companion.",
                )
            unit_name = unit_name or ch.name
            char_summaries.append(f"{ch.name}: {ch.tagline or ch.core_persona[:160]}")
        st = bundle.character_states.get(cid)
        if not start_loc_id and st is not None and st.current_location_id in allowed_ids:
            start_loc_id = st.current_location_id
        unit_name = unit_name or cid or "Traveler"

    world_ts = snap.world_timestamp
    clock_parseable = is_world_clock_parseable(world_ts)
    eff = _resolve_facade_attr("resolve_effective_models", resolve_effective_models)(current_user.id)
    eff_prompts = repo.resolve_effective_prompts(user_id=current_user.id, campaign_id=campaign_id)
    origin_tab_id = relay_tab_context.get()
    user_tok = relay_user_context.set(current_user.id)
    tab_tok = relay_tab_context.set(origin_tab_id)
    try:
        res = await suggest_unit_movement_plan(
            unit_kind=req.unit_kind,
            unit_name=unit_name,
            character_summaries=char_summaries,
            allowed_locations=allowed_locations,
            edges=world_edges,
            start_location_id=start_loc_id if start_loc_id in allowed_ids else None,
            shared_goal=shared_goal,
            world_timestamp=world_ts,
            preferred_mode=req.preferred_mode,
            user_hint=req.hint,
            clerk_profile=eff.clerk,
            prompt_template=eff_prompts.get("movement_plan_suggest_system"),
        )
        return MovementPlanSuggestResponse(
            mode=res.mode,
            routine_entries=res.routine_entries,
            target_location_ids=res.target_location_ids,
            loop=res.loop,
            dwell_minutes=res.dwell_minutes,
            unit_speed_modifier=res.unit_speed_modifier,
            rationale=res.rationale,
            clock_parseable=clock_parseable,
        )
    except RelayUnavailableError:
        raise HTTPException(status_code=503, detail=_RELAY_ERROR_MESSAGES["relay_unavailable"]) from None
    except RelayRemoteError as exc:
        raise HTTPException(
            status_code=502,
            detail=_RELAY_ERROR_MESSAGES.get(exc.code, _RELAY_ERROR_MESSAGES["inference_failed"]),
        ) from None
    except ContentFilterBlockedError:
        raise HTTPException(status_code=422, detail="Route suggestion was blocked by content safety filters.") from None
    except ValueError:
        raise HTTPException(status_code=422, detail="Unable to build route suggestion from available locations.") from None
    except Exception:
        raise HTTPException(
            status_code=502,
            detail="Clerk could not suggest a route right now. Check your model provider and try again.",
        ) from None
    finally:
        relay_tab_context.reset(tab_tok)
        relay_user_context.reset(user_tok)


@router.post("/api/campaigns/{campaign_id}/item-equip", response_model=CampaignStateBundle)
def toggle_campaign_item_equip(
    campaign_id: str,
    req: ItemEquipToggleRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Equip, unequip, remove, add, or update an item for a character on the active leaf turn (applies next turn)."""
    fields_set = req.model_fields_set
    try:
        return _resolve_facade_attr("get_repo", get_repo)().toggle_campaign_item_equip(
            campaign_id,
            item=req.item,
            item_id=req.item_id,
            action=req.action,
            target=req.target,
            character_id=req.character_id,
            new_name=req.new_name if "new_name" in fields_set else UNSET,
            note=req.note if "note" in fields_set else UNSET,
            flags=req.flags if "flags" in fields_set else UNSET,
            lore_id=req.lore_id if "lore_id" in fields_set else UNSET,
            owner_id=current_user.id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/campaigns/{campaign_id}/characters/{character_id}/memories", response_model=CampaignStateBundle)
async def update_campaign_character_memories(
    campaign_id: str,
    character_id: str,
    req: CampaignCharacterMemoriesUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Update campaign-scoped memory shards for a character (applies from next turn onwards)."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        campaign = repo.get_campaign(
            campaign_id,
            owner_id=current_user.id,
        )
        participants = campaign.participant_character_ids or [campaign.character_id]
        if character_id != campaign.character_id and character_id not in participants:
            raise HTTPException(
                status_code=400,
                detail=f"Character '{character_id}' is not a participant in campaign '{campaign_id}'.",
            )
        return await repo.aupdate_campaign_character_memories(
            campaign_id,
            character_id,
            memory_shards=req.memory_shards,
            owner_id=current_user.id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/api/campaigns/{campaign_id}/turns/last", response_model=CampaignStateBundle)
async def delete_campaign_last_turn(
    campaign_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Delete the active leaf turn (and its childless same-prompt swipes) without affecting sibling or descendant branches."""
    async with campaign_turn_gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().delete_last_turn,
                campaign_id,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ChapterBoundaryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/api/campaigns/{campaign_id}/turns/{turn_id}", response_model=CampaignStateBundle)
async def delete_campaign_turn(
    campaign_id: str,
    turn_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Delete the specified leaf turn (and its childless same-prompt swipes) without affecting sibling or descendant branches."""
    async with campaign_turn_gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().delete_last_turn,
                campaign_id,
                turn_id=turn_id,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ChapterBoundaryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch(
    "/api/campaigns/{campaign_id}/turns/{turn_id}/bookmark",
    response_model=TurnNodeRecord,
)
def update_campaign_turn_bookmark(
    campaign_id: str,
    turn_id: str,
    req: TurnBookmarkUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> TurnNodeRecord:
    """Toggle bookmark state and/or update a non-context-injected note on an eligible turn."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    fields_set = req.model_fields_set
    try:
        return repo.update_turn_bookmark(
            campaign_id,
            turn_id,
            is_bookmarked=(
                req.is_bookmarked
                if "is_bookmarked" in fields_set and req.is_bookmarked is not None
                else UNSET
            ),
            user_note=req.user_note if "user_note" in fields_set else UNSET,
            owner_id=current_user.id,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=404, detail="Campaign or turn not found."
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post(
    "/api/campaigns/{campaign_id}/turns/{turn_id}/bookmark-summary",
    response_model=TurnBookmarkSummaryResponse,
)
async def summarize_campaign_turn_for_bookmark(
    campaign_id: str,
    turn_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> TurnBookmarkSummaryResponse:
    """Use the Clerk model to produce a 1-sentence bookmark summary with parent-turn context."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        campaign = repo.get_campaign(campaign_id, owner_id=current_user.id)
        turn = repo.get_turn_node(turn_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=404, detail="Campaign or turn not found."
        ) from exc

    if turn.campaign_id != campaign.id:
        raise HTTPException(
            status_code=404, detail="Campaign or turn not found."
        )
    if turn.depth_index == 0:
        raise HTTPException(status_code=400, detail="Turn #0 cannot be bookmarked.")
    if turn.actor_id == "__arrival__":
        raise HTTPException(
            status_code=400, detail="Map-move turns cannot be bookmarked."
        )

    previous_turn: TurnNodeRecord | None = None
    if turn.parent_turn_id:
        try:
            candidate_prev = repo.get_turn_node(turn.parent_turn_id)
            if candidate_prev.campaign_id == campaign.id:
                previous_turn = candidate_prev
        except KeyError:
            previous_turn = None

    participant_ids = list(
        dict.fromkeys(
            [
                campaign.character_id,
                *(campaign.participant_character_ids or []),
                *(
                    [turn.actor_id]
                    if turn.actor_id
                    not in ("__narrator__", "__arrival__", "__solo__")
                    else []
                ),
            ]
        )
    )
    characters: list[CharacterRecord] = []
    character_name_map: dict[str, str] = {}
    for cid in participant_ids:
        try:
            char_rec = repo.get_character(cid, campaign_id=campaign.id)
            characters.append(char_rec)
            character_name_map[cid] = char_rec.name
        except KeyError:
            continue

    location_name: str | None = None
    try:
        location_name = repo.get_location(
            turn.world_snapshot.active_location_id, campaign_id=campaign.id
        ).name
    except KeyError:
        location_name = None

    previous_location_name: str | None = None
    if previous_turn is not None:
        try:
            previous_location_name = repo.get_location(
                previous_turn.world_snapshot.active_location_id,
                campaign_id=campaign.id,
            ).name
        except KeyError:
            previous_location_name = None

    _, eff_clerk, _, _ = _resolve_facade_attr(
        "get_effective_user_model_settings", get_effective_user_model_settings
    )(current_user.id)
    effective_prompts = repo.resolve_effective_prompts(
        user_id=current_user.id, campaign_id=campaign.id
    )
    prompt_tpl = effective_prompts.get(PROMPT_KEY_CLERK_BOOKMARK_SUMMARY)

    try:
        summary = await _resolve_facade_attr(
            "summarize_turn_for_bookmark", summarize_turn_for_bookmark
        )(
            turn,
            previous_turn=previous_turn,
            characters=characters,
            character_name_map=character_name_map,
            location_name=location_name,
            previous_location_name=previous_location_name,
            profile=eff_clerk,
            prompt_template=prompt_tpl,
        )
    except Exception as exc:
        logger.exception(
            "Failed to generate Clerk bookmark summary for campaign=%s turn=%s",
            sanitize_log_value(campaign_id),
            sanitize_log_value(turn_id),
        )
        raise HTTPException(
            status_code=502,
            detail="Failed to summarize turn with Clerk model.",
        ) from exc

    return TurnBookmarkSummaryResponse(summary=summary)
