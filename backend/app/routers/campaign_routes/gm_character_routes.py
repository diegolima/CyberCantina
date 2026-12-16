"""Confirm, cancel, and player-masking routes for GM Talk NPC creation proposals."""

from __future__ import annotations

import asyncio

from fastapi import Depends, HTTPException

from app.auth import get_current_user
from app.db.repos.base import utc_now_iso
from app.db.repos.campaign_bundled_helpers import prune_origin_character_if_unreferenced_conn
from app.db.repos.character_clone_helpers import build_character_draft_from_world_cast_payload
from app.engine.gm_tools import (
    check_campaign_duplicate_npc_warning,
    mask_gm_character_proposals_for_player,
)
from app.engine.movement import compute_non_secret_reachable_location_ids
from app.engine.npc_draft_hydration import hydrate_quick_edit_world_cast_payload
from app.errors import DomainForbiddenError
from app.routers.campaign_routes.guards import (
    campaign_error_boundary,
    owned_campaign_turn_lock,
)
from app.routers.campaign_routes.schemas_and_gate import router
from app.routers.campaign_routes.slim_context import project_campaign_response_for_slim
from app.routers.campaign_routes.turn_exec.types import assert_parent_turn_finalized
from app.schemas.auth import UserProfile
from app.schemas.character import CharacterWizardDraft
from app.schemas.gm import (
    GmCharacterProposal,
    GmCharacterProposalConfirmRequest,
    GmCharacterProposalConfirmResponse,
    GmCharacterProposalDraft,
    GmProposalActionRequest,
)
from app.schemas.turn import CampaignStateBundle
from app.schemas.world import LocationNode, resolve_revealed_edge_pairs


def _compute_reachable_location_ids_for_bundle(
    repo: object,
    bundle: CampaignStateBundle,
    *,
    owner_id: str,
) -> tuple[list[LocationNode], set[str]]:
    """Return full active-branch locations and Player-Mode non-secret reachable IDs."""
    valid_turn_ids = {t.id for t in bundle.active_branch_turns}
    try:
        world_rec = repo.get_world(  # type: ignore[attr-defined]
            bundle.campaign.world_id,
            owner_id=owner_id,
            valid_turn_ids=valid_turn_ids,
            campaign_id=bundle.campaign.id,
        )
        full_locs = list(world_rec.locations)
        full_edges = list(world_rec.edges)
    except Exception:
        full_locs = list(bundle.visible_locations)
        full_edges = list(bundle.visible_edges)

    snap = bundle.current_world_snapshot
    rev_ids = set(snap.revealed_edge_ids or ())
    rev_pairs = resolve_revealed_edge_pairs(full_edges, rev_ids)
    anchor_loc_id = snap.active_location_id or bundle.active_location.id
    start_id = next(
        (loc.id for loc in full_locs if loc.is_starting_location),
        full_locs[0].id if full_locs else anchor_loc_id,
    )
    reachable_ids = compute_non_secret_reachable_location_ids(
        full_locs,
        full_edges,
        start_location_id=start_id,
        revealed_edge_ids=rev_ids,
        revealed_edge_pairs=rev_pairs,
        visited_location_ids=snap.visited_location_ids or (),
        current_location_id=anchor_loc_id,
    )
    return full_locs, reachable_ids


def mask_gm_character_proposals_for_bundle(
    repo: object,
    bundle: object,
    proposals: list[GmCharacterProposal],
    *,
    owner_id: str,
) -> list[GmCharacterProposal]:
    """Redact secret placement location details from NPC proposals when GM Mode is OFF."""
    if (
        not isinstance(bundle, CampaignStateBundle)
        or bundle.campaign.world_settings.unlock_lore
        or not proposals
    ):
        return list(proposals)
    _full_locs, reachable_ids = _compute_reachable_location_ids_for_bundle(
        repo, bundle, owner_id=owner_id
    )
    return mask_gm_character_proposals_for_player(
        proposals,
        unlock_lore=False,
        non_secret_reachable_ids=reachable_ids,
    )


