"""Campaign endpoints for saving an evolved campaign world into the World Library."""

from __future__ import annotations

from fastapi import Depends, HTTPException

from app.auth import get_current_user
from app.db.repository import SaveWorldValidationError
from app.dependencies import get_repo
from app.routers.campaign_routes.schemas_and_gate import (
    _resolve_facade_attr,
    campaign_turn_gate,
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
    try:
        return repo.get_campaign_save_world_preview(
            campaign_id,
            owner_id=current_user.id,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail="Campaign or source world not found.",
        ) from exc
    except SaveWorldValidationError as exc:
        raise HTTPException(status_code=400, detail=exc.user_message) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Unable to prepare world save preview for this campaign.",
        ) from exc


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
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        repo.get_campaign(campaign_id, owner_id=current_user.id)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail="Campaign or source world not found.",
        ) from exc

    gate = _resolve_facade_attr("campaign_turn_gate", campaign_turn_gate)
    lock = gate.lock_for(campaign_id)
    if lock.locked():
        raise HTTPException(
            status_code=409,
            detail="A turn or state update is currently in progress for this campaign.",
        )

    async with lock:
        repo = _resolve_facade_attr("get_repo", get_repo)()
        try:
            campaign = repo.get_campaign(campaign_id, owner_id=current_user.id)
            if campaign.active_leaf_turn_id:
                leaf_turn = repo.get_turn_node(campaign.active_leaf_turn_id)
                if leaf_turn.telemetry and leaf_turn.telemetry.phase5_pending:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            "The active turn is still awaiting state finalization (Phase 5). "
                            "Retry State Sync before saving the world."
                        ),
                    )
            return await repo.asave_world_from_campaign(
                campaign_id,
                req,
                owner_id=current_user.id,
            )
        except HTTPException:
            raise
        except KeyError as exc:
            raise HTTPException(
                status_code=404,
                detail="Campaign or source world not found.",
            ) from exc
        except SaveWorldValidationError as exc:
            raise HTTPException(status_code=400, detail=exc.user_message) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid world save request for this campaign.",
            ) from exc
