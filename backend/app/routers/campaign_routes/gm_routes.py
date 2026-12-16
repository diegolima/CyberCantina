"""GM Talk ('Neuromancer') REST & SSE streaming routes."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
import httpx

from app.auth import get_current_user
from app.dependencies import (
    describe_gm_chapter_model_option,
    get_repo,
    resolve_effective_gm_execution_profile,
    resolve_effective_models,
    resolve_gm_profile,
)
from app.engine.gm_codex import (
    detect_explicit_codex_add_intent,
    draft_world_codex_proposal,
)
from app.engine.gm_talk import (
    ReasoningTagStreamFilter,
    apply_non_tool_mechanics_fallback,
    build_gm_context_and_messages,
    build_offline_gm_reply,
    is_offline_fallback_enabled,
    search_gm_mentions,
)
from app.engine.gm_tools import run_gm_tool_loop
from app.engine.llm_client import EmptyTruncatedOutputError, ToolsUnsupportedError, llm_client
from app.errors import DomainBadRequestError
from app.providers.local_relay import (
    RelayRemoteError,
    RelayUnavailableError,
    relay_tab_context,
    relay_user_context,
)
from app.routers.campaign_routes.gm_character_routes import mask_gm_character_proposals_for_bundle
from app.routers.campaign_routes.gm_spatial_access_routes import (
    _GmTurnProposalBundle,
    mask_gm_messages_for_bundle,
    mask_gm_spatial_access_proposals_for_bundle,
)
from app.routers.campaign_routes.guards import require_owned_campaign
from app.routers.campaign_routes.schemas_and_gate import (
    _resolve_facade_attr,
    logger,
    router,
)
from app.routers.campaign_routes.turn_streaming import _RELAY_ERROR_MESSAGES
from app.routers.sse_keepalive import (
    DEFAULT_SSE_KEEPALIVE_INTERVAL_SECONDS,
    stream_with_sse_keepalive,
)
from app.schemas.auth import UserProfile
from app.schemas.gm import (
    GmChapterProposal,
    GmCharacterProposal,
    GmChatMessage,
    GmChatRequest,
    GmCodexDraftRequest,
    GmCodexDraftResponse,
    GmCodexProposal,
    GmMentionCategory,
    GmMentionsResponse,
    GmMessagesResponse,
    GmMovementProposal,
    GmProposalActionRequest,
    GmSourceRef,
    GmSpatialAccessProposal,
)
from app.security.log_sanitize import sanitize_log_value


SSE_KEEPALIVE_INTERVAL_SECONDS = DEFAULT_SSE_KEEPALIVE_INTERVAL_SECONDS


async def _stream_gm_plain_tokens(
    *,
    active_llm: object,
    messages: list[dict[str, object]],
    gm_profile: object,
    tag_filter: ReasoningTagStreamFilter,
    chunks: list[str],
) -> AsyncIterator[str]:
    """Stream and sanitize plain LLM tokens into SSE packets."""
    async for raw_delta in active_llm.stream_chat(  # type: ignore[attr-defined]
        messages,
        profile=gm_profile,
        disable_reasoning=True,
    ):
        clean_delta = tag_filter.feed(raw_delta)
        if clean_delta:
            chunks.append(clean_delta)
            yield _sse_packet("token", {"text": clean_delta})
    tail = tag_filter.flush()
    if tail:
        chunks.append(tail)
        yield _sse_packet("token", {"text": tail})


def _sse_packet(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _format_gm_stream_error_packet(campaign_id: str, exc: Exception) -> str:
    cid = sanitize_log_value(campaign_id)
    if isinstance(exc, RelayUnavailableError):
        logger.warning("GM Talk relay offline for campaign '%s'", cid)
        detail = (
            "Browser inference relay is not connected. Keep this browser tab open "
            "and check your Local Ollama or WebGPU provider in Profile."
        )
    elif isinstance(exc, RelayRemoteError):
        logger.warning("GM Talk browser driver error (%s) for campaign '%s'", sanitize_log_value(exc.code), cid)
        detail = _RELAY_ERROR_MESSAGES.get(exc.code, _RELAY_ERROR_MESSAGES["inference_failed"])
    elif isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        logger.warning("GM Talk stream timed out for campaign '%s'", cid)
        detail = "Neuromancer timed out waiting for the model provider. Try again or increase the model timeout."
    elif isinstance(exc, EmptyTruncatedOutputError):
        logger.warning("GM Talk stream exhausted max_tokens (%d) for campaign '%s' model '%s'", exc.max_tokens, cid, sanitize_log_value(exc.model))
        detail = exc.user_message
    else:
        logger.warning("GM Talk stream setup failed for campaign '%s': %s", cid, sanitize_log_value(type(exc).__name__))
        detail = "GM response failed. Check your campaign state and model settings."
    return _sse_packet("error", {"detail": detail})


def _append_unique_sources(target: list[GmSourceRef], incoming: list[GmSourceRef]) -> None:
    """Append deduplicated `GmSourceRef` items preserving original insertion order."""
    seen = {(s.kind, s.id) for s in target}
    for src in incoming:
        key = (src.kind, src.id)
        if key not in seen:
            seen.add(key)
            target.append(src)


@router.get("/api/campaigns/{campaign_id}/gm/messages", response_model=GmMessagesResponse)
def get_campaign_gm_messages(
    campaign_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> GmMessagesResponse:
    """Return active-branch GM Talk history, spoiler status, and active GM model summary."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Campaign '{campaign_id}' not found.") from None

    valid_turn_ids = {t.id for t in bundle.active_branch_turns}
    messages = mask_gm_messages_for_bundle(
        repo,
        bundle,
        repo.list_gm_messages_for_branch(campaign_id, valid_turn_ids),
        owner_id=current_user.id,
    )
    eff = _resolve_facade_attr("resolve_effective_models", resolve_effective_models)(current_user.id)
    gm_profile, gm_role = resolve_gm_profile(eff)
    chap_opt = describe_gm_chapter_model_option(eff)
    return GmMessagesResponse(
        messages=messages,
        unlock_lore=bool(bundle.campaign.world_settings.unlock_lore),
        gm_model_role=gm_role,
        gm_model_name=gm_profile.model,
        gm_temperature=gm_profile.temperature,
        gm_max_tokens=gm_profile.max_tokens,
        gm_tools_enabled=bool(getattr(eff, "gm_tools_enabled", False)),
        chapter_model_available=chap_opt.available,
        chapter_model_name=chap_opt.model_name,
        chapter_model_context_size=chap_opt.context_size,
        chapter_model_warning=chap_opt.warning,
    )


