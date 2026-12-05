"""REST and SSE streaming endpoints for user-defined campaign chapters."""

from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator

from fastapi import Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.auth import get_current_user
from app.config import settings
from app.db.repository import ChapterBoundaryConflictError
from app.dependencies import (
    get_repo,
    resolve_chapter_profile,
    resolve_effective_models,
)
from app.engine.chapter_novelizer import (
    build_offline_chapter_prose,
    estimate_chapter_generation,
    stream_chapter_novelization,
)
from app.engine.chapter_routing import build_chapter_default_execution
from app.engine.llm_client import ContentFilterBlockedError, llm_client
from app.engine.model_router import (
    ResolvedRouteExecution,
    StrictRoutingUnavailableError,
    build_chapter_routing_digest,
    classify_routing_standalone,
    finalize_classification_or_sticky,
    format_strict_routing_user_message,
    profiles_match,
    resolve_chapter_routing_sync,
    resolve_fallback_rule,
)
from app.engine.phase2_context import resolve_actor_context_ceiling
from app.providers.local_relay import (
    RelayRemoteError,
    RelayUnavailableError,
    relay_tab_context,
    relay_user_context,
)
from app.providers.resolver import ProviderUnavailableError
from app.routers.campaign_routes.schemas_and_gate import (
    _resolve_facade_attr,
    campaign_turn_gate,
    logger,
    router,
)
from app.routers.campaign_routes.turn_streaming import _RELAY_ERROR_MESSAGES
from app.schemas.auth import UserProfile
from app.schemas.chapter import (
    CampaignChapterRecord,
    ChapterBoundaryUpdateRequest,
    ChapterCreateRequest,
    ChapterEstimateRequest,
    ChapterEstimateResponse,
    ChapterGenerateRequest,
    ChapterMergeRequest,
    ChapterSplitRequest,
    ChapterUpdateRequest,
)
from app.schemas.turn import CampaignStateBundle
from app.security.log_sanitize import sanitize_log_value


class ChapterCreateResponse(BaseModel):
    """Response returned immediately when a chapter is created."""

    chapter: CampaignChapterRecord
    bundle: CampaignStateBundle


