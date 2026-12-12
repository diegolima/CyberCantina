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
    get_repo,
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
from app.engine.gm_tools import mask_gm_movement_proposals_for_player, run_gm_tool_loop
from app.engine.llm_client import EmptyTruncatedOutputError, ToolsUnsupportedError, llm_client
from app.engine.movement import compute_non_secret_reachable_location_ids
from app.errors import DomainBadRequestError
from app.providers.local_relay import (
    RelayRemoteError,
    RelayUnavailableError,
    relay_tab_context,
    relay_user_context,
)
from app.routers.campaign_routes.guards import (
    campaign_error_boundary,
    owned_campaign_turn_lock,
    require_owned_campaign,
)
from app.routers.campaign_routes.schemas_and_gate import (
    _resolve_facade_attr,
    logger,
    router,
)
from app.routers.campaign_routes.slim_context import (
    project_campaign_response_for_slim,
)
from app.routers.campaign_routes.turn_streaming import _RELAY_ERROR_MESSAGES
from app.routers.sse_keepalive import (
    DEFAULT_SSE_KEEPALIVE_INTERVAL_SECONDS,
    stream_with_sse_keepalive,
)
from app.schemas.auth import UserProfile
from app.schemas.gm import (
    GmChatRequest,
    GmCodexDraftRequest,
    GmCodexDraftResponse,
    GmCodexProposal,
    GmMentionCategory,
    GmMentionsResponse,
    GmMessagesResponse,
    GmMovementProposal,
    GmMovementProposalConfirmRequest,
    GmProposalActionRequest,
    GmSourceRef,
)
from app.schemas.party import SECRET_ROUTINE_LOCATION_SENTINEL
from app.schemas.world import resolve_revealed_edge_pairs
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


