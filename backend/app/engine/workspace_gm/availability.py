"""Effective GM model availability evaluator for Workspace Neuromancer."""

from __future__ import annotations

from typing import Any, Literal

from app.config import ModelProfile
from app.db.repository import CantinaRepository
from app.providers.local_relay import local_relay_hub, relay_tab_context
from app.providers.probe import ProbeRateLimited, probe_service
from app.providers.resolver import UnavailableCode, visibility_problem
from app.schemas.auth import UserProfile
from app.schemas.provider import ProviderRecord
from app.schemas.workspace_gm import (
    WorkspaceGmProviderTransport,
    WorkspaceGmReasonCode,
    WorkspaceGmStatusResponse,
)

_BROWSER_RELAY_TYPES = frozenset({"webgpu", "browser_ollama"})


def _status_response(
    *,
    available: bool,
    reason_code: WorkspaceGmReasonCode,
    detail: str,
    gm_profile: ModelProfile,
    gm_role: Literal["primary", "clerk"],
    gm_tools_enabled: bool,
    provider_id: str | None = None,
    provider_type: str | None = None,
    provider_transport: WorkspaceGmProviderTransport = "server",
    relay_connected: bool = False,
) -> WorkspaceGmStatusResponse:
    return WorkspaceGmStatusResponse(
        available=available,
        reason_code=reason_code,
        detail=detail,
        gm_model_role=gm_role,
        gm_model_name=gm_profile.model,
        gm_temperature=gm_profile.temperature,
        gm_max_tokens=gm_profile.max_tokens,
        gm_tools_enabled=gm_tools_enabled,
        provider_id=provider_id,
        provider_type=provider_type,
        provider_transport=provider_transport,
        relay_connected=relay_connected,
    )


def _map_visibility_reason(problem: UnavailableCode) -> tuple[WorkspaceGmReasonCode, str]:
    if problem == "not_visible":
        return "no_provider", "The selected Neuromancer provider is not available to this account."
    if problem == "disabled":
        return "provider_disabled", "The selected Neuromancer provider is currently disabled."
    if problem == "byop_disabled":
        return "provider_unusable", "Personal providers are disabled by the administrator."
    if problem == "browser_storage_disabled":
        return "provider_unusable", "Browser-stored provider credentials are disabled by the administrator."
    return "provider_unusable", "The selected Neuromancer provider cannot be used."


def _map_probe_error(error_code: str | None) -> tuple[WorkspaceGmReasonCode, str]:
    if error_code in ("unauthorized", "forbidden"):
        return (
            "provider_auth_error",
            "The selected Neuromancer provider rejected the configured credentials.",
        )
    if error_code:
        return (
            "provider_unreachable",
            "The selected Neuromancer provider could not be reached. Check provider connectivity and try again.",
        )
    return "ok", "Neuromancer is ready."


def _evaluate_browser_relay(
    *,
    user: UserProfile,
    record: ProviderRecord,
    gm_profile: ModelProfile,
    gm_role: Literal["primary", "clerk"],
    gm_tools_enabled: bool,
) -> WorkspaceGmStatusResponse:
    relay_status = local_relay_hub.get_status(user.id)
    tabs = list(relay_status.get("tabs") or [])
    connected = bool(relay_status.get("connected")) and bool(tabs)
    if not connected:
        return _status_response(
            available=False,
            reason_code="relay_disconnected",
            detail="Browser inference relay is not connected for this session.",
            gm_profile=gm_profile,
            gm_role=gm_role,
            gm_tools_enabled=gm_tools_enabled,
            provider_id=record.id,
            provider_type=record.type,
            provider_transport="browser_relay",
            relay_connected=False,
        )

    preferred_tab_id = relay_tab_context.get()
    active_tab = next(
        (t for t in tabs if preferred_tab_id and t.get("tab_id") == preferred_tab_id),
        tabs[0],
    )
    if record.type == "webgpu" and active_tab.get("webgpu_supported") is False:
        return _status_response(
            available=False,
            reason_code="provider_unusable",
            detail="WebGPU is not supported or failed to initialize in this browser.",
            gm_profile=gm_profile,
            gm_role=gm_role,
            gm_tools_enabled=gm_tools_enabled,
            provider_id=record.id,
            provider_type=record.type,
            provider_transport="browser_relay",
            relay_connected=True,
        )

    return _status_response(
        available=True,
        reason_code="ok",
        detail="Neuromancer is ready.",
        gm_profile=gm_profile,
        gm_role=gm_role,
        gm_tools_enabled=gm_tools_enabled,
        provider_id=record.id,
        provider_type=record.type,
        provider_transport="browser_relay",
        relay_connected=True,
    )