@router.delete("/api/campaigns/{campaign_id}/gm/messages")
def clear_campaign_gm_messages(
    campaign_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, object]:
    """Delete GM Talk messages visible on the currently active timeline branch."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Campaign '{campaign_id}' not found.") from None

    valid_turn_ids = {t.id for t in bundle.active_branch_turns}
    deleted = repo.clear_gm_messages_for_branch(campaign_id, valid_turn_ids)
    return {"cleared": True, "deleted": deleted}


@router.get("/api/campaigns/{campaign_id}/gm/mentions", response_model=GmMentionsResponse)
def search_campaign_gm_mentions(
    campaign_id: str,
    category: GmMentionCategory | None = Query(default=None),
    q: str = Query(default=""),
    limit: int = Query(default=25, ge=1, le=50),
    current_user: UserProfile = Depends(get_current_user),
) -> GmMentionsResponse:
    """Return active-branch, spoiler-gated `@` mention candidates for GM Talk."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        items = search_gm_mentions(
            repo,
            campaign_id,
            current_user.id,
            category=category,
            q=q,
            limit=limit,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Campaign '{campaign_id}' not found.") from None
    return GmMentionsResponse(items=items)


def _build_gm_meta_packet(
    prep: object,
    *,
    gm_role: str,
    gm_profile: object,
    effective_override: str,
    gm_tools_enabled: bool,
) -> str:
    """Serialize initial SSE metadata packet for a GM Talk turn."""
    return _sse_packet(
        "meta",
        {
            "unlock_lore": getattr(prep, "unlock_lore", False),
            "model_role": gm_role,
            "model": getattr(gm_profile, "model", ""),
            "model_override": effective_override,
            "temperature": getattr(gm_profile, "temperature", 0.5),
            "max_tokens": getattr(gm_profile, "max_tokens", 1024),
            "tools_enabled": gm_tools_enabled,
            "pinned_mentions": [s.model_dump() for s in getattr(prep, "pinned_sources", [])],
            "retrieved_sources": [s.model_dump() for s in getattr(prep, "retrieved_sources", [])],
        },
    )