_CHAPTER_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _sse_packet(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _resolve_chapter_profile_with_ceiling(eff: object, route_exec: ResolvedRouteExecution, repo: object):
    probed_ctx: int | None = None
    if getattr(eff, "chapter_context_size", None) is None:
        probed_ctx, _ = resolve_actor_context_ceiling(
            route_exec.actor_profile,
            provider_store=getattr(repo, "providers", None),
        )
    return resolve_chapter_profile(
        eff,  # type: ignore[arg-type]
        actor_override=route_exec.actor_profile,
        probed_context_size=probed_ctx,
    )


def _attach_chapter_actor_warning(
    route_exec: ResolvedRouteExecution, eff: object
) -> ResolvedRouteExecution:
    warnings = getattr(eff, "warnings", ())
    if (
        any(getattr(w, "role", None) == "chapter_actor" for w in warnings)
        and route_exec.decision.warning is None
        and route_exec.decision.source in ("primary", "chapter_default")
    ):
        msg = "Configured Chapter Novelization model provider is unavailable; using fallback model."
        return ResolvedRouteExecution(
            decision=route_exec.decision.model_copy(update={"warning": msg}),
            actor_profile=route_exec.actor_profile,
            clerk_profile=route_exec.clerk_profile,
            prompt_addendum=route_exec.prompt_addendum,
            matched_rule=route_exec.matched_rule,
        )
    return route_exec


async def _resolve_chapter_stream_route(
    *,
    turn_slice: list[object],
    eff: object,
    req: ChapterGenerateRequest,
    world_name: str,
    resolved_prompts: dict[str, str],
) -> ResolvedRouteExecution:
    route_exec, needs_llm_classify = resolve_chapter_routing_sync(
        turns=turn_slice,  # type: ignore[arg-type]
        routing_config=eff.model_routing,  # type: ignore[attr-defined]
        default_actor=eff.actor,  # type: ignore[attr-defined]
        default_clerk=eff.clerk,  # type: ignore[attr-defined]
        chapter_default_actor=eff.chapter_actor_profile,  # type: ignore[attr-defined]
        routing_mode=req.routing_mode,
        routing_rule_id=req.routing_rule_id,
        steering_note=req.steering_note,
    )
    if needs_llm_classify:
        routing_cfg = eff.model_routing  # type: ignore[attr-defined]
        classifier_prof = routing_cfg.classifier_profile or eff.clerk  # type: ignore[attr-defined]
        digest = build_chapter_routing_digest(
            turn_slice, steering_note=req.steering_note  # type: ignore[arg-type]
        )
        try:
            scores, lat_ms, clf_warning = await classify_routing_standalone(
                user_message=digest or "Summarize chapter scene.",
                rules=routing_cfg.rules,
                classifier_profile=classifier_prof,
                location_name=world_name,
                prompt_template=resolved_prompts.get("routing_classifier_system"),
            )
            route_exec = finalize_classification_or_sticky(
                routing_config=routing_cfg,
                scores=scores,
                classification_source="classifier_standalone",
                default_actor=eff.actor,  # type: ignore[attr-defined]
                default_clerk=eff.clerk,  # type: ignore[attr-defined]
                parent_routing=None,
                location_changed=False,
                release_sticky_route=True,
                classifier_warning=clf_warning,
                classifier_mode="standalone",
                classifier_model=classifier_prof.model,
                classifier_latency_ms=lat_ms,
            )
            if (
                route_exec.decision.source == "primary"
                and eff.chapter_actor_profile is not None  # type: ignore[attr-defined]
            ):
                route_exec = build_chapter_default_execution(
                    eff.chapter_actor_profile,  # type: ignore[attr-defined]
                    eff.actor,  # type: ignore[attr-defined]
                    eff.clerk,  # type: ignore[attr-defined]
                    source="chapter_default",
                    reason="No situational routing rule matched; using Chapter Novelization model.",
                    warning=route_exec.decision.warning,
                    classification_scores=route_exec.decision.classification_scores,
                    classifier_mode=route_exec.decision.classifier_mode,
                    classifier_model=route_exec.decision.classifier_model,
                    classifier_latency_ms=route_exec.decision.classifier_latency_ms,
                )
        except ContentFilterBlockedError:
            fb_exec = resolve_fallback_rule(
                routing_cfg,
                default_actor=eff.actor,  # type: ignore[attr-defined]
                default_clerk=eff.clerk,  # type: ignore[attr-defined]
                fallback_reason="classifier_content_filter",
            )
            if fb_exec is None:
                raise
            route_exec = fb_exec
    return _attach_chapter_actor_warning(route_exec, eff)


@router.post("/api/campaigns/{campaign_id}/chapters/estimate", response_model=ChapterEstimateResponse)
def estimate_campaign_chapter(
    campaign_id: str,
    req: ChapterEstimateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> ChapterEstimateResponse:
    """Validate the next contiguous chapter range and estimate token/chunk requirements."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)
        _start, _end, turn_slice = repo.validate_next_chapter_span(
            campaign_id, req.end_turn_id, owner_id=current_user.id
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ChapterBoundaryConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    eff = _resolve_facade_attr("resolve_effective_models", resolve_effective_models)(current_user.id)
    try:
        route_exec, classification_deferred = resolve_chapter_routing_sync(
            turns=turn_slice,
            routing_config=eff.model_routing,
            default_actor=eff.actor,
            default_clerk=eff.clerk,
            chapter_default_actor=eff.chapter_actor_profile,
            routing_mode=req.routing_mode,
            routing_rule_id=req.routing_rule_id,
            steering_note=req.steering_note,
        )
    except StrictRoutingUnavailableError as exc:
        logger.warning(
            "Chapter estimate strict routing unavailable for campaign '%s' rule '%s' (%s)",
            sanitize_log_value(campaign_id),
            sanitize_log_value(exc.rule_id),
            sanitize_log_value(exc.reason_code),
        )
        raise HTTPException(
            status_code=503,
            detail=format_strict_routing_user_message(exc.rule_name, exc.reason_code),
        ) from exc
    route_exec = _attach_chapter_actor_warning(route_exec, eff)
    chapter_profile = _resolve_chapter_profile_with_ceiling(eff, route_exec, repo)
    estimate = estimate_chapter_generation(
        turn_slice,
        bundle,
        chapter_profile=chapter_profile,
        chapter_max_tokens=eff.chapter_max_tokens,
        pov_mode=req.pov_mode,
        length_preset=req.length_preset,
        steering_note=req.steering_note,
    )
    return estimate.model_copy(
        update={
            "routing_decision": route_exec.decision,
            "classification_deferred": classification_deferred,
        }
    )


@router.post("/api/campaigns/{campaign_id}/chapters", response_model=ChapterCreateResponse)
async def create_campaign_chapter(
    campaign_id: str,
    req: ChapterCreateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> ChapterCreateResponse:
    """Create the next contiguous chapter on the active branch."""
    async with campaign_turn_gate.lock_for(campaign_id):
        repo = _resolve_facade_attr("get_repo", get_repo)()
        try:
            chapter, bundle = await asyncio.to_thread(
                repo.create_campaign_chapter,
                campaign_id,
                req.end_turn_id,
                owner_id=current_user.id,
                title=req.title,
                summary=req.summary,
                novel_prose=req.novel_prose,
                pov_mode=req.pov_mode,
                length_preset=req.length_preset,
                steering_note=req.steering_note,
                generate=req.generate,
            )
            return ChapterCreateResponse(chapter=chapter, bundle=bundle)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ChapterBoundaryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/campaigns/{campaign_id}/chapters/{chapter_id}/generate/stream")
async def stream_campaign_chapter_generation(
    campaign_id: str,
    chapter_id: str,
    req: ChapterGenerateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> StreamingResponse:
    """Stream novel prose via SSE for an existing chapter, then synthesize title and card summary."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    chapter = next((c for c in bundle.chapters if c.id == chapter_id), None)
    if chapter is None:
        raise HTTPException(status_code=404, detail=f"Chapter '{chapter_id}' not found on the active branch.")
    if chapter.user_edited and not req.overwrite_user_edits:
        raise HTTPException(
            status_code=409,
            detail="This chapter has manual edits. Confirm overwrite before regenerating.",
        )

    idx_by_id = {t.id: i for i, t in enumerate(bundle.active_branch_turns)}
    start_idx = idx_by_id.get(chapter.start_turn_id)
    end_idx = idx_by_id.get(chapter.end_turn_id)
    if start_idx is None or end_idx is None or start_idx > end_idx:
        raise HTTPException(status_code=409, detail="Chapter boundaries are not valid on the active branch.")
    turn_slice = bundle.active_branch_turns[start_idx : end_idx + 1]

    world = repo.get_world(bundle.campaign.world_id)
    eff = _resolve_facade_attr("resolve_effective_models", resolve_effective_models)(current_user.id)
    resolved_prompts = repo.resolve_effective_prompts(
        user_id=current_user.id,
        campaign_id=campaign_id,
    )
    active_llm = _resolve_facade_attr("llm_client", llm_client)
    tab_id = relay_tab_context.get()

    async with campaign_turn_gate.lock_for(campaign_id):
        await asyncio.to_thread(
            repo.update_campaign_chapter_generation,
            campaign_id,
            chapter_id,
            status="generating",
            clear_error=True,
            pov_mode=req.pov_mode,
            length_preset=req.length_preset,
            steering_note=req.steering_note.strip(),
            prose_model_name=(eff.chapter_actor_profile or eff.actor).model,
        )

    async def event_stream() -> AsyncIterator[str]:
        user_tok = relay_user_context.set(current_user.id)
        tab_tok = relay_tab_context.set(tab_id)
        streamed_parts: list[str] = []
        keep_title = bool(req.keep_existing_title and chapter.title.strip())
        final_title = chapter.title.strip() if keep_title else chapter.title.strip()
        final_summary = chapter.summary.strip()
        completed = False

        try:
            route_exec = await _resolve_chapter_stream_route(
                turn_slice=turn_slice,
                eff=eff,
                req=req,
                world_name=world.name,
                resolved_prompts=resolved_prompts,
            )
            chapter_profile = _resolve_chapter_profile_with_ceiling(eff, route_exec, repo)
            yield _sse_packet("routing", route_exec.decision.model_dump())

            for ch_attempt in range(2):
                try:
                    async for evt in stream_chapter_novelization(
                        turn_slice,
                        bundle,
                        world_name=world.name,
                        chapter_number=chapter.chapter_number,
                        chapter_profile=chapter_profile,
                        clerk_profile=route_exec.clerk_profile,
                        chapter_max_tokens=eff.chapter_max_tokens,
                        resolved_prompts=resolved_prompts,
                        pov_mode=req.pov_mode,
                        length_preset=req.length_preset,
                        steering_note=req.steering_note,
                        routing_prompt_addendum=route_exec.prompt_addendum,
                        existing_title=chapter.title,
                        keep_existing_title=keep_title,
                        llm=active_llm,
                    ):
                        ev_type = evt.get("event")
                        if ev_type == "phase":
                            yield _sse_packet("phase", dict(evt))
                        elif ev_type == "delta":
                            delta_text = str(evt.get("text") or "")
                            if delta_text:
                                streamed_parts.append(delta_text)
                                yield _sse_packet("token", {"text": delta_text})
                        elif ev_type == "metadata":
                            if not keep_title:
                                final_title = str(evt.get("title") or final_title)
                            final_summary = str(evt.get("summary") or final_summary)
                            yield _sse_packet("metadata", {"title": final_title, "summary": final_summary})
                        elif ev_type == "complete":
                            final_prose = str(evt.get("novel_prose") or "".join(streamed_parts)).strip()
                            async with campaign_turn_gate.lock_for(campaign_id):
                                await asyncio.to_thread(
                                    repo.update_campaign_chapter_generation,
                                    campaign_id,
                                    chapter_id,
                                    status="ready",
                                    title=final_title,
                                    summary=final_summary,
                                    novel_prose=final_prose,
                                    clear_error=True,
                                    user_edited=False,
                                    prose_model_name=chapter_profile.model,
                                )
                                updated_bundle = await asyncio.to_thread(
                                    repo.get_campaign_state_bundle,
                                    campaign_id,
                                    owner_id=current_user.id,
                                )
                            completed = True
                            yield _sse_packet(
                                "done",
                                {
                                    "chapter_id": chapter_id,
                                    "bundle": updated_bundle.model_dump(),
                                },
                            )
                    break
                except ContentFilterBlockedError:
                    if (
                        ch_attempt == 0
                        and not streamed_parts
                        and not route_exec.decision.fallback_triggered
                    ):
                        fb_exec = resolve_fallback_rule(
                            eff.model_routing,
                            default_actor=eff.actor,
                            default_clerk=eff.clerk,
                            fallback_reason="chapter_content_filter",
                            prior_decision=route_exec.decision,
                        )
                        if fb_exec is not None and not profiles_match(
                            fb_exec.actor_profile, route_exec.actor_profile
                        ):
                            route_exec = fb_exec
                            chapter_profile = _resolve_chapter_profile_with_ceiling(
                                eff, route_exec, repo
                            )
                            yield _sse_packet("routing", route_exec.decision.model_dump())
                            continue
                    raise
        except StrictRoutingUnavailableError as exc:
            logger.warning(
                "Chapter generation strict routing unavailable for campaign '%s' rule '%s' (%s)",
                sanitize_log_value(campaign_id),
                sanitize_log_value(exc.rule_id),
                sanitize_log_value(exc.reason_code),
            )
            msg = format_strict_routing_user_message(exc.rule_name, exc.reason_code)
            async with campaign_turn_gate.lock_for(campaign_id):
                await asyncio.to_thread(
                    repo.update_campaign_chapter_generation,
                    campaign_id,
                    chapter_id,
                    status="error",
                    error_message=msg,
                )
            yield _sse_packet("error", {"detail": msg})
        except ContentFilterBlockedError:
            logger.warning(
                "Chapter generation content filter blocked for campaign '%s' chapter '%s'",
                sanitize_log_value(campaign_id),
                sanitize_log_value(chapter_id),
            )
            msg = "The selected model's safety filter blocked this chapter. Choose another routing rule or configure a safety fallback rule."
            async with campaign_turn_gate.lock_for(campaign_id):
                await asyncio.to_thread(
                    repo.update_campaign_chapter_generation,
                    campaign_id,
                    chapter_id,
                    status="error",
                    error_message=msg,
                )
            yield _sse_packet("error", {"detail": msg})
        except asyncio.CancelledError:
            partial = "".join(streamed_parts).strip()
            preserve_prose = partial if len(partial) >= 80 else chapter.novel_prose
            async with campaign_turn_gate.lock_for(campaign_id):
                await asyncio.to_thread(
                    repo.update_campaign_chapter_generation,
                    campaign_id,
                    chapter_id,
                    status="draft",
                    novel_prose=preserve_prose,
                    clear_error=True,
                )
            return
        except RelayUnavailableError:
            logger.warning(
                "Chapter generation relay offline for campaign '%s'",
                sanitize_log_value(campaign_id),
            )
            msg = "Browser inference relay is not connected. Keep this browser tab open and check your provider in Profile."
            async with campaign_turn_gate.lock_for(campaign_id):
                await asyncio.to_thread(
                    repo.update_campaign_chapter_generation,
                    campaign_id,
                    chapter_id,
                    status="error",
                    error_message=msg,
                )
            yield _sse_packet("error", {"detail": msg})
        except RelayRemoteError as exc:
            logger.warning(
                "Chapter generation browser driver error (%s) for campaign '%s'",
                sanitize_log_value(exc.code),
                sanitize_log_value(campaign_id),
            )
            msg = _RELAY_ERROR_MESSAGES.get(exc.code, _RELAY_ERROR_MESSAGES["inference_failed"])
            async with campaign_turn_gate.lock_for(campaign_id):
                await asyncio.to_thread(
                    repo.update_campaign_chapter_generation,
                    campaign_id,
                    chapter_id,
                    status="error",
                    error_message=msg,
                )
            yield _sse_packet("error", {"detail": msg})
        except ProviderUnavailableError as exc:
            logger.warning(
                "Chapter generation provider unavailable (%s) for campaign '%s'",
                sanitize_log_value(exc.code),
                sanitize_log_value(campaign_id),
            )
            msg = "The configured Prose LLM provider is unavailable. Check your provider settings."
            async with campaign_turn_gate.lock_for(campaign_id):
                await asyncio.to_thread(
                    repo.update_campaign_chapter_generation,
                    campaign_id,
                    chapter_id,
                    status="error",
                    error_message=msg,
                )
            yield _sse_packet("error", {"detail": msg})
        except Exception as exc:
            if settings.allow_offline_fallback and not streamed_parts and not completed:
                fb_prose, fb_title, fb_summary = build_offline_chapter_prose(
                    turn_slice, bundle, chapter_number=chapter.chapter_number
                )
                use_title = chapter.title.strip() if keep_title else fb_title
                async with campaign_turn_gate.lock_for(campaign_id):
                    await asyncio.to_thread(
                        repo.update_campaign_chapter_generation,
                        campaign_id,
                        chapter_id,
                        status="ready",
                        title=use_title,
                        summary=fb_summary,
                        novel_prose=fb_prose,
                        clear_error=True,
                        user_edited=False,
                    )
                    updated_bundle = await asyncio.to_thread(
                        repo.get_campaign_state_bundle,
                        campaign_id,
                        owner_id=current_user.id,
                    )
                yield _sse_packet("token", {"text": fb_prose})
                yield _sse_packet("metadata", {"title": use_title, "summary": fb_summary})
                yield _sse_packet("done", {"chapter_id": chapter_id, "bundle": updated_bundle.model_dump()})
                return
            logger.warning(
                "Chapter generation failed for campaign '%s' chapter '%s': %s",
                sanitize_log_value(campaign_id),
                sanitize_log_value(chapter_id),
                sanitize_log_value(type(exc).__name__),
            )
            msg = "Chapter generation failed. Check your model provider or edit the chapter manually."
            partial = "".join(streamed_parts).strip()
            async with campaign_turn_gate.lock_for(campaign_id):
                await asyncio.to_thread(
                    repo.update_campaign_chapter_generation,
                    campaign_id,
                    chapter_id,
                    status="error",
                    novel_prose=partial if len(partial) >= 80 else chapter.novel_prose,
                    error_message=msg,
                )
            yield _sse_packet("error", {"detail": msg})
        finally:
            relay_tab_context.reset(tab_tok)
            relay_user_context.reset(user_tok)

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers=_CHAPTER_SSE_HEADERS)


@router.patch("/api/campaigns/{campaign_id}/chapters/{chapter_id}", response_model=CampaignStateBundle)
async def update_campaign_chapter(
    campaign_id: str,
    chapter_id: str,
    req: ChapterUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Manually edit a chapter's title, one-line summary, or Markdown novel prose."""
    async with campaign_turn_gate.lock_for(campaign_id):
        repo = _resolve_facade_attr("get_repo", get_repo)()
        try:
            return await asyncio.to_thread(
                repo.update_campaign_chapter_content,
                campaign_id,
                chapter_id,
                owner_id=current_user.id,
                title=req.title,
                summary=req.summary,
                novel_prose=req.novel_prose,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ChapterBoundaryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/api/campaigns/{campaign_id}/chapters/{chapter_id}/boundary", response_model=CampaignStateBundle)
async def update_campaign_chapter_boundary(
    campaign_id: str,
    chapter_id: str,
    req: ChapterBoundaryUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Move a chapter's closing boundary while keeping active-branch chapters contiguous."""
    async with campaign_turn_gate.lock_for(campaign_id):
        repo = _resolve_facade_attr("get_repo", get_repo)()
        try:
            return await asyncio.to_thread(
                repo.update_campaign_chapter_boundary,
                campaign_id,
                chapter_id,
                req.end_turn_id,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ChapterBoundaryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/campaigns/{campaign_id}/chapters/{chapter_id}/split", response_model=CampaignStateBundle)
async def split_campaign_chapter(
    campaign_id: str,
    chapter_id: str,
    req: ChapterSplitRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Split an existing chapter into two contiguous chapters after an interior turn."""
    async with campaign_turn_gate.lock_for(campaign_id):
        repo = _resolve_facade_attr("get_repo", get_repo)()
        try:
            return await asyncio.to_thread(
                repo.split_campaign_chapter,
                campaign_id,
                chapter_id,
                req.split_after_turn_id,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ChapterBoundaryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/campaigns/{campaign_id}/chapters/{chapter_id}/merge", response_model=CampaignStateBundle)
async def merge_campaign_chapters(
    campaign_id: str,
    chapter_id: str,
    req: ChapterMergeRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Merge a chapter with its immediate previous or next neighbor on the active branch."""
    async with campaign_turn_gate.lock_for(campaign_id):
        repo = _resolve_facade_attr("get_repo", get_repo)()
        try:
            return await asyncio.to_thread(
                repo.merge_campaign_chapters,
                campaign_id,
                chapter_id,
                req.merge_with,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ChapterBoundaryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/api/campaigns/{campaign_id}/chapters/{chapter_id}", response_model=CampaignStateBundle)
async def delete_campaign_chapter(
    campaign_id: str,
    chapter_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Reopen/delete the latest closed chapter on the active branch without deleting turns."""
    async with campaign_turn_gate.lock_for(campaign_id):
        repo = _resolve_facade_attr("get_repo", get_repo)()
        try:
            return await asyncio.to_thread(
                repo.delete_latest_campaign_chapter,
                campaign_id,
                chapter_id,
                owner_id=current_user.id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ChapterBoundaryConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