def _mask_proposals_for_bundle(
    repo: object,
    bundle: object,
    proposals: list[GmMovementProposal],
    *,
    owner_id: str,
) -> list[GmMovementProposal]:
    """Mask GM movement proposal secret stops & rationale when Player Mode (!unlock_lore) is active."""
    from app.schemas.turn import CampaignStateBundle

    if not isinstance(bundle, CampaignStateBundle) or bundle.campaign.world_settings.unlock_lore or not proposals:
        return list(proposals)
    valid_turn_ids = {t.id for t in bundle.active_branch_turns}
    try:
        world_rec = repo.get_world(  # type: ignore[attr-defined]
            bundle.campaign.world_id,
            owner_id=owner_id,
            valid_turn_ids=valid_turn_ids,
            campaign_id=bundle.campaign.id,
        )
        full_locs = list(world_rec.locations)
        world_edges = list(world_rec.edges)
    except Exception:
        full_locs = list(bundle.visible_locations)
        world_edges = list(bundle.visible_edges)
    snap = bundle.current_world_snapshot
    rev_ids = set(snap.revealed_edge_ids or ())
    rev_pairs = resolve_revealed_edge_pairs(world_edges, rev_ids)
    start_id = next(
        (loc.id for loc in full_locs if loc.is_starting_location),
        full_locs[0].id if full_locs else bundle.active_location.id,
    )
    reachable_ids = compute_non_secret_reachable_location_ids(
        full_locs,
        world_edges,
        start_location_id=start_id,
        revealed_edge_ids=rev_ids,
        revealed_edge_pairs=rev_pairs,
        visited_location_ids=snap.visited_location_ids or (),
        current_location_id=bundle.active_location.id,
    )
    return mask_gm_movement_proposals_for_player(
        proposals,
        unlock_lore=False,
        edges=world_edges,
        revealed_edge_ids=rev_ids,
        revealed_edge_pairs=rev_pairs,
        non_secret_reachable_ids=reachable_ids,
    )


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
    messages = repo.list_gm_messages_for_branch(campaign_id, valid_turn_ids)
    if not bundle.campaign.world_settings.unlock_lore and any(
        m.movement_proposals for m in messages
    ):
        messages = [
            m.model_copy(
                update={
                    "movement_proposals": _mask_proposals_for_bundle(
                        repo,
                        bundle,
                        m.movement_proposals,
                        owner_id=current_user.id,
                    )
                }
            )
            if m.movement_proposals
            else m
            for m in messages
        ]
    eff = _resolve_facade_attr("resolve_effective_models", resolve_effective_models)(current_user.id)
    gm_profile, gm_role = resolve_gm_profile(eff)
    return GmMessagesResponse(
        messages=messages,
        unlock_lore=bool(bundle.campaign.world_settings.unlock_lore),
        gm_model_role=gm_role,
        gm_model_name=gm_profile.model,
        gm_temperature=gm_profile.temperature,
        gm_max_tokens=gm_profile.max_tokens,
        gm_tools_enabled=bool(getattr(eff, "gm_tools_enabled", False)),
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
    gm_profile, gm_role = resolve_gm_profile(eff)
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

            yield _sse_packet(
                "meta",
                {
                    "unlock_lore": prep.unlock_lore,
                    "model_role": gm_role,
                    "model": gm_profile.model,
                    "temperature": gm_profile.temperature,
                    "max_tokens": gm_profile.max_tokens,
                    "tools_enabled": gm_tools_enabled,
                    "pinned_mentions": [s.model_dump() for s in prep.pinned_sources],
                    "retrieved_sources": [s.model_dump() for s in prep.retrieved_sources],
                },
            )

            active_llm = _resolve_facade_attr("llm_client", llm_client)
            tag_filter = ReasoningTagStreamFilter()
            chunks: list[str] = []
            proposals: list[GmCodexProposal] = []
            movement_proposals: list[GmMovementProposal] = []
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
                        elif ev_kind == "proposals":
                            proposals = list(ev_val)
                        elif ev_kind == "movement_proposals":
                            movement_proposals = list(ev_val)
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
                    yield _sse_packet(
                        "notice",
                        {
                            "detail": (
                                "The active GM model or provider does not support native tools; "
                                "answered using standard GM Talk mode."
                            )
                        },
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
            if not assistant_text and not proposals and not movement_proposals:
                if is_offline_fallback_enabled():
                    assistant_text = build_offline_gm_reply(req.message, prep)
                    yield _sse_packet("token", {"text": assistant_text})
                else:
                    yield _sse_packet(
                        "error",
                        {"detail": "Neuromancer returned an empty response. Try rephrasing or adjusting max tokens."},
                    )
                    return

            if not assistant_text and proposals:
                assistant_text = (
                    f"I've prepared a tentative World Codex entry for **{proposals[0].draft.title}**. "
                    "Review or edit it below and confirm when ready."
                )
                yield _sse_packet("token", {"text": assistant_text})
            elif not assistant_text and movement_proposals:
                first_mp = movement_proposals[0].draft
                assistant_text = (
                    f"I've prepared a movement plan draft for **{first_mp.unit_name}**. "
                    "Review or edit it below and confirm when ready."
                )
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
                    proposals.append(proposal)
                except (RelayUnavailableError, RelayRemoteError, asyncio.CancelledError, httpx.TimeoutException, TimeoutError, EmptyTruncatedOutputError):
                    raise
                except Exception as draft_exc:
                    logger.warning(
                        "GM Talk auto Codex draft failed for campaign '%s': %s",
                        sanitize_log_value(campaign_id),
                        sanitize_log_value(type(draft_exc).__name__),
                    )

            user_msg, asst_msg = repo.append_gm_message_pair(
                campaign_id=campaign_id,
                anchor_turn_id=anchor_turn_id,
                user_content=req.message,
                user_mentions=pinned_refs,
                assistant_content=assistant_text,
                sources=merged_sources,
                assistant_proposals=proposals,
                assistant_movement_proposals=movement_proposals,
            )
            for prop in proposals:
                yield _sse_packet(
                    "codex_proposal",
                    {
                        "message_id": asst_msg.id,
                        "proposal": prop.model_dump(),
                    },
                )
            for mprop in movement_proposals:
                yield _sse_packet(
                    "movement_proposal",
                    {
                        "message_id": asst_msg.id,
                        "proposal": mprop.model_dump(),
                    },
                )
            yield _sse_packet(
                "done",
                {
                    "user_message": user_msg.model_dump(),
                    "assistant_message": asst_msg.model_dump(),
                },
            )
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


@router.post("/api/campaigns/{campaign_id}/gm/movement-proposals/{proposal_id}/confirm")
async def confirm_campaign_gm_movement_proposal(
    campaign_id: str,
    proposal_id: str,
    req: GmMovementProposalConfirmRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, object]:
    """Validate and apply a pending GM movement proposal onto the active leaf turn."""
    async with owned_campaign_turn_lock(campaign_id, current_user.id) as (repo, _):
        with campaign_error_boundary(not_found_detail="Campaign not found."):
            bundle = await asyncio.to_thread(
                repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
            )

        valid_turn_ids = {t.id for t in bundle.active_branch_turns}
        found = repo.get_gm_movement_proposal(
            campaign_id,
            proposal_id,
            valid_turn_ids=valid_turn_ids,
        )
        if found is None:
            raise HTTPException(
                status_code=404,
                detail="GM movement proposal was not found on the active timeline branch.",
            )
        _msg_id, existing_prop = found
        if existing_prop.status != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"GM movement proposal has already been {existing_prop.status}.",
            )

        eff_draft = req.draft or existing_prop.draft
        if eff_draft.unit_kind != existing_prop.draft.unit_kind or eff_draft.unit_id != existing_prop.draft.unit_id:
            raise HTTPException(
                status_code=422,
                detail="Proposal unit_kind and unit_id cannot be reassigned during confirmation.",
            )
        if eff_draft.action == "set" and (
            any(e.location_id == SECRET_ROUTINE_LOCATION_SENTINEL for e in eff_draft.routine_entries)
            or any(a.location_id == SECRET_ROUTINE_LOCATION_SENTINEL for a in eff_draft.appointments)
            or any(s.location_id == SECRET_ROUTINE_LOCATION_SENTINEL for s in eff_draft.route_stops)
            or any(tid == SECRET_ROUTINE_LOCATION_SENTINEL for tid in eff_draft.target_location_ids)
        ):
            raise HTTPException(
                status_code=403,
                detail="Masked secret stops require GM Mode to edit or save.",
            )

        eff_draft, repo_kwargs = eff_draft.normalized_for_confirmation()
        with campaign_error_boundary(
            not_found_detail="Target party or character no longer exists on the active turn.",
            override_forbidden_detail="Secret route targets require GM Mode.",
            bad_request_detail="Invalid movement plan parameters or calendar constraints.",
            value_error_status=422,
        ):
            target_fn = (
                repo.update_party_movement_plan
                if eff_draft.unit_kind == "party"
                else repo.update_character_movement_plan
            )
            updated_bundle = await asyncio.to_thread(
                target_fn,
                campaign_id,
                eff_draft.unit_id,
                **repo_kwargs,
                owner_id=current_user.id,
            )

        confirmed_prop = repo.update_gm_movement_proposal_status(
            campaign_id,
            proposal_id,
            "confirmed",
            valid_turn_ids=valid_turn_ids,
            final_draft=eff_draft,
            expected_status="pending",
        )
        if confirmed_prop is None:
            raise HTTPException(
                status_code=409,
                detail="GM movement proposal is no longer pending.",
            )
        masked_prop = _mask_proposals_for_bundle(
            repo,
            updated_bundle,
            [confirmed_prop],
            owner_id=current_user.id,
        )[0]
        projected_bundle = project_campaign_response_for_slim(updated_bundle)
        return {
            "bundle": projected_bundle.model_dump(),
            "proposal": masked_prop.model_dump(),
        }


@router.patch("/api/campaigns/{campaign_id}/gm/movement-proposals/{proposal_id}")
async def update_campaign_gm_movement_proposal(
    campaign_id: str,
    proposal_id: str,
    req: GmProposalActionRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, object]:
    """Cancel a pending GM movement proposal deterministically on the active branch."""
    async with owned_campaign_turn_lock(campaign_id, current_user.id) as (repo, _):
        with campaign_error_boundary(not_found_detail="Campaign not found."):
            bundle = await asyncio.to_thread(
                repo.get_campaign_state_bundle, campaign_id, owner_id=current_user.id
            )

        valid_turn_ids = {t.id for t in bundle.active_branch_turns}
        found = repo.get_gm_movement_proposal(
            campaign_id,
            proposal_id,
            valid_turn_ids=valid_turn_ids,
        )
        if found is None:
            raise HTTPException(
                status_code=404,
                detail="GM movement proposal was not found on the active timeline branch.",
            )
        _msg_id, existing_prop = found
        if existing_prop.status != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"GM movement proposal has already been {existing_prop.status}.",
            )
        updated = repo.update_gm_movement_proposal_status(
            campaign_id,
            proposal_id,
            req.status,
            valid_turn_ids=valid_turn_ids,
            expected_status="pending",
        )
        if updated is None:
            raise HTTPException(
                status_code=409,
                detail="GM movement proposal is no longer pending.",
            )
        masked_prop = _mask_proposals_for_bundle(
            repo,
            bundle,
            [updated],
            owner_id=current_user.id,
        )[0]
        return {"proposal": masked_prop.model_dump()}