def _build_tools_unsupported_notice_packet(*, effective_override: str, model_name: str) -> str:
    """Serialize notice SSE packet when native tool calls fall back to read-only GM mode."""
    if effective_override == "chapter":
        return _sse_packet(
            "notice",
            {
                "detail": (
                    f"Chapter Model '{model_name}' does not support native tools; "
                    "answered in read-only mode. Switch back to your regular GM model for chapter editing."
                ),
                "code": "chapter_model_tools_unsupported",
            },
        )
    return _sse_packet(
        "notice",
        {
            "detail": (
                "The active GM model or provider does not support native tools; "
                "answered using standard GM Talk mode."
            )
        },
    )


def _build_proposal_summary_text(staged: _GmTurnProposalBundle) -> str:
    """Build deterministic assistant fallback prose when tools staged proposals without text."""
    if staged.proposals:
        return (
            f"I've prepared a tentative World Codex entry for **{staged.proposals[0].draft.title}**. "
            "Review or edit it below and confirm when ready."
        )
    if staged.movement_proposals:
        first_mp = staged.movement_proposals[0].draft
        return (
            f"I've prepared a movement plan draft for **{first_mp.unit_name}**. "
            "Review or edit it below and confirm when ready."
        )
    if staged.chapter_proposals:
        first_cp = staged.chapter_proposals[0]
        return (
            f"I've staged proposed updates for **Chapter {first_cp.chapter_number}: {first_cp.chapter_title}**. "
            "Review the diff below and apply when ready."
        )
    if staged.spatial_access_proposals:
        first_sp = staged.spatial_access_proposals[0].draft
        return (
            f"I've prepared a spatial access update for **{first_sp.summary}**. "
            "Review the changes below and confirm in GM Mode when ready."
        )
    if staged.character_proposals:
        first_np = staged.character_proposals[0].draft
        return (
            f"I've drafted an NPC proposal for **{first_np.name}**. "
            "Review or edit the details below and confirm when ready."
        )
    return ""


def _build_gm_terminal_sse_packets(
    *,
    user_msg: GmChatMessage,
    asst_msg: GmChatMessage,
    proposals: list[GmCodexProposal],
    movement_proposals: list[GmMovementProposal],
    chapter_proposals: list[GmChapterProposal],
    spatial_access_proposals: list[GmSpatialAccessProposal] | None = None,
    character_proposals: list[GmCharacterProposal] | None = None,
    chapter_tool_used: bool,
    effective_override: str,
    chap_opt: object,
) -> list[str]:
    """Serialize proposal, chapter model hint, and done SSE frames after persisting a turn."""
    packets: list[str] = []
    for prop in proposals:
        packets.append(_sse_packet("codex_proposal", {"message_id": asst_msg.id, "proposal": prop.model_dump()}))
    for mprop in movement_proposals:
        packets.append(
            _sse_packet("movement_proposal", {"message_id": asst_msg.id, "proposal": mprop.model_dump()})
        )
    for cprop in chapter_proposals:
        packets.append(
            _sse_packet("chapter_proposal", {"message_id": asst_msg.id, "proposal": cprop.model_dump()})
        )
    for sprop in spatial_access_proposals or []:
        packets.append(
            _sse_packet("spatial_access_proposal", {"message_id": asst_msg.id, "proposal": sprop.model_dump()})
        )
    for nprop in character_proposals or []:
        packets.append(
            _sse_packet("character_proposal", {"message_id": asst_msg.id, "proposal": nprop.model_dump()})
        )
    if effective_override == "default" and chapter_tool_used and getattr(chap_opt, "available", False):
        packets.append(
            _sse_packet(
                "chapter_model_hint",
                {
                    "message_id": asst_msg.id,
                    "model_name": getattr(chap_opt, "model_name", ""),
                    "context_size": getattr(chap_opt, "context_size", None),
                },
            )
        )
    packets.append(
        _sse_packet(
            "done",
            {
                "user_message": user_msg.model_dump(),
                "assistant_message": asst_msg.model_dump(),
            },
        )
    )
    return packets


