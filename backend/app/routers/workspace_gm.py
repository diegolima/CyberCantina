"""Global Workspace Neuromancer REST & SSE streaming routes."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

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
from app.engine.llm_client import ToolsUnsupportedError, llm_client
from app.engine.workspace_gm import (
    WorkspaceGmPreparedContext,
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
from app.schemas.auth import UserProfile
from app.schemas.workspace_gm import (
    WorkspaceGmChatRequest,
    WorkspaceGmMentionCategory,
    WorkspaceGmMentionsResponse,
    WorkspaceGmMessagesResponse,
    WorkspaceGmSourceRef,
    WorkspaceGmStatusResponse,
)
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.routers.workspace_gm")
router = APIRouter(tags=["workspace-gm"])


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
) -> AsyncIterator[str]:
    async with contextlib.aclosing(
        active_llm.stream_chat(messages, profile=gm_profile, disable_reasoning=True)
    ) as stream_it:
        async for raw_delta in stream_it:
            clean_delta = tag_filter.feed(raw_delta)
            if clean_delta:
                chunks.append(clean_delta)
                yield _sse_packet("token", {"text": clean_delta})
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
                    elif ev_kind == "extra_sources":
                        _append_unique_sources(merged_sources, list(ev_val))
                    elif ev_kind == "final_text" and ev_val:
                        chunks.append(ev_val)
                        yield _sse_packet("token", {"text": ev_val})
                    elif ev_kind == "fallback_stream":
                        async for pkt in _stream_plain_chat(
                            active_llm=active_llm,
                            messages=list(ev_val),
                            gm_profile=gm_profile,
                            tag_filter=tag_filter,
                            chunks=chunks,
                        ):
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
        async for pkt in _stream_plain_chat(
            active_llm=active_llm,
            messages=prep.messages,
            gm_profile=gm_profile,
            tag_filter=tag_filter,
            chunks=chunks,
        ):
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
    )
    return WorkspaceGmMentionsResponse(items=items)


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

    gm_tools_enabled = bool(getattr(eff, "gm_tools_enabled", False))
    dispatch_mode = get_effective_agent_dispatch_mode(current_user.id)
    disclosure_mode = get_effective_persona_disclosure_mode(current_user.id)
    origin_tab_id = relay_tab_context.get()

    async def _sse_generator() -> AsyncIterator[str]:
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
            async for pkt in _run_tool_or_fallback(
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
            ):
                yield pkt

            assistant_text = "".join(chunks).strip()
            if not assistant_text:
                yield _sse_packet(
                    "error",
                    {
                        "detail": "Neuromancer returned an empty response. Try rephrasing or adjusting max tokens."
                    },
                )
                return

            user_msg, asst_msg = repo.append_workspace_gm_message_pair(
                user_id=current_user.id,
                user_content=req.message,
                active_context=req.active_context,
                user_mentions=req.mentions,
                assistant_content=assistant_text,
                sources=merged_sources,
            )
            yield _sse_packet(
                "done",
                {
                    "user_message": user_msg.model_dump(),
                    "assistant_message": asst_msg.model_dump(),
                },
            )
        except RelayUnavailableError:
            logger.warning("Workspace GM relay offline for user '%s'", sanitize_log_value(current_user.id))
            yield _sse_packet(
                "error",
                {
                    "detail": (
                        "Browser inference relay is not connected. Keep this browser tab open "
                        "and check your Local Ollama or WebGPU provider."
                    )
                },
            )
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

    return StreamingResponse(
        _sse_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