def _prepare_character_confirm_draft(
    repo: object,
    bundle: CampaignStateBundle,
    raw_draft: GmCharacterProposalDraft,
    *,
    owner_id: str,
) -> tuple[GmCharacterProposalDraft, CharacterWizardDraft, str | None]:
    """Validate location reachability/stay invariants and hydrate character wizard draft."""
    full_locs, reachable_ids = _compute_reachable_location_ids_for_bundle(
        repo, bundle, owner_id=owner_id
    )
    loc_by_id = {loc.id: loc for loc in full_locs}

    unlock_lore = bool(bundle.campaign.world_settings.unlock_lore)
    target_loc_id = (raw_draft.location_id or "").strip()
    if not unlock_lore:
        if not target_loc_id or target_loc_id not in reachable_ids:
            raise HTTPException(
                status_code=403,
                detail="Target location is hidden or unreachable in Player Mode. Choose a reachable location or enable GM Mode.",
            )
    elif not target_loc_id:
        target_loc_id = bundle.active_location.id

    target_loc = loc_by_id.get(target_loc_id)
    if target_loc is None:
        raise HTTPException(
            status_code=422,
            detail="Target placement location was not found on the active campaign map.",
        )

    active_loc_id = bundle.active_location.id
    if raw_draft.entry_mode == "present_for_stay" and target_loc_id != active_loc_id:
        raise HTTPException(
            status_code=422,
            detail="Continuous-stay context is only valid when placing a character in the current room.",
        )

    suppress_cue = bool(
        raw_draft.suppress_arrival_cue
        and target_loc_id == active_loc_id
        and raw_draft.entry_mode == "arrived"
    )
    eff_draft = raw_draft.model_copy(
        update={
            "location_id": target_loc_id,
            "location_name": target_loc.name,
            "suppress_arrival_cue": suppress_cue,
            "arc_objective_deadline": (
                raw_draft.arc_objective_deadline if raw_draft.arc_objective_summary else None
            ),
        }
    )
    try:
        payload = hydrate_quick_edit_world_cast_payload(
            eff_draft.model_dump(),
            default_starting_location_id=None,
        )
        char_draft = build_character_draft_from_world_cast_payload(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="Character proposal draft contains invalid or incomplete fields.",
        ) from exc

    dup_warning = check_campaign_duplicate_npc_warning(
        bundle,
        name=eff_draft.name,
        address_aliases=eff_draft.address_aliases,
    )
    return eff_draft, char_draft, dup_warning


