"""Campaign creation validation helpers extracted from crud_and_state router."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from fastapi import HTTPException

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
) -> tuple[list[str], set[str], list[StartingNpcPartySpec]]:
    """Validate and normalize player/NPC starting parties for campaign creation."""
    all_char_set = set(all_char_ids)
    start_party_ids = [
        cid for cid in dict.fromkeys(start_in_party_character_ids or []) if cid in all_char_set
    ]
    assigned_party_members: set[str] = set(start_party_ids)
    normalized_npc_parties: list[StartingNpcPartySpec] = []
    for spec in starting_npc_parties or []:
        for mid in spec.member_ids:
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

    primary_char_id = (
        req.focus_character_id
        or req.character_id
        or (req.character_ids[0] if req.character_ids else None)
    )
    all_char_ids = list(dict.fromkeys(req.character_ids or []))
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
