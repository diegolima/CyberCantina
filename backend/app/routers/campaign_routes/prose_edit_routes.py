"""Campaign turn prose tweaking, revert, and scoped literal search/replace routes."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import Depends, HTTPException

from app.auth import get_current_user
from app.dependencies import get_repo, resolve_effective_models
from app.errors import AppDomainError
from app.routers.campaign_routes.guards import owned_campaign_turn_lock
from app.routers.campaign_routes.schemas_and_gate import (
    _resolve_facade_attr,
    router,
)
from app.schemas.auth import UserProfile
from app.schemas.prose_diagnostics import ProseVarietySummary
from app.schemas.prose_edit import (
    ProseReplaceApplyRequest,
    ProseReplaceApplyResponse,
    ProseReplacePreviewRequest,
    ProseReplacePreviewResponse,
    ProseReplacePreviewTurn,
    ProseReplaceTurnEditItem,
    ProseReplaceUndoItem,
    ProseReplaceUndoRequest,
    ProseReplaceUndoResponse,
    TurnProseEditResponse,
    TurnProseUpdateRequest,
)
from app.services.prose_auto_guidance import build_prose_variety_summary
from app.services.prose_replace import apply_literal_replace, normalize_manual_prose


def _compute_prose_variety_summary(
    repo: Any,
    campaign_id: str,
    owner_id: str,
) -> ProseVarietySummary | None:
    try:
        bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=owner_id)
    except (KeyError, RuntimeError):
        return None
    return build_prose_variety_summary(bundle)


def _raise_http_from_domain(exc: AppDomainError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.public_detail)


@router.patch(
    "/api/campaigns/{campaign_id}/turns/{turn_id}/prose",
    response_model=TurnProseEditResponse,
)
async def update_campaign_turn_prose(
    campaign_id: str,
    turn_id: str,
    req: TurnProseUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> TurnProseEditResponse:
    """Edit a single unchaptered turn's canonical raw_prose in place (prose-only)."""
    normalized = normalize_manual_prose(req.raw_prose)
    if not normalized:
        raise HTTPException(status_code=422, detail="Prose cannot be empty.")

    try:
        async with owned_campaign_turn_lock(
            campaign_id,
            current_user.id,
            not_found_detail="Campaign not found.",
        ) as (repo, _campaign):
            patch_record, warning = await asyncio.to_thread(
                repo.update_turn_prose,
                campaign_id,
                turn_id,
                new_prose=normalized,
                owner_id=current_user.id,
            )
            reindexed = await repo.reindex_modified_turn_verbatim_entries(
                campaign_id, [turn_id]
            )
            summary = await asyncio.to_thread(
                _compute_prose_variety_summary,
                repo,
                campaign_id,
                current_user.id,
            )
            return TurnProseEditResponse(
                turn=patch_record,
                prose_variety_summary=summary,
                shared_branch_warning=warning,
                verbatim_reindexed=reindexed,
            )
    except AppDomainError as exc:
        raise _raise_http_from_domain(exc) from exc


