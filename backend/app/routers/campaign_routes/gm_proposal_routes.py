"""Extracted GM movement proposal masking, confirm, and cancel endpoints."""

from __future__ import annotations

import asyncio

from fastapi import Depends, HTTPException

from app.auth import get_current_user
from app.engine.gm_talk import _compute_branch_visibility, is_party_visible_to_gm
from app.engine.movement import compute_non_secret_reachable_location_ids
from app.routers.campaign_routes.guards import (
    campaign_error_boundary,
    owned_campaign_turn_lock,
)
from app.routers.campaign_routes.schemas_and_gate import router
from app.routers.campaign_routes.slim_context import project_campaign_response_for_slim
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.auth import UserProfile
from app.schemas.gm import (
    GmMovementProposal,
    GmMovementProposalConfirmRequest,
    GmProposalActionRequest,
)
from app.schemas.party import SECRET_ROUTINE_LOCATION_SENTINEL
from app.schemas.world import resolve_revealed_edge_pairs

from app.engine.gm_tools import mask_gm_movement_proposals_for_player


def _mask_proposals_for_bundle(
    repo: object,
    bundle: object,
    proposals: list[GmMovementProposal],
    *,
    owner_id: str,
) -> list[GmMovementProposal]:
    """Mask GM movement proposal secret stops & rationale when Player Mode (!unlock_lore) is active."""
    from app.schemas.turn import CampaignStateBundle

    if not isinstance(bundle, CampaignStateBundle) or bundle.campaign.world_settings.unlock_lore or not proposals:
        return list(proposals)
    valid_turn_ids = {t.id for t in bundle.active_branch_turns}
    try:
        world_rec = repo.get_world(  # type: ignore[attr-defined]
            bundle.campaign.world_id,
            owner_id=owner_id,
            valid_turn_ids=valid_turn_ids,
            campaign_id=bundle.campaign.id,
        )
        full_locs = list(world_rec.locations)
        world_edges = list(world_rec.edges)
    except Exception:
        full_locs = list(bundle.visible_locations)
        world_edges = list(bundle.visible_edges)
    snap = bundle.current_world_snapshot
    rev_ids = set(snap.revealed_edge_ids or ())
    rev_pairs = resolve_revealed_edge_pairs(world_edges, rev_ids)
    start_id = next(
        (loc.id for loc in full_locs if loc.is_starting_location),
        full_locs[0].id if full_locs else bundle.active_location.id,
    )
    reachable_ids = compute_non_secret_reachable_location_ids(
        full_locs,
        world_edges,
        start_location_id=start_id,
        revealed_edge_ids=rev_ids,
        revealed_edge_pairs=rev_pairs,
        visited_location_ids=snap.visited_location_ids or (),
        current_location_id=bundle.active_location.id,
    )
    return mask_gm_movement_proposals_for_player(
        proposals,
        unlock_lore=False,
        edges=world_edges,
        revealed_edge_ids=rev_ids,
        revealed_edge_pairs=rev_pairs,
        non_secret_reachable_ids=reachable_ids,
    )


