"""Campaign prose slop and repetition diagnostics endpoint."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Query

from app.auth import get_current_user
from app.dependencies import get_repo
from app.routers.campaign_routes.schemas_and_gate import (
    _resolve_facade_attr,
    router,
)
from app.schemas.auth import UserProfile
from app.schemas.prose_diagnostics import ProseDiagnosticsResponse
from app.services.prose_diagnostics import analyze_campaign_prose


@router.get(
    "/api/campaigns/{campaign_id}/prose-diagnostics",
    response_model=ProseDiagnosticsResponse,
)
def get_campaign_prose_diagnostics(
    campaign_id: str,
    window: int = Query(default=20, ge=5, le=50),
    leaf_turn_id: str | None = Query(default=None),
    current_user: UserProfile = Depends(get_current_user),
) -> ProseDiagnosticsResponse:
    """Return clean-room statistical prose repetition diagnostics for a campaign branch window."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Campaign not found.") from exc
    except RuntimeError as exc:
        if leaf_turn_id is not None:
            raise HTTPException(status_code=404, detail="Turn not found in campaign.") from exc
        return ProseDiagnosticsResponse(
            campaign_id=campaign_id,
            leaf_turn_id=None,
            window_requested=window,
            analyzed_turn_count=0,
            total_words=0,
            total_sentences=0,
            lexical_diversity_mattr=0.0,
            overall_status="insufficient_data",
        )

    try:
        return analyze_campaign_prose(
            bundle,
            window=window,
            leaf_turn_id=leaf_turn_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Turn not found in campaign.") from exc
