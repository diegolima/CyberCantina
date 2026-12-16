"""Campaign creation validation helpers extracted from crud_and_state router."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from fastapi import HTTPException

from app.db.repos.base import ForbiddenMovementPlanError
from app.db.repos.campaign_routine_helpers import validate_campaign_starting_routines
from app.dependencies import get_effective_user_model_settings
from app.prompts.defaults import PROMPT_KEY_CLERK_WORLD_START_PLACEMENT
from app.schemas.character import CharacterRecord
from app.schemas.party import StartingNpcPartySpec
from app.schemas.world import LocationNode, WorldRecord


def validate_create_campaign_starting_parties(
    *,
    all_char_ids: Sequence[str],
    valid_loc_ids: set[str],
    default_loc_id: str,
    start_in_party_character_ids: Sequence[str] | None,
    starting_npc_parties: Sequence[StartingNpcPartySpec] | None,
    loc_map: dict[str, str],
    initial_pov_character_id: str | None = None,
) -> tuple[list[str], set[str], list[StartingNpcPartySpec]]:
    """Validate and normalize player/NPC starting parties for campaign creation."""
    all_char_set = set(all_char_ids)
    start_party_ids = [
        cid
        for cid in dict.fromkeys(start_in_party_character_ids or [])
        if cid in all_char_set and cid != initial_pov_character_id
    ]
    assigned_party_members: set[str] = set(start_party_ids)
    normalized_npc_parties: list[StartingNpcPartySpec] = []
    for spec in starting_npc_parties or []:
        for mid in spec.member_ids:
            if initial_pov_character_id and mid == initial_pov_character_id:
                raise HTTPException(
                    status_code=422,
                    detail="The starting POV character cannot belong to an autonomous starting NPC party.",
                )
            if mid not in all_char_set:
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
        party_loc_id = spec.location_id or default_loc_id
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
        loc_map[pid] = default_loc_id
    return start_party_ids, assigned_party_members, normalized_npc_parties


def resolve_create_campaign_participants(
    *,
    repo: Any,
    req: Any,
    owner_id: str,
) -> tuple[
    WorldRecord,
    LocationNode,
    set[str],
    str | None,
    list[str],
    dict[str, CharacterRecord],
    dict[str, str],
    int,
]:
    """Validate world/character inputs and merge auto-included world_bundled cast for campaign creation."""
    try:
        world = repo.get_world(req.world_id, owner_id=owner_id)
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

    clean_persona_id = (getattr(req, "persona_id", None) or "").strip() or None
    clean_initial_pov = (getattr(req, "initial_pov_character_id", None) or "").strip() or None
    if clean_persona_id and clean_initial_pov:
        raise HTTPException(
            status_code=422,
            detail="Cannot combine persona_id and initial_pov_character_id when creating a campaign.",
        )

    primary_char_id = (
        req.focus_character_id
        or req.character_id
        or (req.character_ids[0] if req.character_ids else clean_initial_pov)
    )
    all_char_ids = list(dict.fromkeys(req.character_ids or []))
    if clean_initial_pov and clean_initial_pov not in all_char_ids:
        all_char_ids.insert(0, clean_initial_pov)
    if primary_char_id and primary_char_id not in all_char_ids:
        all_char_ids.insert(0, primary_char_id)
    if req.character_id and req.character_id not in all_char_ids:
        all_char_ids.append(req.character_id)

    bundled_cast: list[CharacterRecord] = (
        repo.list_world_cast(world.id, owner_id=owner_id) if req.include_world_cast else []
    )
    if not primary_char_id and not bundled_cast:
        raise HTTPException(
            status_code=400,
            detail="At least one character must be selected for the campaign.",
        )

    loaded_chars: dict[str, CharacterRecord] = {}
    for cid in all_char_ids:
        try:
            char_rec = repo.get_character(cid, owner_id=owner_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Character not found.") from exc
        if char_rec.pending_deletion:
            raise HTTPException(
                status_code=400,
                detail="Archived or deleted characters cannot be used to start a new campaign.",
            )
        if char_rec.character_scope == "campaign_persona":
            raise HTTPException(
                status_code=422,
                detail="Campaign-scoped persona actors cannot be selected as cast characters.",
            )
        loaded_chars[cid] = char_rec

    selected_library_count = sum(
        1 for c in loaded_chars.values() if c.character_scope != "world_bundled"
    )

    valid_loc_ids = {loc.id for loc in world.locations}
    raw_loc_map = dict(req.character_locations or {})
    for cid, lid in raw_loc_map.items():
        if lid not in valid_loc_ids:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown starting location '{lid}' for character '{cid}'.",
            )
    for bc in bundled_cast:
        loaded_chars.setdefault(bc.id, bc)
        if bc.id not in all_char_ids:
            all_char_ids.append(bc.id)

    loc_map = {cid: lid for cid, lid in raw_loc_map.items() if cid in all_char_ids}
    for bc in bundled_cast:
        if bc.id not in loc_map:
            loc_map[bc.id] = (
                bc.default_starting_location_id
                if bc.default_starting_location_id in valid_loc_ids
                else start_loc.id
            )
    return (
        world,
        start_loc,
        valid_loc_ids,
        primary_char_id,
        all_char_ids,
        loaded_chars,
        loc_map,
        selected_library_count,
    )


def validate_campaign_routines_or_http(
    *,
    world: WorldRecord,
    player_loc_id: str,
    all_char_ids: Sequence[str],
    assigned_party_members: set[str],
    normalized_npc_parties: Sequence[StartingNpcPartySpec],
    character_routines: Any,
    loaded_chars: dict[str, CharacterRecord],
) -> None:
    """Validate campaign starting routines and translate errors into curated HTTP responses."""
    try:
        validate_campaign_starting_routines(
            world=world,
            player_loc_id=player_loc_id,
            all_char_ids=list(all_char_ids),
            assigned_party_members=assigned_party_members,
            normalized_npc_parties=list(normalized_npc_parties),
            character_routines=character_routines,
            characters_by_id=loaded_chars,
        )
    except ForbiddenMovementPlanError as exc:
        raise HTTPException(
            status_code=403,
            detail="Starting routine stops cannot target undiscovered secret locations.",
        ) from exc
    except ValueError as exc:
        msg = str(exc)
        if "canonical" in msg:
            detail = "Clock-driven routines require a world with a canonical YYYY-MM-DD HH:MM starting clock."
        elif "at least 2" in msg:
            detail = "Starting routines require at least 2 reachable locations in this world."
        elif "starting party" in msg:
            detail = "Characters belonging to a starting party cannot take a solo starting routine."
        elif "non-participant" in msg:
            detail = "Starting routine references a character not included in this campaign."
        elif "Unknown starting routine" in msg:
            detail = "Starting routine references an unknown location in this world."
        else:
            detail = "Invalid starting routine configuration."
        raise HTTPException(status_code=422, detail=detail) from exc


async def resolve_create_campaign_opening(
    *,
    repo: Any,
    req: Any,
    owner_id: str,
    world: WorldRecord,
    player_start_loc: LocationNode,
    primary_char_id: str | None,
    clean_initial_pov: str | None,
    all_char_ids: Sequence[str],
    loaded_chars: dict[str, CharacterRecord],
    loc_map: dict[str, str],
    start_party_ids: Sequence[str],
    normalized_npc_parties: Sequence[StartingNpcPartySpec],
    staging_fn: Any,
) -> tuple[str, str | None, str | None]:
    """Compute effective start_focus, actor_id, and staged Turn-0 opening prose."""
    self_controlled_primary = bool(
        clean_initial_pov is not None and primary_char_id == clean_initial_pov
    )
    effective_start_focus = (
        "world"
        if (primary_char_id is None or self_controlled_primary)
        else req.start_focus
    )
    if effective_start_focus == "character" and primary_char_id is not None:
        focused_loc_id = loc_map.get(primary_char_id, player_start_loc.id)
        if focused_loc_id != player_start_loc.id:
            raise HTTPException(
                status_code=422,
                detail="Character Greeting requires the focused character to start in the same location as the player.",
            )

    if effective_start_focus != "world":
        return effective_start_focus, primary_char_id, req.opening_prose

    world_starting_msg = (player_start_loc.starting_message or "").strip()
    if not world_starting_msg:
        world_starting_msg = (
            f"*{player_start_loc.name} serves as the starting threshold. {player_start_loc.description}*"
        )
    present_char_ids = [
        cid
        for cid in all_char_ids
        if cid != clean_initial_pov
        and loc_map.get(cid, player_start_loc.id) == player_start_loc.id
    ]
    present_npcs = [loaded_chars[cid] for cid in present_char_ids if cid in loaded_chars]
    if not present_npcs:
        return effective_start_focus, "__narrator__", world_starting_msg

    _eff_actor, eff_clerk, _, _ = get_effective_user_model_settings(owner_id)
    effective_prompts = repo.resolve_effective_prompts(user_id=owner_id)
    prompt_tpl = effective_prompts.get(PROMPT_KEY_CLERK_WORLD_START_PLACEMENT)
    co_located_npc_parties = [
        p for p in normalized_npc_parties if p.location_id == player_start_loc.id
    ]
    staging_kwargs: dict[str, Any] = {
        "world": world,
        "location": player_start_loc,
        "participant_characters": present_npcs,
        "profile": eff_clerk,
        "prompt_template": prompt_tpl,
        "party_character_ids": list(start_party_ids),
        "timeout_seconds": 10.0,
    }
    if co_located_npc_parties:
        staging_kwargs["starting_npc_parties"] = co_located_npc_parties
    staging_text = await staging_fn(**staging_kwargs)
    return effective_start_focus, "__narrator__", f"{world_starting_msg}{staging_text}".strip()