@router.post("/api/campaigns/{campaign_id}/gm/movement-proposals/{proposal_id}/confirm")
async def confirm_campaign_gm_movement_proposal(
    campaign_id: str,
    proposal_id: str,
    req: GmMovementProposalConfirmRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, object]:
    """Validate and apply a pending GM movement proposal onto the active leaf turn."""
    async with owned_campaign_turn_lock(campaign_id, current_user.id) as (repo, _):
        with campaign_error_boundary(not_found_detail="Campaign not found."):
            bundle = await asyncio.to_thread(
                repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
            )

        valid_turn_ids = {t.id for t in bundle.active_branch_turns}
        found = repo.get_gm_movement_proposal(
            campaign_id,
            proposal_id,
            valid_turn_ids=valid_turn_ids,
        )
        if found is None:
            raise HTTPException(
                status_code=404,
                detail="GM movement proposal was not found on the active timeline branch.",
            )
        _msg_id, existing_prop = found
        if existing_prop.status != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"GM movement proposal has already been {existing_prop.status}.",
            )

        eff_draft = req.draft or existing_prop.draft
        if eff_draft.unit_kind != existing_prop.draft.unit_kind or eff_draft.unit_id != existing_prop.draft.unit_id:
            raise HTTPException(
                status_code=422,
                detail="Proposal unit_kind and unit_id cannot be reassigned during confirmation.",
            )
        if not bundle.campaign.world_settings.unlock_lore:
            vis = _compute_branch_visibility(bundle)
            if (
                eff_draft.unit_kind == "character"
                and eff_draft.unit_id not in vis.visible_character_ids
            ):
                raise HTTPException(
                    status_code=403,
                    detail="This supporting character is hidden while GM Mode is off. Enable GM Mode or meet them in play first.",
                )
            if eff_draft.unit_kind == "party":
                matched_party = next(
                    (p for p in (bundle.current_world_snapshot.parties or ()) if p.id == eff_draft.unit_id),
                    None,
                )
                if matched_party is not None and not is_party_visible_to_gm(matched_party, vis):
                    raise HTTPException(
                        status_code=403,
                        detail="This NPC party is hidden while GM Mode is off. Enable GM Mode or meet them in play first.",
                    )
            if eff_draft.action == "set":
                parties_by_id = {p.id: p for p in (bundle.current_world_snapshot.parties or ())}
                for appt in eff_draft.appointments:
                    for att in appt.meeting_with:
                        if (
                            att.kind == "character"
                            and not is_controlled_actor(att.id, vis.persona_character_id, vis.pov_actor_id)
                            and att.id not in vis.visible_character_ids
                        ):
                            raise HTTPException(
                                status_code=403,
                                detail="One or more appointment attendees are hidden while GM Mode is off. Enable GM Mode or meet them in play first.",
                            )
                        if att.kind == "party":
                            att_party = parties_by_id.get(att.id)
                            if (
                                att_party is not None
                                and not party_contains_controlled_actor(
                                    att_party.member_ids,
                                    persona_character_id=vis.persona_character_id,
                                    active_pov_actor_id=vis.pov_actor_id,
                                )
                                and not is_party_visible_to_gm(att_party, vis)
                            ):
                                raise HTTPException(
                                    status_code=403,
                                    detail="One or more appointment attendee parties are hidden while GM Mode is off. Enable GM Mode or meet them in play first.",
                                )
        if eff_draft.action == "set" and (
            any(e.location_id == SECRET_ROUTINE_LOCATION_SENTINEL for e in eff_draft.routine_entries)
            or any(a.location_id == SECRET_ROUTINE_LOCATION_SENTINEL for a in eff_draft.appointments)
            or any(s.location_id == SECRET_ROUTINE_LOCATION_SENTINEL for s in eff_draft.route_stops)
            or any(tid == SECRET_ROUTINE_LOCATION_SENTINEL for tid in eff_draft.target_location_ids)
        ):
            raise HTTPException(
                status_code=403,
                detail="Masked secret stops require GM Mode to edit or save.",
            )

        eff_draft, repo_kwargs = eff_draft.normalized_for_confirmation()
        with campaign_error_boundary(
            not_found_detail="Target party or character no longer exists on the active turn.",
            override_forbidden_detail="Secret route targets require GM Mode.",
            bad_request_detail="Invalid movement plan parameters or calendar constraints.",
            value_error_status=422,
        ):
            target_fn = (
                repo.update_party_movement_plan
                if eff_draft.unit_kind == "party"
                else repo.update_character_movement_plan
            )
            updated_bundle = await asyncio.to_thread(
                target_fn,
                campaign_id,
                eff_draft.unit_id,
                **repo_kwargs,
                owner_id=current_user.id,
            )

        confirmed_prop = repo.update_gm_movement_proposal_status(
            campaign_id,
            proposal_id,
            "confirmed",
            valid_turn_ids=valid_turn_ids,
            final_draft=eff_draft,
            expected_status="pending",
        )
        if confirmed_prop is None:
            raise HTTPException(
                status_code=409,
                detail="GM movement proposal is no longer pending.",
            )
        masked_prop = _mask_proposals_for_bundle(
            repo,
            updated_bundle,
            [confirmed_prop],
            owner_id=current_user.id,
        )[0]
        projected_bundle = project_campaign_response_for_slim(updated_bundle)
        return {
            "bundle": projected_bundle.model_dump(),
            "proposal": masked_prop.model_dump(),
        }


@router.patch("/api/campaigns/{campaign_id}/gm/movement-proposals/{proposal_id}")
async def update_campaign_gm_movement_proposal(
    campaign_id: str,
    proposal_id: str,
    req: GmProposalActionRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, object]:
    """Cancel a pending GM movement proposal deterministically on the active branch."""
    async with owned_campaign_turn_lock(campaign_id, current_user.id) as (repo, _):
        with campaign_error_boundary(not_found_detail="Campaign not found."):
            bundle = await asyncio.to_thread(
                repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
            )

        valid_turn_ids = {t.id for t in bundle.active_branch_turns}
        found = repo.get_gm_movement_proposal(
            campaign_id,
            proposal_id,
            valid_turn_ids=valid_turn_ids,
        )
        if found is None:
            raise HTTPException(
                status_code=404,
                detail="GM movement proposal was not found on the active timeline branch.",
            )
        _msg_id, existing_prop = found
        if existing_prop.status != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"GM movement proposal has already been {existing_prop.status}.",
            )
        updated = repo.update_gm_movement_proposal_status(
            campaign_id,
            proposal_id,
            req.status,
            valid_turn_ids=valid_turn_ids,
            expected_status="pending",
        )
        if updated is None:
            raise HTTPException(
                status_code=409,
                detail="GM movement proposal is no longer pending.",
            )
        masked_prop = _mask_proposals_for_bundle(
            repo,
            bundle,
            [updated],
            owner_id=current_user.id,
        )[0]
        return {"proposal": masked_prop.model_dump()}