def _persist_and_build_terminal_gm_packets(
    *,
    repo: object,
    campaign_id: str,
    anchor_turn_id: str | None,
    user_content: str,
    pinned_refs: list,
    assistant_text: str,
    merged_sources: list[GmSourceRef],
    staged: _GmTurnProposalBundle,
    bundle: object | None,
    owner_id: str,
    effective_override: str,
    chap_opt: object,
) -> list[str]:
    user_msg, asst_msg = repo.append_gm_message_pair(  # type: ignore[attr-defined]
        campaign_id=campaign_id,
        anchor_turn_id=anchor_turn_id,
        user_content=user_content,
        user_mentions=pinned_refs,
        assistant_content=assistant_text,
        sources=merged_sources,
        assistant_proposals=staged.proposals,
        assistant_movement_proposals=staged.movement_proposals,
        assistant_chapter_proposals=staged.chapter_proposals,
        assistant_spatial_access_proposals=staged.spatial_access_proposals,
        assistant_character_proposals=staged.character_proposals,
    )
    emit_spatial = (
        mask_gm_spatial_access_proposals_for_bundle(
            repo, bundle, asst_msg.spatial_access_proposals, owner_id=owner_id
        )
        if bundle is not None and asst_msg.spatial_access_proposals
        else asst_msg.spatial_access_proposals
    )
    emit_character = (
        mask_gm_character_proposals_for_bundle(
            repo, bundle, asst_msg.character_proposals, owner_id=owner_id
        )
        if bundle is not None and asst_msg.character_proposals
        else asst_msg.character_proposals
    )
    emit_asst_msg = asst_msg.model_copy(
        update={
            "spatial_access_proposals": emit_spatial,
            "character_proposals": emit_character,
        }
    )
    return _build_gm_terminal_sse_packets(
        user_msg=user_msg,
        asst_msg=emit_asst_msg,
        proposals=staged.proposals,
        movement_proposals=staged.movement_proposals,
        chapter_proposals=staged.chapter_proposals,
        spatial_access_proposals=emit_spatial,
        character_proposals=emit_character,
        chapter_tool_used=staged.chapter_tool_used,
        effective_override=effective_override,
        chap_opt=chap_opt,
    )


