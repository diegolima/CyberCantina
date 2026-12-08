"""Facade-safe campaign ownership checks, concurrency turn locks, and error curation."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any

from fastapi import HTTPException

from app.dependencies import get_repo
from app.errors import (
    AppDomainError,
    DomainBadRequestError,
    DomainConflictError,
    DomainForbiddenError,
    DomainNotFoundError,
    DomainUnprocessableError,
)
from app.routers.campaign_routes.schemas_and_gate import (
    _resolve_facade_attr,
    campaign_turn_gate,
)
from app.schemas.turn import CampaignRecord


def require_owned_campaign(
    campaign_id: str,
    owner_id: str,
    *,
    not_found_detail: str = "Campaign not found.",
) -> tuple[Any, CampaignRecord]:
    """Resolve the active repository facade and verify campaign ownership synchronously."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        campaign = repo.get_campaign(campaign_id, owner_id=owner_id)
    except KeyError as exc:
        raise DomainNotFoundError(not_found_detail, internal_detail=str(exc)) from exc
    return repo, campaign


async def arequire_owned_campaign(
    campaign_id: str,
    owner_id: str,
    *,
    not_found_detail: str = "Campaign not found.",
) -> tuple[Any, CampaignRecord]:
    """Verify campaign ownership off the event loop via asyncio.to_thread."""
    repo = _resolve_facade_attr("get_repo", get_repo)()
    try:
        campaign = await asyncio.to_thread(repo.get_campaign, campaign_id, owner_id=owner_id)
    except KeyError as exc:
        raise DomainNotFoundError(not_found_detail, internal_detail=str(exc)) from exc
    return repo, campaign


def campaign_turn_lock(campaign_id: str) -> asyncio.Lock:
    """Resolve the facade-patchable CampaignTurnGate lock for an already-authorized campaign."""
    gate = _resolve_facade_attr("campaign_turn_gate", campaign_turn_gate)
    return gate.lock_for(campaign_id)


@asynccontextmanager
async def owned_campaign_turn_lock(
    campaign_id: str,
    owner_id: str,
    *,
    not_found_detail: str = "Campaign not found.",
    fail_if_locked: bool = False,
    locked_detail: str = "A turn or state update is currently in progress for this campaign.",
) -> AsyncIterator[tuple[Any, CampaignRecord]]:
    """Authorize campaign ownership before acquiring the turn lock, then re-read fresh state inside."""
    await arequire_owned_campaign(
        campaign_id,
        owner_id,
        not_found_detail=not_found_detail,
    )
    lock = campaign_turn_lock(campaign_id)
    if fail_if_locked and lock.locked():
        raise DomainConflictError(locked_detail)
    async with lock:
        repo, fresh_campaign = await arequire_owned_campaign(
            campaign_id,
            owner_id,
            not_found_detail=not_found_detail,
        )
        yield repo, fresh_campaign


@contextmanager
def campaign_error_boundary(
    *,
    not_found_detail: str = "Campaign or resource not found.",
    bad_request_detail: str = "Invalid campaign request.",
    forbidden_detail: str = "Action requires GM Mode.",
    override_forbidden_detail: str | None = None,
    conflict_detail: str | None = None,
    value_error_status: int = 400,
) -> Iterator[None]:
    """Translate raw repository KeyError/PermissionError/ValueError exceptions into curated AppDomainErrors."""
    try:
        yield
    except HTTPException:
        raise
    except DomainForbiddenError as exc:
        if override_forbidden_detail is not None:
            raise DomainForbiddenError(
                override_forbidden_detail,
                internal_detail=exc.internal_detail or str(exc),
            ) from exc
        raise
    except DomainConflictError as exc:
        if conflict_detail is not None:
            raise DomainConflictError(
                conflict_detail,
                internal_detail=exc.internal_detail or str(exc),
            ) from exc
        raise
    except AppDomainError:
        raise
    except PermissionError as exc:
        raise DomainForbiddenError(
            override_forbidden_detail or forbidden_detail,
            internal_detail=str(exc),
        ) from exc
    except KeyError as exc:
        raise DomainNotFoundError(not_found_detail, internal_detail=str(exc)) from exc
    except ValueError as exc:
        if value_error_status == 400:
            raise DomainBadRequestError(
                bad_request_detail, internal_detail=str(exc)
            ) from exc
        if value_error_status == 422:
            raise DomainUnprocessableError(
                bad_request_detail, internal_detail=str(exc)
            ) from exc
        raise AppDomainError(
            bad_request_detail,
            status_code=value_error_status,
            internal_detail=str(exc),
        ) from exc
