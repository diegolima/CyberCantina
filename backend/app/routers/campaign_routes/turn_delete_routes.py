"""Campaign Branch Graph turn-subtree preview and deletion REST endpoints."""

from __future__ import annotations

import asyncio

from fastapi import Depends, HTTPException, Query

from app.auth import get_current_user
from app.db.repos.chapters import ChapterBoundaryConflictError
from app.dependencies import get_repo
from app.routers.campaign_routes.schemas_and_gate import (
    _resolve_facade_attr,
    campaign_turn_gate,
    router,
)
from app.schemas.auth import UserProfile
from app.schemas.turn import (
    CampaignStateBundle,
    TurnDeletePreviewResponse,
    TurnDeleteScope,
    TurnSubtreeDeleteRequest,
)


@router.get(
    "/api/campaigns/{campaign_id}/turns/{turn_id}/delete-preview",
    response_model=TurnDeletePreviewResponse,
)
def preview_campaign_turn_subtree_delete(
    campaign_id: str,
    turn_id: str,
    scope: TurnDeleteScope = Query(default="subtree"),
    include_anchored_swipes: bool = Query(default=True),
    current_user: UserProfile = Depends(get_current_user),
) -> TurnDeletePreviewResponse:
    """Compute a read-only blast-radius preview for deleting a Branch Graph turn subtree."""
    try:
        return _resolve_facade_attr("get_repo", get_repo)().preview_turn_subtree_delete(
            campaign_id,
            turn_id,
            scope=scope,
            include_anchored_swipes=include_anchored_swipes,
            owner_id=current_user.id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Campaign or turn not found.") from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail="Cannot delete the root opening scene turn."
        ) from exc


@router.post(
    "/api/campaigns/{campaign_id}/turns/{turn_id}/delete-subtree",
    response_model=CampaignStateBundle,
)
async def delete_campaign_turn_subtree(
    campaign_id: str,
    turn_id: str,
    req: TurnSubtreeDeleteRequest | None = None,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Atomically delete a turn subtree (or alternate branch) under the campaign concurrency lock."""
    payload = req or TurnSubtreeDeleteRequest()
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        await asyncio.to_thread(repo.get_campaign, campaign_id, owner_id=current_user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Campaign or turn not found.") from exc

    gate = _resolve_facade_attr("campaign_turn_gate", campaign_turn_gate)
    async with gate.lock_for(campaign_id):
        try:
            return await asyncio.to_thread(
                _resolve_facade_attr("get_repo", get_repo)().delete_turn_subtree,
                campaign_id,
                turn_id,
                scope=payload.scope,
                include_anchored_swipes=payload.include_anchored_swipes,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Campaign or turn not found.") from exc
        except ChapterBoundaryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail="Cannot delete the root opening scene turn."
            ) from exc
