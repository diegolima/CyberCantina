"""Campaign Branch Graph turn-subtree preview and deletion REST endpoints."""

from __future__ import annotations

import asyncio

from fastapi import Depends, Query

from app.auth import get_current_user
from app.dependencies import get_repo
from app.routers.campaign_routes.guards import (
    campaign_error_boundary,
    owned_campaign_turn_lock,
)
from app.routers.campaign_routes.prose_diagnostics_routes import (
    attach_prose_variety_summary,
)
from app.routers.campaign_routes.schemas_and_gate import (
    _resolve_facade_attr,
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
    with campaign_error_boundary(
        not_found_detail="Campaign or turn not found.",
        bad_request_detail="Cannot delete the root opening scene turn.",
    ):
        return _resolve_facade_attr("get_repo", get_repo)().preview_turn_subtree_delete(
            campaign_id,
            turn_id,
            scope=scope,
            include_anchored_swipes=include_anchored_swipes,
            owner_id=current_user.id,
        )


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
    async with owned_campaign_turn_lock(
        campaign_id,
        current_user.id,
        not_found_detail="Campaign or turn not found.",
    ) as (repo, _campaign):
        with campaign_error_boundary(
            not_found_detail="Campaign or turn not found.",
            bad_request_detail="Cannot delete the root opening scene turn.",
        ):
            bundle = await asyncio.to_thread(
                repo.delete_turn_subtree,
                campaign_id,
                turn_id,
                scope=payload.scope,
                include_anchored_swipes=payload.include_anchored_swipes,
                owner_id=current_user.id,
            )
            return attach_prose_variety_summary(bundle)
