"""Campaign turn execution pipeline facade, SSE streaming, and synchronous turn submission."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.auth import get_current_user
from app.dependencies import (
    get_effective_agent_dispatch_mode,
    get_effective_persona_disclosure_mode,
    get_effective_user_model_settings,
    get_repo,
    resolve_effective_models,
)

from app.engine.fast_travel_routing import FastTravelValidationError
from app.engine.llm_client import ContentFilterBlockedError, EmptyTruncatedOutputError
from app.engine.model_router import (
    StrictRoutingUnavailableError,
    format_strict_routing_user_message,
    resolve_rule_profiles,
)
from app.engine.phase1_pre import run_phase1_pre_analysis
from app.engine.phase2_context import (
    assemble_four_zone_messages,
    resolve_actor_context_ceiling,
)
from app.engine.phase3_cognition import run_phase3_multi_cognition
from app.engine.phase4_prose import stream_phase4_prose
from app.engine.phase5_clerk import run_phase5_post_turn_clerk
from app.engine.telemetry import TurnTelemetryCollector, active_turn_telemetry
from app.engine.world_clock import WaitValidationError
from app.routers.campaign_routes.prose_diagnostics_routes import (
    attach_prose_variety_summary,
)
from app.routers.campaign_routes.schemas_and_gate import campaign_turn_gate, logger, router
from app.routers.campaign_routes.slim_context import slim_bundle_request_context
from app.routers.sse_keepalive import (
    DEFAULT_SSE_KEEPALIVE_INTERVAL_SECONDS,
    stream_with_sse_keepalive,
)
from app.routers.campaign_routes.turn_exec.context_setup import prepare_turn_context
from app.routers.campaign_routes.turn_exec.fast_travel_exec import (
    try_execute_fast_travel_stage,
)
from app.routers.campaign_routes.turn_exec.phase1_to_3 import (
    run_phase1_and_discovery,
    run_phase3_cognition,
)
from app.routers.campaign_routes.turn_exec.phase4_stream import (
    stream_phase4_and_persist_turn,
)
from app.routers.campaign_routes.turn_exec.phase5_dispatch import (
    execute_retry_turn_phase5,
    run_phase5_and_shield_worker,
)
from app.routers.campaign_routes.turn_exec.types import (
    RELAY_ERROR_MESSAGES as _RELAY_ERROR_MESSAGES,
    TurnExecutionContext,
    _Phase4QueueItem,
    _Phase5QueueItem,
    _PhaseQueueItem,
    _StreamDoneSentinel,
    _StreamErrorItem,
    _StreamPacketItem,
    assert_parent_turn_finalized as _assert_parent_turn_finalized,
    format_sse_error_event as _format_sse_error_event,
    parse_search_slash_command as _parse_search_slash_command,
    resolve_turn_attr,
)
from app.schemas.auth import UserProfile
from app.schemas.turn import CampaignStateBundle, TurnSubmitRequest
from app.security.log_sanitize import sanitize_log_value

_DEFAULT_GET_REPO = get_repo
_DEFAULT_CAMPAIGN_TURN_GATE = campaign_turn_gate
SSE_KEEPALIVE_INTERVAL_SECONDS = DEFAULT_SSE_KEEPALIVE_INTERVAL_SECONDS

__all__ = [
    "_Phase4QueueItem",
    "_Phase5QueueItem",
    "_PhaseQueueItem",
    "_RELAY_ERROR_MESSAGES",
    "_StreamDoneSentinel",
    "_StreamErrorItem",
    "_StreamPacketItem",
    "_assert_parent_turn_finalized",
    "_execute_turn_stream_events",
    "_execute_turn_stream_events_unlocked",
    "_parse_search_slash_command",
    "assemble_four_zone_messages",
    "get_effective_agent_dispatch_mode",
    "get_effective_persona_disclosure_mode",
    "get_effective_user_model_settings",
    "get_repo",
    "resolve_actor_context_ceiling",
    "resolve_effective_models",
    "resolve_rule_profiles",
    "retry_turn_phase5",
    "run_phase1_pre_analysis",
    "run_phase3_multi_cognition",
    "run_phase5_post_turn_clerk",
    "stream_campaign_turn",
    "stream_phase4_prose",
    "submit_campaign_turn_sync",
]


async def _execute_turn_stream_events(
    campaign_id: str,
    req: TurnSubmitRequest,
    owner_id: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Serialize per-campaign turn execution through CampaignTurnGate until Phase 5 commits."""
    telemetry_tok = active_turn_telemetry.set(TurnTelemetryCollector())
    try:
        gate = resolve_turn_attr("campaign_turn_gate", _DEFAULT_CAMPAIGN_TURN_GATE)
        async with gate.lock_for(campaign_id), contextlib.aclosing(
            _execute_turn_stream_events_unlocked(
                campaign_id, req, owner_id=owner_id
            )
        ) as stream:
            async for packet in stream:
                yield packet
    finally:
        active_turn_telemetry.reset(telemetry_tok)


_DEFAULT_EXECUTE_TURN_STREAM_EVENTS = _execute_turn_stream_events