@router.post("/api/campaigns/{campaign_id}/gm/chat")
async def stream_campaign_gm_chat(
    campaign_id: str,
    req: GmChatRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> StreamingResponse:
    """Stream an out-of-character Neuromancer GM Talk completion over SSE (zero campaign mutation)."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        campaign = repo.get_campaign(campaign_id, owner_id=current_user.id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Campaign '{campaign_id}' not found.") from None

    eff = _resolve_facade_attr("resolve_effective_models", resolve_effective_models)(current_user.id)
    chap_opt = describe_gm_chapter_model_option(eff)
    has_chapter_focus = any(m.kind == "chapter" for m in req.mentions) or (
        "@chapter" in req.message.lower()
    )
    gm_profile, gm_role, effective_override, override_notice = (
        resolve_effective_gm_execution_profile(
            eff,
            req.model_override,
            has_chapter_focus=has_chapter_focus,
        )
    )
    gm_tools_enabled = bool(getattr(eff, "gm_tools_enabled", False))
    resolved_prompts = repo.resolve_effective_prompts(
        user_id=current_user.id,
        campaign_id=campaign_id,
    )
    origin_tab_id = relay_tab_context.get()

    async def _sse_generator() -> AsyncIterator[str]:
        user_tok = relay_user_context.set(current_user.id)
        tab_tok = relay_tab_context.set(origin_tab_id)
        try:
            prep = await build_gm_context_and_messages(
                repo,
                campaign_id=campaign_id,
                owner_id=current_user.id,
                user_message=req.message,
                mentions=req.mentions,
                working_memory_turns=eff.working_memory_turns,
                context_size=int(gm_profile.context_size or 8192),
                gm_max_tokens=gm_profile.max_tokens,
                resolved_prompts=resolved_prompts,
                gm_tools_enabled=gm_tools_enabled,
            )

            yield _build_gm_meta_packet(
                prep,
                gm_role=gm_role,
                gm_profile=gm_profile,
                effective_override=effective_override,
                gm_tools_enabled=gm_tools_enabled,
            )
            if override_notice:
                yield _sse_packet("notice", {"detail": override_notice})

            active_llm = _resolve_facade_attr("llm_client", llm_client)
            tag_filter = ReasoningTagStreamFilter()
            chunks: list[str] = []
            staged = _GmTurnProposalBundle()
            merged_sources = list(prep.all_sources)
            run_phase1_flow = not gm_tools_enabled
            stream_messages: list[dict[str, object]] = list(prep.messages)

            if gm_tools_enabled and prep.bundle is not None:
                try:
                    async for ev_kind, ev_val in run_gm_tool_loop(
                        repo,
                        bundle=prep.bundle,
                        prep=prep,
                        gm_profile=gm_profile,
                        llm_client_override=active_llm,
                    ):
                        if ev_kind == "tool_status":
                            yield _sse_packet("tool_status", ev_val)
                        elif ev_kind == "extra_sources":
                            _append_unique_sources(merged_sources, list(ev_val))
                        elif staged.apply_event(ev_kind, ev_val):
                            continue
                        elif ev_kind == "final_text":
                            if ev_val:
                                chunks.append(ev_val)
                                yield _sse_packet("token", {"text": ev_val})
                        elif ev_kind == "fallback_stream":
                            stream_messages = list(ev_val)
                            # Stream final synthesis without triggering Phase 1 auto-draft twice
                            async for pkt in _stream_gm_plain_tokens(
                                active_llm=active_llm,
                                messages=stream_messages,
                                gm_profile=gm_profile,
                                tag_filter=tag_filter,
                                chunks=chunks,
                            ):
                                yield pkt
                except ToolsUnsupportedError:
                    logger.info(
                        "GM tools unsupported for model '%s' in campaign '%s'; falling back to Phase 1.",
                        sanitize_log_value(gm_profile.model),
                        sanitize_log_value(campaign_id),
                    )
                    yield _build_tools_unsupported_notice_packet(
                        effective_override=effective_override,
                        model_name=gm_profile.model,
                    )
                    fallback_sources = apply_non_tool_mechanics_fallback(prep, req.message)
                    _append_unique_sources(merged_sources, fallback_sources)
                    run_phase1_flow = True
                except (RelayUnavailableError, RelayRemoteError, asyncio.CancelledError, httpx.TimeoutException, TimeoutError, EmptyTruncatedOutputError):
                    raise
                except Exception as exc:
                    if is_offline_fallback_enabled() and not chunks:
                        fallback_sources = apply_non_tool_mechanics_fallback(prep, req.message)
                        _append_unique_sources(merged_sources, fallback_sources)
                        run_phase1_flow = True
                    else:
                        logger.warning(
                            "GM Talk tool loop failed for campaign '%s': %s",
                            sanitize_log_value(campaign_id),
                            sanitize_log_value(type(exc).__name__),
                        )
                        yield _sse_packet(
                            "error",
                            {
                                "detail": (
                                    "Neuromancer could not generate a response. "
                                    "Check your model provider and try again."
                                )
                            },
                        )
                        return

            if run_phase1_flow:
                try:
                    async for pkt in _stream_gm_plain_tokens(
                        active_llm=active_llm,
                        messages=prep.messages,
                        gm_profile=gm_profile,
                        tag_filter=tag_filter,
                        chunks=chunks,
                    ):
                        yield pkt
                except (RelayUnavailableError, RelayRemoteError, asyncio.CancelledError, httpx.TimeoutException, TimeoutError, EmptyTruncatedOutputError):
                    raise
                except Exception as exc:
                    if is_offline_fallback_enabled() and not chunks:
                        fallback = build_offline_gm_reply(req.message, prep)
                        chunks.append(fallback)
                        yield _sse_packet("token", {"text": fallback})
                    else:
                        logger.warning(
                            "GM Talk LLM stream failed for campaign '%s': %s",
                            sanitize_log_value(campaign_id),
                            sanitize_log_value(type(exc).__name__),
                        )
                        yield _sse_packet(
                            "error",
                            {"detail": "Neuromancer could not generate a response. Check your model provider and try again."},
                        )
                        return

            assistant_text = "".join(chunks).strip()
            if not assistant_text and not staged.has_any():
                if is_offline_fallback_enabled():
                    assistant_text = build_offline_gm_reply(req.message, prep)
                    yield _sse_packet("token", {"text": assistant_text})
                else:
                    yield _sse_packet(
                        "error",
                        {"detail": "Neuromancer returned an empty response. Try rephrasing or adjusting max tokens."},
                    )
                    return

            if not assistant_text:
                staged_text = _build_proposal_summary_text(staged)
                if staged_text:
                    assistant_text = staged_text
                    yield _sse_packet("token", {"text": assistant_text})

            anchor_turn_id = prep.bundle.campaign.active_leaf_turn_id if prep.bundle else campaign.active_leaf_turn_id
            pinned_refs = [
                ref
                for ref in req.mentions[:10]
                if any(s.kind == ref.kind and s.id == ref.id for s in prep.pinned_sources)
            ]

            if run_phase1_flow and detect_explicit_codex_add_intent(req.message):
                try:
                    proposal = await draft_world_codex_proposal(
                        repo,
                        campaign_id=campaign_id,
                        owner_id=current_user.id,
                        gm_profile=gm_profile,
                        resolved_prompts=resolved_prompts,
                        user_instruction=req.message,
                        recent_exchange=(req.message, assistant_text),
                        llm_client_override=active_llm,
                    )
                    staged.proposals.append(proposal)
                except (RelayUnavailableError, RelayRemoteError, asyncio.CancelledError, httpx.TimeoutException, TimeoutError, EmptyTruncatedOutputError):
                    raise
                except Exception as draft_exc:
                    logger.warning(
                        "GM Talk auto Codex draft failed for campaign '%s': %s",
                        sanitize_log_value(campaign_id),
                        sanitize_log_value(type(draft_exc).__name__),
                    )

            for pkt in _persist_and_build_terminal_gm_packets(
                repo=repo,
                campaign_id=campaign_id,
                anchor_turn_id=anchor_turn_id,
                user_content=req.message,
                pinned_refs=pinned_refs,
                assistant_text=assistant_text,
                merged_sources=merged_sources,
                staged=staged,
                bundle=prep.bundle,
                owner_id=current_user.id,
                effective_override=effective_override,
                chap_opt=chap_opt,
            ):
                yield pkt
        except asyncio.CancelledError:
            # Client cancelled/aborted mid-stream: discard incomplete pair cleanly.
            return
        except Exception as exc:
            yield _format_gm_stream_error_packet(campaign_id, exc)
        finally:
            relay_tab_context.reset(tab_tok)
            relay_user_context.reset(user_tok)

    return StreamingResponse(
        stream_with_sse_keepalive(
            _sse_generator(), interval_seconds=SSE_KEEPALIVE_INTERVAL_SECONDS
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.post("/api/campaigns/{campaign_id}/gm/codex-draft", response_model=GmCodexDraftResponse)
async def draft_campaign_gm_codex_entry(
    campaign_id: str,
    req: GmCodexDraftRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> GmCodexDraftResponse:
    """Draft a tentative campaign World Codex entry from a Neuromancer GM Talk message."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        bundle = repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Campaign '{campaign_id}' not found.") from None

    valid_turn_ids = {t.id for t in bundle.active_branch_turns}
    branch_msgs = repo.list_gm_messages_for_branch(campaign_id, valid_turn_ids)
    target_msg_id = req.message_id
    if not target_msg_id:
        asst_msgs = [m for m in branch_msgs if m.role == "assistant"]
        if not asst_msgs:
            raise HTTPException(
                status_code=400,
                detail="No Neuromancer GM message is available on this branch to draft from.",
            )
        target_msg_id = asst_msgs[-1].id

    eff = _resolve_facade_attr("resolve_effective_models", resolve_effective_models)(current_user.id)
    gm_profile, _ = resolve_gm_profile(eff)
    resolved_prompts = repo.resolve_effective_prompts(
        user_id=current_user.id,
        campaign_id=campaign_id,
    )
    active_llm = _resolve_facade_attr("llm_client", llm_client)
    origin_tab_id = relay_tab_context.get()

    user_tok = relay_user_context.set(current_user.id)
    tab_tok = relay_tab_context.set(origin_tab_id)
    try:
        proposal = await draft_world_codex_proposal(
            repo,
            campaign_id=campaign_id,
            owner_id=current_user.id,
            gm_profile=gm_profile,
            resolved_prompts=resolved_prompts,
            target_message_id=target_msg_id,
            user_instruction=req.instruction,
            llm_client_override=active_llm,
        )
        repo.attach_gm_message_proposal(campaign_id, target_msg_id, proposal)
        return GmCodexDraftResponse(message_id=target_msg_id, proposal=proposal)
    except KeyError:
        raise HTTPException(status_code=404, detail="Target GM message was not found on the active branch.") from None
    except ValueError as exc:
        raise DomainBadRequestError(
            "Invalid GM Codex draft request.", internal_detail=str(exc)
        ) from exc
    except RelayUnavailableError:
        raise HTTPException(
            status_code=503,
            detail=(
                "Browser inference relay is not connected. Keep this browser tab open "
                "and check your Local Ollama or WebGPU provider in Profile."
            ),
        ) from None
    except RelayRemoteError as exc:
        msg = _RELAY_ERROR_MESSAGES.get(exc.code, _RELAY_ERROR_MESSAGES["inference_failed"])
        raise HTTPException(status_code=502, detail=msg) from None
    except Exception as exc:
        logger.warning(
            "GM Codex draft failed for campaign '%s': %s",
            sanitize_log_value(campaign_id),
            sanitize_log_value(type(exc).__name__),
        )
        raise HTTPException(
            status_code=502,
            detail="Neuromancer could not draft a Codex entry. Check your model provider and try again.",
        ) from None
    finally:
        relay_tab_context.reset(tab_tok)
        relay_user_context.reset(user_tok)


@router.patch("/api/campaigns/{campaign_id}/gm/proposals/{proposal_id}")
def update_campaign_gm_proposal(
    campaign_id: str,
    proposal_id: str,
    req: GmProposalActionRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, object]:
    """Update a pending GM Codex proposal status (e.g. deterministic cancellation)."""
    repo, _ = require_owned_campaign(campaign_id, current_user.id)

    updated = repo.update_gm_proposal_status(campaign_id, proposal_id, req.status)
    if updated is None:
        raise HTTPException(status_code=404, detail="GM Codex proposal was not found.")
    return {"proposal": updated.model_dump()}
