"""Campaign endpoints for saving an evolved campaign world into the World Library."""

from __future__ import annotations

from fastapi import Depends

from app.auth import get_current_user
from app.dependencies import get_repo
from app.errors import DomainConflictError
from app.routers.campaign_routes.guards import (
    campaign_error_boundary,
    owned_campaign_turn_lock,
)
from app.routers.campaign_routes.schemas_and_gate import (
    _resolve_facade_attr,
    router,
)
from app.schemas.auth import UserProfile
from app.schemas.world import (
    CampaignSaveWorldPreviewResponse,
    CampaignSaveWorldRequest,
    CampaignSaveWorldResponse,
)


@router.get(
    "/api/campaigns/{campaign_id}/save-world-preview",
    response_model=CampaignSaveWorldPreviewResponse,
)
def get_campaign_save_world_preview(
    campaign_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignSaveWorldPreviewResponse:
    """Return spoiler-safe preview counts, deltas, validation status, and update impact."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    with campaign_error_boundary(
        not_found_detail="Campaign or source world not found.",
        bad_request_detail="Unable to prepare world save preview for this campaign.",
    ):
        return repo.get_campaign_save_world_preview(
            campaign_id,
            owner_id=current_user.id,
        )


@router.post(
    "/api/campaigns/{campaign_id}/save-world",
    response_model=CampaignSaveWorldResponse,
)
async def save_world_from_campaign(
    campaign_id: str,
    req: CampaignSaveWorldRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignSaveWorldResponse:
    """Materialize the campaign's active branch world via Save As or CoW Update Existing."""
    async with owned_campaign_turn_lock(
        campaign_id,
        current_user.id,
        not_found_detail="Campaign or source world not found.",
        fail_if_locked=True,
    ) as (repo, campaign):
        with campaign_error_boundary(
            not_found_detail="Campaign or source world not found.",
            bad_request_detail="Invalid world save request for this campaign.",
        ):
            if campaign.active_leaf_turn_id:
                leaf_turn = repo.get_turn_node(campaign.active_leaf_turn_id)
                if leaf_turn.telemetry and leaf_turn.telemetry.phase5_pending:
                    raise DomainConflictError(
                        "The active turn is still awaiting state finalization (Phase 5). "
                        "Retry State Sync before saving the world."
                    )
            return await repo.asave_world_from_campaign(
                campaign_id,
                req,
                owner_id=current_user.id,
            )