async def _execute_turn_stream_events_unlocked(
    campaign_id: str,
    req: TurnSubmitRequest,
    owner_id: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Orchestrate Phases 1, 2, 3, 4, and 5 for a single turn, yielding structured events."""
    ctx = TurnExecutionContext(
        campaign_id=campaign_id,
        req=req,
        owner_id=owner_id,
        telemetry_collector=active_turn_telemetry.get(),
    )
    for stage_fn in (
        prepare_turn_context,
        try_execute_fast_travel_stage,
        run_phase1_and_discovery,
        run_phase3_cognition,
        stream_phase4_and_persist_turn,
        run_phase5_and_shield_worker,
    ):
        async with contextlib.aclosing(stage_fn(ctx)) as stream:
            async for packet in stream:
                yield packet
        if ctx.fast_travel_completed:
            return


@router.post("/api/campaigns/{campaign_id}/turns/stream")
async def stream_campaign_turn(
    campaign_id: str,
    req: TurnSubmitRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> StreamingResponse:
    """SSE endpoint streaming Phase 1, Phase 3 (<cognition> + prose), and Phase 4 updates."""
    repo = resolve_turn_attr("get_repo", _DEFAULT_GET_REPO)()
    exec_stream_fn = resolve_turn_attr(
        "_execute_turn_stream_events", _DEFAULT_EXECUTE_TURN_STREAM_EVENTS
    )
    try:
        campaign = repo.get_campaign(campaign_id, owner_id=current_user.id)
        parent_id = req.parent_turn_id or campaign.active_leaf_turn_id
        if parent_id:
            parent_turn = repo.get_turn_node(parent_id)
            if parent_turn.campaign_id == campaign.id:
                _assert_parent_turn_finalized(parent_turn)
    except KeyError as exc:
        if exec_stream_fn is _DEFAULT_EXECUTE_TURN_STREAM_EVENTS:
            err_frame = _format_sse_error_event(campaign_id, exc)

            async def _err_stream() -> AsyncIterator[str]:
                if err_frame is not None:
                    yield err_frame

            return StreamingResponse(
                _err_stream(),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )

    slim_opts = slim_bundle_request_context.get()

    async def _sse_generator() -> AsyncIterator[str]:
        slim_token = slim_bundle_request_context.set(slim_opts)
        try:
            async with contextlib.aclosing(
                exec_stream_fn(campaign_id, req, owner_id=current_user.id)
            ) as stream:
                async for packet in stream:
                    ev_name = packet["event"]
                    payload = json.dumps(packet["data"])
                    yield f"event: {ev_name}\ndata: {payload}\n\n"
        except asyncio.CancelledError:
            return
        except Exception as exc:
            err_frame = _format_sse_error_event(campaign_id, exc)
            if err_frame is not None:
                yield err_frame
        finally:
            slim_bundle_request_context.reset(slim_token)

    return StreamingResponse(
        stream_with_sse_keepalive(
            _sse_generator(),
            interval_seconds=SSE_KEEPALIVE_INTERVAL_SECONDS,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/campaigns/{campaign_id}/turns", response_model=CampaignStateBundle)
async def submit_campaign_turn_sync(
    campaign_id: str,
    req: TurnSubmitRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Execute all 4 phases synchronously and return the updated CampaignStateBundle."""
    exec_stream_fn = resolve_turn_attr(
        "_execute_turn_stream_events", _DEFAULT_EXECUTE_TURN_STREAM_EVENTS
    )
    try:
        if exec_stream_fn is _DEFAULT_EXECUTE_TURN_STREAM_EVENTS:
            await asyncio.to_thread(
                resolve_turn_attr("get_repo", _DEFAULT_GET_REPO)().get_campaign,
                campaign_id,
                owner_id=current_user.id,
            )
        async for _packet in exec_stream_fn(
            campaign_id, req, owner_id=current_user.id
        ):
            pass
        bundle = resolve_turn_attr("get_repo", _DEFAULT_GET_REPO)().get_campaign_state_bundle(
            campaign_id, owner_id=current_user.id
        )
        return attach_prose_variety_summary(bundle)
    except StrictRoutingUnavailableError as exc:
        logger.warning(
            "Sync turn strict routing unavailable for campaign '%s' rule '%s' (%s)",
            sanitize_log_value(campaign_id),
            sanitize_log_value(exc.rule_id),
            sanitize_log_value(exc.reason_code),
        )
        raise HTTPException(
            status_code=503,
            detail=format_strict_routing_user_message(exc.rule_name, exc.reason_code),
        ) from exc
    except ContentFilterBlockedError as exc:
        raise HTTPException(
            status_code=422,
            detail="The selected model's safety filter blocked this turn.",
        ) from exc
    except EmptyTruncatedOutputError as exc:
        raise HTTPException(
            status_code=422,
            detail=exc.user_message,
        ) from exc
    except WaitValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=exc.user_message,
        ) from exc
    except FastTravelValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=exc.user_message,
        ) from exc
    except KeyError as exc:
        logger.warning(
            "Sync turn target missing for campaign '%s': %s",
            sanitize_log_value(campaign_id),
            sanitize_log_value(exc),
        )
        raise HTTPException(
            status_code=404, detail="Campaign or required entity not found."
        ) from exc


@router.post(
    "/api/campaigns/{campaign_id}/turns/{turn_id}/retry-phase5",
    response_model=CampaignStateBundle,
)
async def retry_turn_phase5(
    campaign_id: str,
    turn_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignStateBundle:
    """Retry Phase 5 post-turn Clerk reconciliation for a saved turn whose finalization failed."""
    return await execute_retry_turn_phase5(campaign_id, turn_id, current_user)
