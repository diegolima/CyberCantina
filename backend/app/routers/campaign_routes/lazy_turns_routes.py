"""Lazy turn loading, windowing, turn inspection detail, bond history, and chapter prose endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import Depends, Query

from app.auth import get_current_user
from app.dependencies import get_repo
from app.routers.campaign_routes.guards import campaign_error_boundary
from app.routers.campaign_routes.prose_diagnostics_routes import (
    attach_prose_variety_summary,
)
from app.routers.campaign_routes.schemas_and_gate import (
    _resolve_facade_attr,
    router,
)
from app.routers.campaign_routes.slim_context import slim_bundle_request_context
from app.schemas.auth import UserProfile
from app.schemas.chapter import CampaignChapterRecord, ChapterMarkdownExportResponse
from app.schemas.turn import (
    CampaignStateBundle,
    ChapterTurnsResponse,
    CharacterBondHistoryResponse,
    TurnInspectionDetailResponse,
    UnchapteredTurnsWindowResponse,
)
from app.services.prose_auto_guidance import build_prose_variety_summary_from_turns


def load_campaign_state_for_request(
    repo: Any,
    campaign_id: str,
    owner_id: str,
) -> CampaignStateBundle:
    """Load slim or full CampaignStateBundle matching the active HTTP request headers."""
    slim_opts = slim_bundle_request_context.get()
    if slim_opts is not None and slim_opts.slim and hasattr(repo, "get_slim_campaign_state_bundle"):
        bundle = repo.get_slim_campaign_state_bundle(
            campaign_id,
            owner_id=owner_id,
            unchaptered_limit=slim_opts.unchaptered_limit,
        )
        if bundle.campaign.active_leaf_turn_id and len(bundle.active_branch_turns) < 20:
            recent_turns = repo.get_recent_branch_turns_for_summary(
                campaign_id,
                bundle.campaign.active_leaf_turn_id,
                limit=24,
            )
            summary = build_prose_variety_summary_from_turns(
                campaign=bundle.campaign,
                branch_turns=recent_turns,
                character_records=bundle.character_records,
                visible_locations=bundle.visible_locations,
                present_character_ids=bundle.present_character_ids,
                active_location=bundle.active_location,
            )
            return bundle.model_copy(update={"prose_variety_summary": summary})
        return attach_prose_variety_summary(bundle)

    bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=owner_id)
    return attach_prose_variety_summary(bundle)


@router.get(
    "/api/campaigns/{campaign_id}/chapters/export-markdown",
    response_model=ChapterMarkdownExportResponse,
)
def export_campaign_chapters_markdown(
    campaign_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> ChapterMarkdownExportResponse:
    """Export all active-branch chapters with full novel_prose as a Markdown novella."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    with campaign_error_boundary(not_found_detail="Campaign not found."):
        return repo.export_chapters_markdown(campaign_id, owner_id=current_user.id)


@router.get(
    "/api/campaigns/{campaign_id}/chapters/{chapter_id}",
    response_model=CampaignChapterRecord,
)
def get_campaign_chapter(
    campaign_id: str,
    chapter_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignChapterRecord:
    """Fetch a single active-branch chapter including full novel_prose."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    with campaign_error_boundary(not_found_detail="Campaign or chapter not found."):
        return repo.get_single_chapter(
            campaign_id, chapter_id, owner_id=current_user.id
        )


@router.get(
    "/api/campaigns/{campaign_id}/chapters/{chapter_id}/turns",
    response_model=ChapterTurnsResponse,
)
def get_campaign_chapter_turns(
    campaign_id: str,
    chapter_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> ChapterTurnsResponse:
    """Fetch slimmed TurnNodeRecords for one closed chapter on the active branch."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    with campaign_error_boundary(not_found_detail="Campaign or chapter not found."):
        return repo.get_chapter_turns(
            campaign_id, chapter_id, owner_id=current_user.id
        )


@router.get(
    "/api/campaigns/{campaign_id}/turns/window",
    response_model=UnchapteredTurnsWindowResponse,
)
def get_campaign_unchaptered_turns_window(
    campaign_id: str,
    before_turn_id: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    through_turn_id: str | None = Query(default=None),
    current_user: UserProfile = Depends(get_current_user),
) -> UnchapteredTurnsWindowResponse:
    """Fetch an earlier batch of unchaptered turns for windowed feed scrolling or jump-to-turn."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    with campaign_error_boundary(not_found_detail="Campaign or turn not found."):
        return repo.get_unchaptered_turns_window(
            campaign_id,
            owner_id=current_user.id,
            before_turn_id=before_turn_id,
            limit=limit,
            through_turn_id=through_turn_id,
        )


@router.get(
    "/api/campaigns/{campaign_id}/turns/{turn_id}/detail",
    response_model=TurnInspectionDetailResponse,
)
def get_campaign_turn_detail(
    campaign_id: str,
    turn_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> TurnInspectionDetailResponse:
    """Fetch full turn and parent snapshot payload for on-demand inspection modals."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    with campaign_error_boundary(not_found_detail="Campaign or turn not found."):
        return repo.get_turn_inspection_detail(
            campaign_id, turn_id, owner_id=current_user.id
        )


@router.get(
    "/api/campaigns/{campaign_id}/characters/{character_id}/bond-history",
    response_model=CharacterBondHistoryResponse,
)
def get_campaign_character_bond_history(
    campaign_id: str,
    character_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> CharacterBondHistoryResponse:
    """Fetch active-branch relational bond sparkline series for a character."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    with campaign_error_boundary(not_found_detail="Campaign or character not found."):
        return repo.get_character_bond_history(
            campaign_id, character_id, owner_id=current_user.id
        )
