"""Global Workspace Neuromancer REST & SSE streaming routes."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import UTC, datetime
import json
import logging
import threading
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
import httpx

from app.auth import get_current_user
from app.config import settings
from app.dependencies import (
    get_effective_agent_dispatch_mode,
    get_effective_persona_disclosure_mode,
    get_repo,
    resolve_effective_models,
    resolve_gm_profile,
)
from app.engine.gm_talk import ReasoningTagStreamFilter
from app.engine.llm_client import EmptyTruncatedOutputError, ToolsUnsupportedError, llm_client
from app.engine.workspace_gm.proposals_common import merge_inline_edited_value
from app.engine.workspace_gm import (
    ProposalConflictError,
    ProposalForbiddenError,
    ProposalNotFoundError,
    ProposalValidationError,
    WorkspaceGmPreparedContext,
    apply_asset_proposal,
    apply_config_proposal,
    apply_note_proposal,
    apply_workspace_non_tool_fallback,
    build_workspace_gm_context,
    evaluate_workspace_gm_availability,
    run_workspace_gm_tool_loop,
    search_workspace_gm_mentions,
)
from app.providers.local_relay import (
    RelayRemoteError,
    RelayUnavailableError,
    relay_tab_context,
    relay_user_context,
)
from app.routers.campaign_routes.turn_streaming import _RELAY_ERROR_MESSAGES
from app.routers.sse_keepalive import (
    DEFAULT_SSE_KEEPALIVE_INTERVAL_SECONDS,
    stream_with_sse_keepalive,
)
from app.schemas.auth import UserProfile
from app.schemas.workspace_gm import (
    WorkspaceGmChatRequest,
    WorkspaceGmMentionCategory,
    WorkspaceGmMentionsResponse,
    WorkspaceGmMessagesResponse,
    WorkspaceGmProposal,
    WorkspaceGmProposalActionResponse,
    WorkspaceGmProposalApplyRequest,
    WorkspaceGmProposalApplyResponse,
    WorkspaceGmSourceRef,
    WorkspaceGmStatusResponse,
)
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.routers.workspace_gm")
router = APIRouter(tags=["workspace-gm"])
SSE_KEEPALIVE_INTERVAL_SECONDS = DEFAULT_SSE_KEEPALIVE_INTERVAL_SECONDS
_INFLIGHT_PROPOSAL_LOCK = threading.Lock()
_INFLIGHT_PROPOSAL_ACTIONS: set[tuple[str, str, str]] = set()


def _claim_proposal_action(user_id: str, message_id: str, proposal_id: str) -> tuple[str, str, str]:
    key = (user_id, message_id, proposal_id)
    with _INFLIGHT_PROPOSAL_LOCK:
        if key in _INFLIGHT_PROPOSAL_ACTIONS:
            raise HTTPException(
                status_code=409,
                detail="This proposal is already being processed.",
            )
        _INFLIGHT_PROPOSAL_ACTIONS.add(key)
    return key


def _release_proposal_action(key: tuple[str, str, str]) -> None:
    with _INFLIGHT_PROPOSAL_LOCK:
        _INFLIGHT_PROPOSAL_ACTIONS.discard(key)


def _sse_packet(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _append_unique_sources(
    target: list[WorkspaceGmSourceRef], incoming: list[WorkspaceGmSourceRef]
) -> None:
    seen = {(s.kind, s.id) for s in target}
    for src in incoming:
        key = (src.kind, src.id)
        if key not in seen:
            seen.add(key)
            target.append(src)


async def _stream_plain_chat(
    *,
    active_llm: Any,
    messages: list[dict[str, str]],
    gm_profile: Any,
    tag_filter: ReasoningTagStreamFilter,
    chunks: list[str],
    truncation_state: dict[str, bool] | None = None,
) -> AsyncIterator[str]:
    try:
        async with contextlib.aclosing(
            active_llm.stream_chat(messages, profile=gm_profile, disable_reasoning=True)
        ) as stream_it:
            async for raw_delta in stream_it:
                clean_delta = tag_filter.feed(raw_delta)
                if clean_delta:
                    chunks.append(clean_delta)
                    yield _sse_packet("token", {"text": clean_delta})
    except EmptyTruncatedOutputError:
        if truncation_state is not None:
            truncation_state["truncated_empty"] = True
        return
    tail = tag_filter.flush()
    if tail:
        chunks.append(tail)
        yield _sse_packet("token", {"text": tail})


async def _run_tool_or_fallback(
    *,
    repo: Any,
    user: UserProfile,
    eff: Any,
    prep: WorkspaceGmPreparedContext,
    gm_profile: Any,
    gm_tools_enabled: bool,
    req: WorkspaceGmChatRequest,
    dispatch_mode: str,
    disclosure_mode: str,
    active_llm: Any,
    tag_filter: ReasoningTagStreamFilter,
    chunks: list[str],
    merged_sources: list[WorkspaceGmSourceRef],
    staged_proposals: list[WorkspaceGmProposal],
    truncation_state: dict[str, bool],
) -> AsyncIterator[str]:
    run_plain = not gm_tools_enabled
    if gm_tools_enabled:
        try:
            async with contextlib.aclosing(
                run_workspace_gm_tool_loop(
                    repo,
                    user=user,
                    eff=eff,
                    app_settings=settings,
                    prep=prep,
                    gm_profile=gm_profile,
                    effective_dispatch_mode=dispatch_mode,
                    effective_disclosure_mode=disclosure_mode,
                    llm_client_override=active_llm,
                )
            ) as loop_it:
                async for ev_kind, ev_val in loop_it:
                    if ev_kind == "tool_status":
                        yield _sse_packet("tool_status", ev_val)
                    elif ev_kind == "notice":
                        yield _sse_packet("notice", {"detail": str(ev_val)})
                    elif ev_kind == "truncated_empty":
                        truncation_state["truncated_empty"] = True
                    elif ev_kind == "extra_sources":
                        _append_unique_sources(merged_sources, list(ev_val))
                    elif ev_kind == "proposal":
                        prop_obj = WorkspaceGmProposal.model_validate(ev_val)
                        staged_proposals.append(prop_obj)
                        yield _sse_packet("proposal", prop_obj.model_dump())
                    elif ev_kind == "final_text" and ev_val:
                        chunks.append(ev_val)
                        yield _sse_packet("token", {"text": ev_val})
                    elif ev_kind == "fallback_stream":
                        async with contextlib.aclosing(
                            _stream_plain_chat(
                                active_llm=active_llm,
                                messages=list(ev_val),
                                gm_profile=gm_profile,
                                tag_filter=tag_filter,
                                chunks=chunks,
                                truncation_state=truncation_state,
                            )
                        ) as plain_it:
                            async for pkt in plain_it:
                                yield pkt
        except ToolsUnsupportedError:
            logger.info(
                "Workspace GM tools unsupported for model '%s'; using Read-Only Advisory fallback.",
                sanitize_log_value(gm_profile.model),
            )
            yield _sse_packet(
                "notice",
                {
                    "detail": (
                        "The active GM model or provider does not support native tools; "
                        "answered in Read-Only Advisory Mode."
                    )
                },
            )
            prep.mechanics_needs_fallback = True
            added = apply_workspace_non_tool_fallback(
                prep,
                user_message=req.message,
                repo=repo,
                user=user,
                eff=eff,
                app_settings=settings,
                effective_dispatch_mode=dispatch_mode,
                effective_disclosure_mode=disclosure_mode,
            )
            _append_unique_sources(merged_sources, added)
            run_plain = True

    if run_plain:
        async with contextlib.aclosing(
            _stream_plain_chat(
                active_llm=active_llm,
                messages=prep.messages,
                gm_profile=gm_profile,
                tag_filter=tag_filter,
                chunks=chunks,
                truncation_state=truncation_state,
            )
        ) as plain_it:
            async for pkt in plain_it:
                yield pkt


@router.get("/api/workspace/gm/status", response_model=WorkspaceGmStatusResponse)
async def get_workspace_gm_status(
    probe: bool = Query(default=False),
    current_user: UserProfile = Depends(get_current_user),
) -> WorkspaceGmStatusResponse:
    """Return effective GM model availability and configuration metadata for Workspace Neuromancer."""
    repo = get_repo()
    eff = resolve_effective_models(current_user.id)
    gm_profile, gm_role = resolve_gm_profile(eff)
    return await evaluate_workspace_gm_availability(
        repo=repo,
        user=current_user,
        eff=eff,
        gm_profile=gm_profile,
        gm_role=gm_role,
        probe_if_needed=probe,
    )


@router.get("/api/workspace/gm/messages", response_model=WorkspaceGmMessagesResponse)
async def get_workspace_gm_messages(
    current_user: UserProfile = Depends(get_current_user),
) -> WorkspaceGmMessagesResponse:
    """Return persisted Workspace Neuromancer messages and current GM availability status."""
    repo = get_repo()
    eff = resolve_effective_models(current_user.id)
    gm_profile, gm_role = resolve_gm_profile(eff)
    status = await evaluate_workspace_gm_availability(
        repo=repo,
        user=current_user,
        eff=eff,
        gm_profile=gm_profile,
        gm_role=gm_role,
        probe_if_needed=False,
    )
    messages = repo.list_workspace_gm_messages(current_user.id)
    return WorkspaceGmMessagesResponse(messages=messages, status=status)


@router.delete("/api/workspace/gm/messages")
def clear_workspace_gm_messages(
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, object]:
    """Delete all persisted Workspace Neuromancer messages for the current user."""
    repo = get_repo()
    deleted = repo.clear_workspace_gm_messages(current_user.id)
    return {"cleared": True, "deleted": deleted}


@router.get("/api/workspace/gm/mentions", response_model=WorkspaceGmMentionsResponse)
def search_workspace_gm_mention_candidates(
    category: WorkspaceGmMentionCategory | None = Query(default=None),
    q: str = Query(default=""),
    limit: int = Query(default=25, ge=1, le=50),
    active_world_id: str | None = Query(default=None),
    current_user: UserProfile = Depends(get_current_user),
) -> WorkspaceGmMentionsResponse:
    """Return owner-scoped and role-scoped `@` mention candidates for Workspace Neuromancer."""
    repo = get_repo()
    items = search_workspace_gm_mentions(
        repo,
        user=current_user,
        category=category,
        q=q,
        limit=limit,
        active_world_id=active_world_id,
    )
    return WorkspaceGmMentionsResponse(items=items)


async def _stream_workspace_gm_sse(
    *,
    repo: Any,
    current_user: UserProfile,
    eff: Any,
    gm_profile: Any,
    gm_role: str,
    gm_tools_enabled: bool,
    dispatch_mode: str,
    disclosure_mode: str,
    origin_tab_id: str | None,
    req: WorkspaceGmChatRequest,
) -> AsyncIterator[str]:
    user_tok = relay_user_context.set(current_user.id)
    tab_tok = relay_tab_context.set(origin_tab_id)
    try:
        prep = build_workspace_gm_context(
            repo,
            user=current_user,
            eff=eff,
            app_settings=settings,
            user_message=req.message,
            active_context=req.active_context,
            mentions=req.mentions,
            context_size=int(gm_profile.context_size or 8192),
            gm_max_tokens=gm_profile.max_tokens,
            gm_tools_enabled=gm_tools_enabled,
            effective_dispatch_mode=dispatch_mode,
            effective_disclosure_mode=disclosure_mode,
        )
        yield _sse_packet(
            "meta",
            {
                "model_role": gm_role,
                "model": gm_profile.model,
                "temperature": gm_profile.temperature,
                "max_tokens": gm_profile.max_tokens,
                "tools_enabled": gm_tools_enabled,
                "pinned_mentions": [s.model_dump() for s in prep.pinned_sources],
                "sources": [s.model_dump() for s in prep.all_sources],
            },
        )
        tag_filter = ReasoningTagStreamFilter()
        chunks: list[str] = []
        merged_sources = list(prep.all_sources)
        staged_proposals: list[WorkspaceGmProposal] = []
        truncation_state = {"truncated_empty": False}
        async with contextlib.aclosing(
            _run_tool_or_fallback(
                repo=repo,
                user=current_user,
                eff=eff,
                prep=prep,
                gm_profile=gm_profile,
                gm_tools_enabled=gm_tools_enabled,
                req=req,
                dispatch_mode=dispatch_mode,
                disclosure_mode=disclosure_mode,
                active_llm=llm_client,
                tag_filter=tag_filter,
                chunks=chunks,
                merged_sources=merged_sources,
                staged_proposals=staged_proposals,
                truncation_state=truncation_state,
            )
        ) as stream_it:
            async for pkt in stream_it:
                yield pkt

        assistant_text = "".join(chunks).strip()
        if not assistant_text and staged_proposals:
            assistant_text = f"Staged {len(staged_proposals)} change proposal(s) for review below."
            yield _sse_packet("token", {"text": assistant_text})
        if not assistant_text:
            err_msg = (
                "Neuromancer hit the output token limit before finishing this response. "
                "Try scoping edits to one container or fewer locations at a time, or increase GM max tokens."
                if truncation_state["truncated_empty"]
                else "Neuromancer returned an empty response. Try rephrasing, scoping large edits to a smaller batch, or adjusting max tokens."
            )
            yield _sse_packet("error", {"detail": err_msg})
            return

        user_msg, asst_msg = repo.append_workspace_gm_message_pair(
            user_id=current_user.id,
            user_content=req.message,
            active_context=req.active_context,
            user_mentions=req.mentions,
            assistant_content=assistant_text,
            sources=merged_sources,
            assistant_proposals=staged_proposals,
        )
        yield _sse_packet("done", {"user_message": user_msg.model_dump(), "assistant_message": asst_msg.model_dump()})
    except RelayUnavailableError:
        logger.warning("Workspace GM relay offline for user '%s'", sanitize_log_value(current_user.id))
        yield _sse_packet("error", {"detail": "Browser inference relay is not connected. Keep this browser tab open and check your Local Ollama or WebGPU provider."})
    except RelayRemoteError as exc:
        logger.warning(
            "Workspace GM browser driver error (%s) for user '%s'",
            sanitize_log_value(exc.code),
            sanitize_log_value(current_user.id),
        )
        msg = _RELAY_ERROR_MESSAGES.get(exc.code, _RELAY_ERROR_MESSAGES["inference_failed"])
        yield _sse_packet("error", {"detail": msg})
    except asyncio.CancelledError:
        return
    except (httpx.TimeoutException, TimeoutError):
        logger.warning(
            "Workspace GM stream timed out for user '%s'",
            sanitize_log_value(current_user.id),
        )
        yield _sse_packet(
            "error",
            {
                "detail": (
                    "Neuromancer timed out waiting for the model provider. "
                    "For large multi-field edits, try requesting fewer changes at once or increasing the model timeout."
                )
            },
        )
    except Exception as exc:
        logger.warning(
            "Workspace GM stream failed for user '%s': %s",
            sanitize_log_value(current_user.id),
            sanitize_log_value(type(exc).__name__),
        )
        yield _sse_packet(
            "error",
            {"detail": "Neuromancer could not generate a response. Check your model provider and try again."},
        )
    finally:
        relay_tab_context.reset(tab_tok)
        relay_user_context.reset(user_tok)


@router.post("/api/workspace/gm/chat")
async def stream_workspace_gm_chat(
    req: WorkspaceGmChatRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> StreamingResponse:
    """Stream an out-of-campaign Workspace Neuromancer reply over SSE (Phase 1 read-only)."""
    repo = get_repo()
    eff = resolve_effective_models(current_user.id)
    gm_profile, gm_role = resolve_gm_profile(eff)
    status = await evaluate_workspace_gm_availability(
        repo=repo,
        user=current_user,
        eff=eff,
        gm_profile=gm_profile,
        gm_role=gm_role,
        probe_if_needed=True,
    )
    if not status.available:
        raise HTTPException(status_code=409, detail=status.detail)

    stream_src = _stream_workspace_gm_sse(
        repo=repo,
        current_user=current_user,
        eff=eff,
        gm_profile=gm_profile,
        gm_role=gm_role,
        gm_tools_enabled=bool(getattr(eff, "gm_tools_enabled", False)),
        dispatch_mode=get_effective_agent_dispatch_mode(current_user.id),
        disclosure_mode=get_effective_persona_disclosure_mode(current_user.id),
        origin_tab_id=relay_tab_context.get(),
        req=req,
    )
    return StreamingResponse(
        stream_with_sse_keepalive(
            stream_src, interval_seconds=SSE_KEEPALIVE_INTERVAL_SECONDS
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _find_message_proposal_idx(
    repo: Any, *, user_id: str, message_id: str, proposal_id: str
) -> tuple[Any, int, WorkspaceGmProposal]:
    msg = repo.get_workspace_gm_message(user_id=user_id, message_id=message_id)
    if msg is None:
        raise HTTPException(status_code=404, detail="Proposal message was not found.")
    for idx, prop in enumerate(msg.proposals):
        if prop.proposal_id == proposal_id:
            return msg, idx, prop
    raise HTTPException(status_code=404, detail="Proposal was not found on this message.")


@router.post(
    "/api/workspace/gm/proposals/{message_id}/{proposal_id}/apply",
    response_model=WorkspaceGmProposalApplyResponse,
)
async def apply_workspace_gm_proposal(
    message_id: str,
    proposal_id: str,
    req: WorkspaceGmProposalApplyRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> WorkspaceGmProposalApplyResponse:
    """Validate selection + optimistic concurrency and atomically commit approved proposal edits."""
    action_key = _claim_proposal_action(current_user.id, message_id, proposal_id)
    try:
        repo = get_repo()
        msg, prop_idx, proposal = _find_message_proposal_idx(
            repo,
            user_id=current_user.id,
            message_id=message_id,
            proposal_id=proposal_id,
        )
        if proposal.status != "pending":
            raise HTTPException(
                status_code=409,
                detail="This proposal has already been resolved and cannot be applied again.",
            )

        valid_ids = {chg.change_id for chg in proposal.changes}
        selected_ids: list[str] = []
        seen_ids: set[str] = set()
        for cid in req.selected_change_ids:
            if cid not in valid_ids:
                raise HTTPException(
                    status_code=400,
                    detail="One or more selected change IDs are invalid for this proposal.",
                )
            if cid not in seen_ids:
                seen_ids.add(cid)
                selected_ids.append(cid)
        if not selected_ids:
            raise HTTPException(status_code=400, detail="Select at least one proposed change to apply.")

        selected_items = [chg for chg in proposal.changes if chg.change_id in seen_ids]
        try:
            if proposal.domain == "asset":
                forked, applied_target_id, updated_asset = await apply_asset_proposal(
                    repo,
                    current_user,
                    proposal,
                    selected_items=selected_items,
                    edited_values=req.edited_values,
                )
            elif proposal.domain == "note":
                forked, applied_target_id, updated_asset = apply_note_proposal(
                    repo,
                    current_user,
                    proposal,
                    selected_items=selected_items,
                    edited_values=req.edited_values,
                )
            elif proposal.domain == "config":
                forked, applied_target_id, updated_asset = apply_config_proposal(
                    repo,
                    current_user,
                    proposal,
                    selected_items=selected_items,
                    edited_values=req.edited_values,
                    eff=resolve_effective_models(current_user.id),
                    app_settings=settings,
                    effective_dispatch_mode=get_effective_agent_dispatch_mode(current_user.id),
                    effective_disclosure_mode=get_effective_persona_disclosure_mode(current_user.id),
                )
            else:
                raise HTTPException(
                    status_code=400,
                    detail="This proposal domain is not supported by apply.",
                )
        except HTTPException:
            raise
        except ProposalForbiddenError as exc:
            raise HTTPException(status_code=403, detail=exc.user_message) from exc
        except ProposalValidationError as exc:
            raise HTTPException(status_code=400, detail=exc.user_message) from exc
        except ProposalNotFoundError as exc:
            raise HTTPException(status_code=404, detail=exc.user_message) from exc
        except ProposalConflictError as exc:
            raise HTTPException(status_code=409, detail=exc.user_message) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Target asset was not found.") from exc
        except Exception as exc:
            logger.warning(
                "Workspace GM proposal apply failed for user '%s' proposal '%s': %s",
                sanitize_log_value(current_user.id),
                sanitize_log_value(proposal_id),
                sanitize_log_value(type(exc).__name__),
            )
            raise HTTPException(
                status_code=500,
                detail="Failed to apply selected changes. Please review and try again.",
            ) from exc

        resolved_at = datetime.now(UTC).isoformat()
        updated_changes = [
            chg.model_copy(
                update={
                    "item_status": "applied",
                    "after": merge_inline_edited_value(chg, req.edited_values),
                }
                if chg.change_id in seen_ids
                else {"item_status": "skipped"}
            )
            for chg in proposal.changes
        ]
        new_status = "applied" if len(selected_ids) == len(proposal.changes) else "partially_applied"
        updated_prop = proposal.model_copy(
            update={
                "status": new_status,
                "changes": updated_changes,
                "applied_at": resolved_at,
                "applied_target_id": applied_target_id,
                "applied_change_ids": selected_ids,
            }
        )
        new_proposals = list(msg.proposals)
        new_proposals[prop_idx] = updated_prop
        repo.update_workspace_gm_message_proposals(
            message_id=msg.id,
            user_id=current_user.id,
            proposals=new_proposals,
        )
        logger.info(
            "Workspace GM proposal '%s' (%s) %s by user '%s' (target=%s, forked=%s)",
            sanitize_log_value(proposal_id),
            sanitize_log_value(proposal.target_kind),
            new_status,
            sanitize_log_value(current_user.id),
            sanitize_log_value(applied_target_id),
            forked,
        )
        return WorkspaceGmProposalApplyResponse(
            message_id=msg.id,
            proposal=updated_prop,
            forked=forked,
            target_kind=proposal.target_kind,
            target_id=applied_target_id,
            updated_asset=updated_asset,
        )
    finally:
        _release_proposal_action(action_key)


@router.post(
    "/api/workspace/gm/proposals/{message_id}/{proposal_id}/dismiss",
    response_model=WorkspaceGmProposalActionResponse,
)
async def dismiss_workspace_gm_proposal(
    message_id: str,
    proposal_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> WorkspaceGmProposalActionResponse:
    """Mark one pending Workspace Neuromancer proposal card as dismissed."""
    action_key = _claim_proposal_action(current_user.id, message_id, proposal_id)
    try:
        repo = get_repo()
        msg, prop_idx, proposal = _find_message_proposal_idx(
            repo,
            user_id=current_user.id,
            message_id=message_id,
            proposal_id=proposal_id,
        )
        if proposal.status != "pending":
            raise HTTPException(
                status_code=409,
                detail="This proposal has already been resolved and cannot be dismissed.",
            )

        resolved_at = datetime.now(UTC).isoformat()
        updated_prop = proposal.model_copy(
            update={
                "status": "dismissed",
                "applied_at": resolved_at,
                "changes": [chg.model_copy(update={"item_status": "skipped"}) for chg in proposal.changes],
            }
        )
        new_proposals = list(msg.proposals)
        new_proposals[prop_idx] = updated_prop
        repo.update_workspace_gm_message_proposals(
            message_id=msg.id,
            user_id=current_user.id,
            proposals=new_proposals,
        )
        logger.info(
            "Workspace GM proposal '%s' dismissed by user '%s'",
            sanitize_log_value(proposal_id),
            sanitize_log_value(current_user.id),
        )
        return WorkspaceGmProposalActionResponse(message_id=msg.id, proposal=updated_prop)
    finally:
        _release_proposal_action(action_key)
