"""Campaign linked-location, edge distance, map layout, and lore endpoints."""

from __future__ import annotations

import asyncio

from app.auth import get_current_user
from app.db.repository import UNSET
from app.dependencies import get_repo
from app.routers.campaign_routes.guards import (
    campaign_error_boundary,
    owned_campaign_turn_lock,
)
from app.schemas.auth import UserProfile
from app.schemas.turn import (
    CampaignMapUpdatePayload,
    CampaignStateBundle,
)
from app.schemas.world import (
    CampaignContainerLoreUpdatePayload,
    CampaignLocationLoreUpdatePayload,
    CampaignLocationPropsUpdatePayload,
)
from fastapi import Depends
from app.routers.campaign_routes.schemas_and_gate import (
    CampaignEdgeBranchLockRequest,
    CampaignEdgeCreateRequest,
    CampaignEdgeDistanceUpdateRequest,
    CampaignEdgeRevealRequest,
    CampaignLoreRevealRequest,
    CampaignMajorEventUpdateRequest,
    CampaignPlayerAccessUpdateRequest,
    CampaignPropRevealRequest,
    CampaignPropTransferRequest,
    CampaignWorldLoreEntryUpsertRequest,
    CampaignWorldLoreEntryUpsertResponse,
    CampaignWorldLoreUpdateRequest,
    LinkedLocationCreateRequest,
    PartyLocationOverrideRequest,
    _resolve_facade_attr,
    router,
)

