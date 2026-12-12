"""Confirm and cancel REST endpoints for Campaign Neuromancer chapter update proposals."""

from __future__ import annotations

import asyncio

from fastapi import Depends, HTTPException

from app.auth import get_current_user
from app.engine.gm_tools import (
    ChapterProposalConflictError,
    ChapterProposalValidationError,
    apply_chapter_proposal_changes,
)
from app.routers.campaign_routes.guards import (
    campaign_error_boundary,
    owned_campaign_turn_lock,
)
from app.routers.campaign_routes.schemas_and_gate import router
from app.schemas.auth import UserProfile
from app.schemas.gm import (
    GmChapterProposalConfirmRequest,
    GmChapterProposalConfirmResponse,
    GmProposalActionRequest,
)


@router.post(
    "/api/campaigns/{campaign_id}/gm/chapter-proposals/{proposal_id}/confirm",
    response_model=GmChapterProposalConfirmResponse,
)
async def confirm_campaign_gm_chapter_proposal(
    campaign_id: str,
    proposal_id: str,
    req: GmChapterProposalConfirmRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> GmChapterProposalConfirmResponse:
    """Validate snapshot/hunks and apply selected Neuromancer chapter edits atomically."""
    async with owned_campaign_turn_lock(campaign_id, current_user.id) as (repo, _):
        with campaign_error_boundary(not_found_detail="Campaign not found."):
            bundle = await asyncio.to_thread(
                repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
            )

        valid_turn_ids = {t.id for t in bundle.active_branch_turns}
        found = repo.get_gm_chapter_proposal(
            campaign_id,
            proposal_id,
            valid_turn_ids=valid_turn_ids,
        )
        if found is None:
            raise HTTPException(
                status_code=404,
                detail="GM chapter proposal was not found on the active timeline branch.",
            )
        msg_id, existing_prop = found
        if req.proposal_message_id and req.proposal_message_id != msg_id:
            raise HTTPException(
                status_code=400,
                detail="GM chapter proposal does not belong to the specified message.",
            )
        if existing_prop.status != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"GM chapter proposal has already been {existing_prop.status}.",
            )

        chapter = next(
            (c for c in (bundle.chapters or []) if c.id == existing_prop.chapter_id),
            None,
        )
        if chapter is None:
            raise HTTPException(
                status_code=404,
                detail="Target chapter was not found on the active timeline branch.",
            )

        try:
            new_title, new_summary, new_prose, updated_items = apply_chapter_proposal_changes(
                chapter,
                existing_prop,
                req.selected_change_ids,
                req.edited_values,
            )
        except ChapterProposalConflictError as exc:
            raise HTTPException(status_code=409, detail=exc.user_message) from exc
        except ChapterProposalValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.user_message) from exc

        with campaign_error_boundary(
            not_found_detail="Target chapter was not found on the active timeline branch.",
            bad_request_detail="Invalid chapter update.",
        ):
            updated_bundle = await asyncio.to_thread(
                repo.update_campaign_chapter_content,
                campaign_id,
                chapter.id,
                owner_id=current_user.id,
                title=new_title,
                summary=new_summary,
                novel_prose=new_prose,
            )

        confirmed_prop = repo.update_gm_chapter_proposal_status(
            campaign_id,
            proposal_id,
            "confirmed",
            valid_turn_ids=valid_turn_ids,
            final_changes=updated_items,
            expected_status="pending",
        )
        if confirmed_prop is None:
            raise HTTPException(
                status_code=409,
                detail="GM chapter proposal is no longer pending.",
            )

        updated_chapter = next(
            (c for c in (updated_bundle.chapters or []) if c.id == chapter.id),
            None,
        )
        if updated_chapter is None:
            raise HTTPException(
                status_code=404,
                detail="Updated chapter was not found on the active timeline branch.",
            )
        full_chapter = updated_chapter.model_copy(
            update={
                "prose_loaded": True,
                "has_prose": bool((updated_chapter.novel_prose or "").strip()),
            }
        )
        return GmChapterProposalConfirmResponse(
            bundle=updated_bundle,
            proposal=confirmed_prop,
            chapter=full_chapter,
        )


@router.patch("/api/campaigns/{campaign_id}/gm/chapter-proposals/{proposal_id}")
async def update_campaign_gm_chapter_proposal(
    campaign_id: str,
    proposal_id: str,
    req: GmProposalActionRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, object]:
    """Cancel a pending GM chapter proposal deterministically on the active branch."""
    async with owned_campaign_turn_lock(campaign_id, current_user.id) as (repo, _):
        with campaign_error_boundary(not_found_detail="Campaign not found."):
            bundle = await asyncio.to_thread(
                repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
            )

        valid_turn_ids = {t.id for t in bundle.active_branch_turns}
        found = repo.get_gm_chapter_proposal(
            campaign_id,
            proposal_id,
            valid_turn_ids=valid_turn_ids,
        )
        if found is None:
            raise HTTPException(
                status_code=404,
                detail="GM chapter proposal was not found on the active timeline branch.",
            )
        _msg_id, existing_prop = found
        if existing_prop.status != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"GM chapter proposal has already been {existing_prop.status}.",
            )
        updated = repo.update_gm_chapter_proposal_status(
            campaign_id,
            proposal_id,
            req.status,
            valid_turn_ids=valid_turn_ids,
            expected_status="pending",
        )
        if updated is None:
            raise HTTPException(
                status_code=409,
                detail="GM chapter proposal is no longer pending.",
            )
        return {"proposal": updated.model_dump()}