async def evaluate_workspace_gm_availability(
    *,
    repo: CantinaRepository,
    user: UserProfile,
    eff: Any,
    gm_profile: ModelProfile,
    gm_role: Literal["primary", "clerk"],
    probe_if_needed: bool = False,
) -> WorkspaceGmStatusResponse:
    """Evaluate whether Workspace Neuromancer has a configured, healthy effective GM model."""
    gm_tools_enabled = bool(getattr(eff, "gm_tools_enabled", False))
    if not (gm_profile.model or "").strip():
        return _status_response(
            available=False,
            reason_code="no_model",
            detail="No model is configured for Neuromancer.",
            gm_profile=gm_profile,
            gm_role=gm_role,
            gm_tools_enabled=gm_tools_enabled,
            provider_id=gm_profile.provider_id,
        )

    if not gm_profile.provider_id:
        if (gm_profile.base_url or "").strip():
            return _status_response(
                available=True,
                reason_code="ok",
                detail="Neuromancer is ready.",
                gm_profile=gm_profile,
                gm_role=gm_role,
                gm_tools_enabled=gm_tools_enabled,
                provider_transport="legacy",
            )
        return _status_response(
            available=False,
            reason_code="no_provider",
            detail="No model provider is configured for Neuromancer.",
            gm_profile=gm_profile,
            gm_role=gm_role,
            gm_tools_enabled=gm_tools_enabled,
        )

    record = repo.providers.get(gm_profile.provider_id)
    if record is None:
        return _status_response(
            available=False,
            reason_code="no_provider",
            detail="The configured Neuromancer provider could not be found.",
            gm_profile=gm_profile,
            gm_role=gm_role,
            gm_tools_enabled=gm_tools_enabled,
            provider_id=gm_profile.provider_id,
        )

    problem = visibility_problem(record, user.id)
    if problem is not None:
        code, detail = _map_visibility_reason(problem)
        return _status_response(
            available=False,
            reason_code=code,
            detail=detail,
            gm_profile=gm_profile,
            gm_role=gm_role,
            gm_tools_enabled=gm_tools_enabled,
            provider_id=record.id,
            provider_type=record.type,
        )

    if record.type in _BROWSER_RELAY_TYPES or record.credential_storage == "browser":
        return _evaluate_browser_relay(
            user=user,
            record=record,
            gm_profile=gm_profile,
            gm_role=gm_role,
            gm_tools_enabled=gm_tools_enabled,
        )

    if probe_if_needed or record.last_probed_at is None:
        try:
            probe_service.user_limiter.check(user.id)
            probe_res = await probe_service.probe(record, repo.providers, force=False)
            if probe_res.reachable:
                return _status_response(
                    available=True,
                    reason_code="ok",
                    detail="Neuromancer is ready.",
                    gm_profile=gm_profile,
                    gm_role=gm_role,
                    gm_tools_enabled=gm_tools_enabled,
                    provider_id=record.id,
                    provider_type=record.type,
                    provider_transport="server",
                )
            code, detail = _map_probe_error(probe_res.error_code or "unknown")
            return _status_response(
                available=False,
                reason_code=code,
                detail=detail,
                gm_profile=gm_profile,
                gm_role=gm_role,
                gm_tools_enabled=gm_tools_enabled,
                provider_id=record.id,
                provider_type=record.type,
                provider_transport="server",
            )
        except ProbeRateLimited:
            if record.last_probed_at is None:
                return _status_response(
                    available=False,
                    reason_code="provider_unreachable",
                    detail="Provider health check is temporarily rate-limited. Try again in a moment.",
                    gm_profile=gm_profile,
                    gm_role=gm_role,
                    gm_tools_enabled=gm_tools_enabled,
                    provider_id=record.id,
                    provider_type=record.type,
                    provider_transport="server",
                )

    if record.last_error_code:
        code, detail = _map_probe_error(record.last_error_code)
        return _status_response(
            available=False,
            reason_code=code,
            detail=detail,
            gm_profile=gm_profile,
            gm_role=gm_role,
            gm_tools_enabled=gm_tools_enabled,
            provider_id=record.id,
            provider_type=record.type,
            provider_transport="server",
        )

    return _status_response(
        available=True,
        reason_code="ok",
        detail="Neuromancer is ready.",
        gm_profile=gm_profile,
        gm_role=gm_role,
        gm_tools_enabled=gm_tools_enabled,
        provider_id=record.id,
        provider_type=record.type,
        provider_transport="server",
    )