@router.post("/api/campaigns/{campaign_id}/locations", response_model=CampaignStateBundle)
def create_campaign_linked_location(
    campaign_id: str,
    req: LinkedLocationCreateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Manually create a new location linked to an existing one (bound to the active timeline)."""
    with campaign_error_boundary(
        not_found_detail="Campaign or source location not found.",
        bad_request_detail="Invalid linked location request.",
    ):
        return _resolve_facade_attr("get_repo", get_repo)().create_linked_location(
            campaign_id,
            from_location_id=req.from_location_id,
            name=req.name,
            description=req.description,
            environmental_tags=req.environmental_tags,
            compass_direction=req.compass_direction,
            distance_meters=req.distance_meters,
            owner_id=current_user.id,
        )


@router.post("/api/campaigns/{campaign_id}/edges", response_model=CampaignStateBundle)
def connect_campaign_locations(
    campaign_id: str,
    req: CampaignEdgeCreateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Connect two existing map locations on the campaign's active timeline."""
    with campaign_error_boundary(
        not_found_detail="Campaign or location not found.",
        bad_request_detail="Invalid location link request.",
    ):
        return _resolve_facade_attr("get_repo", get_repo)().connect_campaign_locations(
            campaign_id,
            from_location_id=req.from_location_id,
            to_location_id=req.to_location_id,
            direction_label=req.direction_label,
            compass_direction=req.compass_direction,
            distance_meters=req.distance_meters,
            bidirectional=req.bidirectional,
            speed_modifier=req.speed_modifier,
            travel_mode=req.travel_mode,
            obstacles=req.obstacles,
            is_blocked=req.is_blocked,
            is_secret=req.is_secret,
            distance_mode=req.distance_mode,
            is_vertical=req.is_vertical,
            owner_id=current_user.id,
        )


@router.patch("/api/campaigns/{campaign_id}/edges/{edge_id}", response_model=CampaignStateBundle)
def update_campaign_edge_distance(
    campaign_id: str,
    edge_id: str,
    req: CampaignEdgeDistanceUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Update link properties of an existing edge on the active timeline."""
    with campaign_error_boundary(
        not_found_detail="Campaign or link edge not found.",
        bad_request_detail="Invalid link update request.",
    ):
        return _resolve_facade_attr("get_repo", get_repo)().update_campaign_edge(
            campaign_id,
            edge_id=edge_id,
            distance_meters=req.distance_meters,
            speed_modifier=req.speed_modifier,
            travel_mode=req.travel_mode,
            travel_mode_provided="travel_mode" in req.model_fields_set,
            obstacles=req.obstacles,
            is_blocked=req.is_blocked,
            reciprocal_is_blocked=req.reciprocal_is_blocked,
            is_secret=req.is_secret,
            distance_mode=req.distance_mode,
            is_vertical=req.is_vertical,
            direction_label=req.direction_label,
            reciprocal_direction_label=req.reciprocal_direction_label,
            update_reciprocal=req.update_reciprocal,
            owner_id=current_user.id,
        )


@router.post(
    "/api/campaigns/{campaign_id}/edges/{edge_id}/reveal",
    response_model=CampaignStateBundle,
)
def toggle_campaign_edge_reveal(
    campaign_id: str,
    edge_id: str,
    req: CampaignEdgeRevealRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Manually reveal or hide a secret link pair on the active branch (requires GM Mode)."""
    with campaign_error_boundary(
        not_found_detail="Campaign or link edge not found.",
        bad_request_detail="Invalid edge reveal request.",
    ):
        return _resolve_facade_attr("get_repo", get_repo)().toggle_campaign_edge_reveal(
            campaign_id,
            edge_id,
            revealed=req.revealed,
            owner_id=current_user.id,
        )


@router.delete("/api/campaigns/{campaign_id}/edges/{edge_id}", response_model=CampaignStateBundle)
def remove_campaign_edge(
    campaign_id: str,
    edge_id: str,
    remove_reciprocal: bool = True,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Remove a link on the active timeline, ensuring each location retains at least one connection."""
    with campaign_error_boundary(
        not_found_detail="Campaign or link edge not found.",
        bad_request_detail="Cannot remove link from campaign map.",
    ):
        return _resolve_facade_attr("get_repo", get_repo)().remove_campaign_edge(
            campaign_id,
            edge_id=edge_id,
            remove_reciprocal=remove_reciprocal,
            owner_id=current_user.id,
        )


@router.put("/api/campaigns/{campaign_id}/map", response_model=CampaignStateBundle)
def update_campaign_map(
    campaign_id: str,
    req: CampaignMapUpdatePayload,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Atomically save staged map changes on the active campaign branch with safety validation."""
    with campaign_error_boundary(
        not_found_detail="Campaign not found.",
        bad_request_detail="Invalid map update payload.",
    ):
        return _resolve_facade_attr("get_repo", get_repo)().update_campaign_map(
            campaign_id,
            req,
            owner_id=current_user.id,
        )


@router.put(
    "/api/campaigns/{campaign_id}/lore",
    response_model=CampaignStateBundle,
)
async def update_campaign_world_lore(
    campaign_id: str,
    req: CampaignWorldLoreUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Update branch-safe campaign-scoped Copy-on-Write World Codex lore entries (requires GM Mode)."""
    with campaign_error_boundary(
        not_found_detail="Campaign not found.",
        bad_request_detail="Invalid world lore update request.",
    ):
        return await _resolve_facade_attr("get_repo", get_repo)().aupdate_campaign_world_lore(
            campaign_id,
            req.lore_nodes,
            owner_id=current_user.id,
        )


@router.post(
    "/api/campaigns/{campaign_id}/lore/entries",
    response_model=CampaignWorldLoreEntryUpsertResponse,
)
async def upsert_campaign_world_lore_entry(
    campaign_id: str,
    req: CampaignWorldLoreEntryUpsertRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignWorldLoreEntryUpsertResponse:
    """Append a new campaign World Codex entry or update an existing one (base-world overwrite requires GM Mode)."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    with campaign_error_boundary(
        not_found_detail="Campaign or lore entry not found.",
        bad_request_detail="Invalid lore entry update request.",
    ):
        bundle, saved_lore_id = await repo.aupsert_campaign_world_lore_entry(
            campaign_id,
            req.draft,
            replace_lore_id=req.replace_lore_id,
            owner_id=current_user.id,
        )

    updated_proposal = None
    if req.proposal_id:
        updated_proposal = repo.update_gm_proposal_status(
            campaign_id,
            req.proposal_id,
            "confirmed",
            saved_lore_id=saved_lore_id,
            replace_lore_id=req.replace_lore_id,
            final_draft=req.draft,
        )

    return CampaignWorldLoreEntryUpsertResponse(
        bundle=bundle,
        saved_lore_id=saved_lore_id,
        proposal=updated_proposal,
    )


@router.post(
    "/api/campaigns/{campaign_id}/lore/{lore_id}/reveal",
    response_model=CampaignStateBundle,
)
def toggle_campaign_lore_reveal(
    campaign_id: str,
    lore_id: str,
    req: CampaignLoreRevealRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Manually mark a location or container secret lore entry revealed or hidden on the active branch (requires GM Mode)."""
    with campaign_error_boundary(
        not_found_detail="Campaign or lore entry not found.",
        bad_request_detail="Invalid lore reveal request.",
    ):
        return _resolve_facade_attr("get_repo", get_repo)().toggle_campaign_lore_reveal(
            campaign_id,
            lore_id,
            revealed=req.revealed,
            owner_id=current_user.id,
        )


@router.patch(
    "/api/campaigns/{campaign_id}/major-events/{turn_id}",
    response_model=CampaignStateBundle,
)
async def update_campaign_major_event(
    campaign_id: str,
    turn_id: str,
    req: CampaignMajorEventUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Edit a World or Location Major Event directly from the Story Major Events tab (requires GM Mode)."""
    with campaign_error_boundary(
        not_found_detail="Campaign or major event not found.",
        bad_request_detail="Invalid major event update request.",
    ):
        if "event_timestamp" in req.model_fields_set:
            return await _resolve_facade_attr("get_repo", get_repo)().aupdate_campaign_major_event(
                campaign_id,
                turn_id,
                title=req.title,
                summary=req.summary,
                keywords=req.keywords,
                event_timestamp=req.event_timestamp,
                updated_description=req.updated_description,
                environmental_tags=req.environmental_tags,
                owner_id=current_user.id,
            )
        return await _resolve_facade_attr("get_repo", get_repo)().aupdate_campaign_major_event(
            campaign_id,
            turn_id,
            title=req.title,
            summary=req.summary,
            keywords=req.keywords,
            updated_description=req.updated_description,
            environmental_tags=req.environmental_tags,
            owner_id=current_user.id,
        )


@router.delete(
    "/api/campaigns/{campaign_id}/major-events/{turn_id}",
    response_model=CampaignStateBundle,
)
def delete_campaign_major_event(
    campaign_id: str,
    turn_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Delete a World Major Event or delete & revert a Location Major Event (requires GM Mode)."""
    with campaign_error_boundary(
        not_found_detail="Campaign or major event not found.",
        bad_request_detail="Invalid major event delete request.",
    ):
        return _resolve_facade_attr("get_repo", get_repo)().delete_campaign_major_event(
            campaign_id,
            turn_id,
            owner_id=current_user.id,
        )


@router.put(
    "/api/campaigns/{campaign_id}/locations/{location_id}/lore",
    response_model=CampaignStateBundle,
)
async def update_campaign_location_lore(
    campaign_id: str,
    location_id: str,
    req: CampaignLocationLoreUpdatePayload,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Update campaign-scoped Copy-on-Write lore entries for a visible location (requires GM Mode)."""
    with campaign_error_boundary(
        not_found_detail="Campaign or location not found.",
        bad_request_detail="Invalid location lore update request.",
    ):
        return await _resolve_facade_attr("get_repo", get_repo)().aupdate_campaign_location_lore(
            campaign_id,
            location_id,
            req.lore_nodes,
            owner_id=current_user.id,
        )


@router.put(
    "/api/campaigns/{campaign_id}/containers/{container_id}/lore",
    response_model=CampaignStateBundle,
)
async def update_campaign_container_lore(
    campaign_id: str,
    container_id: str,
    req: CampaignContainerLoreUpdatePayload,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Update campaign-scoped Copy-on-Write lore entries for a Level 1 container (requires GM Mode)."""
    with campaign_error_boundary(
        not_found_detail="Campaign or container not found.",
        bad_request_detail="Invalid container lore update request.",
    ):
        return await _resolve_facade_attr("get_repo", get_repo)().aupdate_campaign_container_lore(
            campaign_id,
            container_id,
            req.lore_nodes,
            owner_id=current_user.id,
        )


@router.put(
    "/api/campaigns/{campaign_id}/locations/{location_id}/props",
    response_model=CampaignStateBundle,
)
def update_campaign_location_props(
    campaign_id: str,
    location_id: str,
    req: CampaignLocationPropsUpdatePayload,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Replace portable props for a Level 0 location on the active campaign branch (requires GM Mode)."""
    with campaign_error_boundary(
        not_found_detail="Campaign or location not found.",
        bad_request_detail="Invalid location props update request.",
    ):
        return _resolve_facade_attr("get_repo", get_repo)().update_campaign_location_props(
            campaign_id,
            location_id,
            req.props,
            owner_id=current_user.id,
        )


@router.post(
    "/api/campaigns/{campaign_id}/props/{prop_id}/reveal",
    response_model=CampaignStateBundle,
)
def toggle_campaign_prop_reveal(
    campaign_id: str,
    prop_id: str,
    req: CampaignPropRevealRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Manually reveal or hide a tracked location prop on the active branch (requires GM Mode)."""
    with campaign_error_boundary(
        not_found_detail="Campaign or prop not found.",
        bad_request_detail="Invalid prop reveal request.",
    ):
        return _resolve_facade_attr("get_repo", get_repo)().toggle_campaign_prop_reveal(
            campaign_id,
            prop_id,
            revealed=req.revealed,
            owner_id=current_user.id,
        )


@router.post(
    "/api/campaigns/{campaign_id}/props/{prop_id}/transfer",
    response_model=CampaignStateBundle,
)
def transfer_campaign_prop(
    campaign_id: str,
    prop_id: str,
    req: CampaignPropTransferRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Manually transfer an unclaimed location prop to Player or NPC inventory (requires GM Mode)."""
    with campaign_error_boundary(
        not_found_detail="Campaign, prop, or holder not found.",
        bad_request_detail="Invalid prop transfer request.",
    ):
        return _resolve_facade_attr("get_repo", get_repo)().transfer_campaign_prop(
            campaign_id,
            prop_id,
            holder_id=req.holder_id,
            owner_id=current_user.id,
        )


@router.post(
    "/api/campaigns/{campaign_id}/parties/{party_id}/location-override",
    response_model=CampaignStateBundle,
)
async def override_campaign_party_location(
    campaign_id: str,
    party_id: str,
    req: PartyLocationOverrideRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Atomically relocate an NPC-only party and all members on the active leaf turn."""
    async with owned_campaign_turn_lock(
        campaign_id,
        current_user.id,
        not_found_detail="Campaign, party, or target location not found.",
    ) as (repo, _campaign):
        with campaign_error_boundary(
            not_found_detail="Campaign, party, or target location not found.",
            override_forbidden_detail="Hidden locations require GM Mode.",
            bad_request_detail="Invalid NPC party location override request.",
            value_error_status=422,
        ):
            return await asyncio.to_thread(
                repo.override_party_location,
                campaign_id,
                party_id,
                req.location_id,
                owner_id=current_user.id,
            )


@router.post(
    "/api/campaigns/{campaign_id}/edges/{edge_id}/branch-lock",
    response_model=CampaignStateBundle,
)
async def update_campaign_edge_branch_lock(
    campaign_id: str,
    edge_id: str,
    req: CampaignEdgeBranchLockRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Set or reset branch-scoped edge lock overrides on the active leaf turn (requires GM Mode)."""
    fields_set = req.model_fields_set
    async with owned_campaign_turn_lock(
        campaign_id,
        current_user.id,
        not_found_detail="Campaign or link edge not found.",
    ) as (repo, _campaign):
        with campaign_error_boundary(
            not_found_detail="Campaign or link edge not found.",
            forbidden_detail="Branch lock overrides require GM Mode.",
            bad_request_detail="Invalid branch lock override request.",
        ):
            return await asyncio.to_thread(
                repo.set_campaign_edge_block_override,
                campaign_id,
                edge_id,
                primary_override=req.primary_override if "primary_override" in fields_set else UNSET,
                reciprocal_override=req.reciprocal_override if "reciprocal_override" in fields_set else UNSET,
                apply_both=req.apply_both,
                owner_id=current_user.id,
            )


@router.put(
    "/api/campaigns/{campaign_id}/player-access",
    response_model=CampaignStateBundle,
)
async def update_campaign_player_access(
    campaign_id: str,
    req: CampaignPlayerAccessUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Replace standing player `player_bypass_blocked_links` on the active leaf turn (requires GM Mode)."""
    async with owned_campaign_turn_lock(
        campaign_id,
        current_user.id,
        not_found_detail="Campaign not found.",
    ) as (repo, _campaign):
        with campaign_error_boundary(
            not_found_detail="Campaign not found.",
            forbidden_detail="Standing player access overrides require GM Mode.",
            bad_request_detail="Invalid player access override request.",
        ):
            return await asyncio.to_thread(
                repo.update_campaign_player_bypass_links,
                campaign_id,
                req.player_bypass_blocked_links,
                owner_id=current_user.id,
            )