@router.post(
    "/api/campaigns/{campaign_id}/turns/{turn_id}/prose/revert",
    response_model=TurnProseEditResponse,
)
async def revert_campaign_turn_prose(
    campaign_id: str,
    turn_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> TurnProseEditResponse:
    """Restore a tweaked unchaptered turn's canonical raw_prose to original_raw_prose."""
    try:
        async with owned_campaign_turn_lock(
            campaign_id,
            current_user.id,
            not_found_detail="Campaign not found.",
        ) as (repo, _campaign):
            patch_record, warning = await asyncio.to_thread(
                repo.revert_turn_prose,
                campaign_id,
                turn_id,
                owner_id=current_user.id,
            )
            reindexed = await repo.reindex_modified_turn_verbatim_entries(
                campaign_id, [turn_id]
            )
            summary = await asyncio.to_thread(
                _compute_prose_variety_summary,
                repo,
                campaign_id,
                current_user.id,
            )
            return TurnProseEditResponse(
                turn=patch_record,
                prose_variety_summary=summary,
                shared_branch_warning=warning,
                verbatim_reindexed=reindexed,
            )
    except AppDomainError as exc:
        raise _raise_http_from_domain(exc) from exc


@router.post(
    "/api/campaigns/{campaign_id}/prose-replace/preview",
    response_model=ProseReplacePreviewResponse,
)
def preview_campaign_prose_replace(
    campaign_id: str,
    req: ProseReplacePreviewRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> ProseReplacePreviewResponse:
    """Compute a read-only server-side dry-run literal search/replace preview."""
    search_text = req.search_text
    if not search_text or not search_text.strip():
        raise HTTPException(status_code=422, detail="Search text cannot be empty.")

    eff_models = _resolve_facade_attr("resolve_effective_models", resolve_effective_models)(
        current_user.id
    )
    wm_limit = max(1, int(eff_models.working_memory_turns))
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        data = repo.get_prose_replace_candidates(
            campaign_id,
            owner_id=current_user.id,
            scope=req.scope,
            working_memory_turns=wm_limit,
            leaf_turn_id=req.leaf_turn_id,
        )
    except AppDomainError as exc:
        raise _raise_http_from_domain(exc) from exc

    matches: list[ProseReplacePreviewTurn] = []
    total_matches = 0
    for cand in data["candidates"]:
        result = apply_literal_replace(
            cand["raw_prose"],
            search_text,
            req.replace_text,
            whole_word=req.whole_word,
            case_sensitive=req.case_sensitive,
            preserve_case=req.preserve_case,
        )
        if result.match_count <= 0:
            continue
        total_matches += result.match_count
        matches.append(
            ProseReplacePreviewTurn(
                turn_id=cand["turn_id"],
                depth_index=cand["depth_index"],
                actor_name=cand["actor_name"],
                match_count=result.match_count,
                current_raw_prose=cand["raw_prose"],
                proposed_raw_prose=result.proposed_prose,
                snippets=result.snippets,
                would_become_empty=result.would_become_empty,
                shared_branch_warning=cand["shared_branch_warning"],
                already_edited=cand["already_edited"],
            )
        )

    return ProseReplacePreviewResponse(
        scope=req.scope,
        working_memory_turns_limit=wm_limit,
        scanned_turn_count=data["scanned_turn_count"],
        skipped_closed_chapter_count=data["skipped_closed_chapter_count"],
        skipped_synthetic_count=data["skipped_synthetic_count"],
        skipped_pending_count=data["skipped_pending_count"],
        total_match_count=total_matches,
        matches=matches,
    )


@router.post(
    "/api/campaigns/{campaign_id}/prose-replace/apply",
    response_model=ProseReplaceApplyResponse,
)
async def apply_campaign_prose_replace(
    campaign_id: str,
    req: ProseReplaceApplyRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> ProseReplaceApplyResponse:
    """Atomically apply checked/inline-overridden prose replacements from a dry-run preview."""
    normalized_edits: list[ProseReplaceTurnEditItem] = []
    for item in req.edits:
        cleaned = normalize_manual_prose(item.new_prose)
        if not cleaned:
            raise HTTPException(
                status_code=422,
                detail="One or more replacements would leave a turn's prose empty.",
            )
        normalized_edits.append(
            ProseReplaceTurnEditItem(
                turn_id=item.turn_id,
                expected_current_prose=item.expected_current_prose,
                new_prose=cleaned,
            )
        )

    try:
        async with owned_campaign_turn_lock(
            campaign_id,
            current_user.id,
            not_found_detail="Campaign not found.",
        ) as (repo, _campaign):
            updated_turns, undo_snapshot = await asyncio.to_thread(
                repo.apply_prose_replace_batch,
                campaign_id,
                edits=normalized_edits,
                owner_id=current_user.id,
            )
            modified_ids = [t.turn_id for t in updated_turns]
            reindexed = await repo.reindex_modified_turn_verbatim_entries(
                campaign_id, modified_ids
            )
            summary = await asyncio.to_thread(
                _compute_prose_variety_summary,
                repo,
                campaign_id,
                current_user.id,
            )
            return ProseReplaceApplyResponse(
                updated_turns=updated_turns,
                undo_snapshot=undo_snapshot,
                applied_count=len(updated_turns),
                verbatim_reindexed=reindexed,
                prose_variety_summary=summary,
            )
    except AppDomainError as exc:
        raise _raise_http_from_domain(exc) from exc


@router.post(
    "/api/campaigns/{campaign_id}/prose-replace/undo",
    response_model=ProseReplaceUndoResponse,
)
async def undo_campaign_prose_replace(
    campaign_id: str,
    req: ProseReplaceUndoRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> ProseReplaceUndoResponse:
    """Atomically restore pre-batch prose snapshots from the last mass-replace apply."""
    normalized_items: list[ProseReplaceUndoItem] = []
    for item in req.items:
        prev_prose = normalize_manual_prose(item.previous_raw_prose)
        if not prev_prose:
            raise HTTPException(
                status_code=422,
                detail="One or more undo snapshots would leave a turn's prose empty.",
            )
        prev_orig: str | None = None
        if item.previous_original_raw_prose is not None:
            cleaned_orig = normalize_manual_prose(item.previous_original_raw_prose)
            if cleaned_orig and cleaned_orig != prev_prose:
                prev_orig = cleaned_orig
        normalized_items.append(
            ProseReplaceUndoItem(
                turn_id=item.turn_id,
                previous_raw_prose=prev_prose,
                previous_original_raw_prose=prev_orig,
            )
        )

    try:
        async with owned_campaign_turn_lock(
            campaign_id,
            current_user.id,
            not_found_detail="Campaign not found.",
        ) as (repo, _campaign):
            restored_turns = await asyncio.to_thread(
                repo.undo_prose_replace_batch,
                campaign_id,
                items=normalized_items,
                owner_id=current_user.id,
            )
            restored_ids = [t.turn_id for t in restored_turns]
            reindexed = await repo.reindex_modified_turn_verbatim_entries(
                campaign_id, restored_ids
            )
            summary = await asyncio.to_thread(
                _compute_prose_variety_summary,
                repo,
                campaign_id,
                current_user.id,
            )
            return ProseReplaceUndoResponse(
                updated_turns=restored_turns,
                restored_count=len(restored_turns),
                verbatim_reindexed=reindexed,
                prose_variety_summary=summary,
            )
    except AppDomainError as exc:
        raise _raise_http_from_domain(exc) from exc