@router.post(
    "/api/campaigns/{campaign_id}/gm/character-proposals/{proposal_id}/confirm",
    response_model=GmCharacterProposalConfirmResponse,
)
async def confirm_campaign_gm_character_proposal(
    campaign_id: str,
    proposal_id: str,
    req: GmCharacterProposalConfirmRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> GmCharacterProposalConfirmResponse:
    """Validate and materialize a pending GM NPC creation proposal onto the active campaign branch."""
    async with owned_campaign_turn_lock(campaign_id, current_user.id) as (repo, _):
        with campaign_error_boundary(not_found_detail="Campaign not found."):
            bundle = await asyncio.to_thread(
                repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
            )

        if bundle.active_branch_turns:
            assert_parent_turn_finalized(bundle.active_branch_turns[-1])

        valid_turn_ids = {t.id for t in bundle.active_branch_turns}
        found = repo.get_gm_character_proposal(
            campaign_id, proposal_id, valid_turn_ids=valid_turn_ids
        )
        if found is None:
            raise HTTPException(
                status_code=404,
                detail="GM character proposal was not found on the active timeline branch.",
            )
        msg_id, existing_prop = found
        if req.proposal_message_id and req.proposal_message_id != msg_id:
            raise HTTPException(
                status_code=400,
                detail="GM character proposal does not belong to the specified message.",
            )
        if existing_prop.status != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"GM character proposal has already been {existing_prop.status}.",
            )

        eff_draft, char_draft, dup_warning = _prepare_character_confirm_draft(
            repo,
            bundle,
            req.draft if req.draft is not None else existing_prop.draft,
            owner_id=current_user.id,
        )

        created = await repo.acreate_character_from_draft(
            char_draft,
            world_id=bundle.campaign.world_id,
            owner_id=current_user.id,
            character_scope="world_bundled",
            origin_campaign_id=bundle.campaign.id,
        )

        def _cleanup_orphaned_character() -> None:
            with repo.db.transaction() as conn:
                prune_origin_character_if_unreferenced_conn(conn, repo, campaign_id, created.id)

        try:
            updated_bundle = await asyncio.to_thread(
                repo.add_character_to_campaign,
                campaign_id,
                created.id,
                location_id=eff_draft.location_id,
                entry_mode=eff_draft.entry_mode,
                arc_objective_summary=eff_draft.arc_objective_summary,
                arc_objective_deadline=eff_draft.arc_objective_deadline,
                arc_objective_set=bool(eff_draft.arc_objective_summary),
                active_want=eff_draft.active_want,
                active_plan=eff_draft.active_plan,
                suppress_arrival_cue=eff_draft.suppress_arrival_cue,
                owner_id=current_user.id,
            )
        except Exception as exc:
            await asyncio.to_thread(_cleanup_orphaned_character)
            if isinstance(exc, DomainForbiddenError):
                raise HTTPException(status_code=403, detail=exc.user_message) from exc
            if isinstance(exc, ValueError):
                raise HTTPException(
                    status_code=422,
                    detail="Character placement or entry settings are invalid for this campaign branch.",
                ) from exc
            raise HTTPException(
                status_code=500,
                detail="Could not enroll the new NPC into the campaign.",
            ) from exc

        confirmed_prop = repo.update_gm_character_proposal_status(
            campaign_id,
            proposal_id,
            "confirmed",
            valid_turn_ids=valid_turn_ids,
            final_draft=eff_draft,
            created_character_id=created.id,
            duplicate_name_warning=dup_warning,
            resolved_at=utc_now_iso(),
            expected_status="pending",
        )
        if confirmed_prop is None:
            raise HTTPException(
                status_code=409,
                detail="GM character proposal is no longer pending.",
            )

        masked_prop = mask_gm_character_proposals_for_bundle(
            repo, updated_bundle, [confirmed_prop], owner_id=current_user.id
        )[0]
        return GmCharacterProposalConfirmResponse(
            bundle=project_campaign_response_for_slim(updated_bundle),
            proposal=masked_prop,
        )


@router.patch("/api/campaigns/{campaign_id}/gm/character-proposals/{proposal_id}")
async def update_campaign_gm_character_proposal(
    campaign_id: str,
    proposal_id: str,
    req: GmProposalActionRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, object]:
    """Cancel a pending GM character proposal deterministically on the active branch."""
    async with owned_campaign_turn_lock(campaign_id, current_user.id) as (repo, _):
        with campaign_error_boundary(not_found_detail="Campaign not found."):
            bundle = await asyncio.to_thread(
                repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
            )

        valid_turn_ids = {t.id for t in bundle.active_branch_turns}
        found = repo.get_gm_character_proposal(
            campaign_id, proposal_id, valid_turn_ids=valid_turn_ids
        )
        if found is None:
            raise HTTPException(
                status_code=404,
                detail="GM character proposal was not found on the active timeline branch.",
            )
        _msg_id, existing_prop = found
        if existing_prop.status != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"GM character proposal has already been {existing_prop.status}.",
            )
        updated = repo.update_gm_character_proposal_status(
            campaign_id,
            proposal_id,
            req.status,
            valid_turn_ids=valid_turn_ids,
            resolved_at=utc_now_iso(),
            expected_status="pending",
        )
        if updated is None:
            raise HTTPException(
                status_code=409,
                detail="GM character proposal is no longer pending.",
            )
        masked = mask_gm_character_proposals_for_bundle(
            repo, bundle, [updated], owner_id=current_user.id
        )[0]
        return {"proposal": masked.model_dump()}
