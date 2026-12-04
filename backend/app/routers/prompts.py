"""Prompt presets, governance policy, and admin system prompt customization router."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.auth import get_current_user, require_admin
from app.config import settings
from app.dependencies import get_repo
from app.prompts import (
    PRESET_FACTORY_DEFAULT_PROMPTS,
    PRESET_PROMPTS_METADATA,
    SYSTEM_FACTORY_DEFAULT_PROMPTS,
    SYSTEM_PROMPTS_METADATA,
    get_prompt_category,
    is_preset_prompt_key,
    is_system_prompt_key,
)
from app.schemas.auth import UserProfile
from app.schemas.prompt import (
    PromptDefaultsResponse,
    PromptEditPermissions,
    PromptMetadata,
    PromptPresetCreatePayload,
    PromptPresetRecord,
    PromptPresetUpdatePayload,
    SystemPromptsAdminResponse,
    SystemPromptUpdatePayload,
)
from app.schemas.turn import CampaignRecord
from pydantic import BaseModel

logger = logging.getLogger("cybercantina.routers.prompts")
router = APIRouter(tags=["prompts"])


class SetCampaignPresetRequest(BaseModel):
    preset_id: str | None = None


class SetUserActivePresetRequest(BaseModel):
    preset_id: str | None = None


def _caller_permissions_and_disallowed(
    user: UserProfile,
) -> tuple[bool, PromptEditPermissions, set[str]]:
    is_admin = user.role == "admin"
    raw_perms = settings.get_prompt_edit_permissions(is_admin=is_admin)
    perms = PromptEditPermissions(**raw_perms)
    disallowed = {
        cat
        for cat in ("storytelling", "cognition", "wizard")
        if not raw_perms.get(cat, False)
    }
    return is_admin, perms, disallowed


def _validate_preset_prompt_writes(
    prompts: dict[str, str],
    *,
    is_admin: bool,
    perms: PromptEditPermissions,
    disallowed: set[str],
) -> None:
    for key in prompts:
        if not is_preset_prompt_key(key):
            raise HTTPException(
                status_code=400,
                detail=f"Prompt key '{key}' is not customizable in Prompt Presets.",
            )
    if not is_admin:
        if not perms.can_manage_custom_presets:
            raise HTTPException(
                status_code=403,
                detail="Server policy restricts custom prompt editing to administrators.",
            )
        for key in prompts:
            cat = get_prompt_category(key) or ""
            if cat in disallowed:
                raise HTTPException(
                    status_code=403,
                    detail=f"Server policy restricts editing '{cat}' prompts to administrators.",
                )


def _build_admin_system_prompts_response(repo: Any) -> SystemPromptsAdminResponse:
    overrides = repo.list_system_prompt_overrides()
    effective = dict(SYSTEM_FACTORY_DEFAULT_PROMPTS)
    for key, rec in overrides.items():
        if key in effective:
            effective[key] = rec.template
    return SystemPromptsAdminResponse(
        metadata=[PromptMetadata.model_validate(m) for m in SYSTEM_PROMPTS_METADATA],
        defaults=dict(SYSTEM_FACTORY_DEFAULT_PROMPTS),
        overrides=overrides,
        effective=effective,
    )


@router.get("/api/prompts/defaults", response_model=PromptDefaultsResponse)
def get_prompt_defaults(
    current_user: UserProfile = Depends(get_current_user),
) -> PromptDefaultsResponse:
    """Return preset defaults, metadata, edit permissions, and accessible presets."""
    repo = get_repo()
    _is_admin, perms, disallowed = _caller_permissions_and_disallowed(current_user)
    presets = repo.list_prompt_presets(
        user_id=current_user.id,
        disallowed_categories=disallowed,
    )
    ums = repo.get_user_model_settings(current_user.id)
    active_preset_id = ums.active_prompt_preset_id if ums else None
    return PromptDefaultsResponse(
        presets=presets,
        defaults=dict(PRESET_FACTORY_DEFAULT_PROMPTS),
        metadata=[PromptMetadata.model_validate(m) for m in PRESET_PROMPTS_METADATA],
        active_preset_id=active_preset_id,
        edit_permissions=perms,
    )


@router.get("/api/prompts/active")
def get_active_prompt_preset(
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, Any]:
    """Get the current user's active prompt preset."""
    repo = get_repo()
    ums = repo.get_user_model_settings(current_user.id)
    active_id = ums.active_prompt_preset_id if ums else None
    return {"active_prompt_preset_id": active_id}


@router.put("/api/prompts/active")
def set_active_prompt_preset(
    payload: SetUserActivePresetRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, Any]:
    """Set or clear the active prompt preset for the current user."""
    repo = get_repo()
    if payload.preset_id:
        preset = repo.get_prompt_preset(payload.preset_id)
        if not preset or (
            not preset.is_builtin
            and preset.owner_id
            and preset.owner_id != current_user.id
        ):
            raise HTTPException(
                status_code=404,
                detail=f"Preset '{payload.preset_id}' not found or access denied.",
            )
    repo.set_user_active_prompt_preset(current_user.id, payload.preset_id)
    return {"status": "ok", "active_prompt_preset_id": payload.preset_id}


@router.get("/api/prompts/presets", response_model=list[PromptPresetRecord])
def list_prompt_presets(
    current_user: UserProfile = Depends(get_current_user),
) -> list[PromptPresetRecord]:
    """List all presets accessible to the current user (built-in + owned)."""
    repo = get_repo()
    _is_admin, _perms, disallowed = _caller_permissions_and_disallowed(current_user)
    return repo.list_prompt_presets(
        user_id=current_user.id,
        disallowed_categories=disallowed,
    )


@router.get("/api/prompts/presets/{preset_id}", response_model=PromptPresetRecord)
def get_prompt_preset(
    preset_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> PromptPresetRecord:
    """Fetch details of a single prompt preset."""
    repo = get_repo()
    _is_admin, _perms, disallowed = _caller_permissions_and_disallowed(current_user)
    preset = repo.get_prompt_preset(preset_id, disallowed_categories=disallowed)
    if not preset:
        raise HTTPException(status_code=404, detail=f"Preset '{preset_id}' not found")
    if (
        not preset.is_builtin
        and preset.owner_id
        and preset.owner_id != current_user.id
    ):
        raise HTTPException(status_code=404, detail=f"Preset '{preset_id}' not found")
    return preset


@router.post("/api/prompts/presets", response_model=PromptPresetRecord)
def create_prompt_preset(
    payload: PromptPresetCreatePayload,
    current_user: UserProfile = Depends(get_current_user),
) -> PromptPresetRecord:
    """Create a new custom prompt preset (optionally cloned from an existing preset)."""
    repo = get_repo()
    is_admin, perms, disallowed = _caller_permissions_and_disallowed(current_user)
    if not is_admin and not perms.can_manage_custom_presets:
        raise HTTPException(
            status_code=403,
            detail="Server policy restricts creating custom prompt presets to administrators.",
        )

    if payload.prompts:
        _validate_preset_prompt_writes(
            payload.prompts,
            is_admin=is_admin,
            perms=perms,
            disallowed=disallowed,
        )

    base_prompts: dict[str, str] = {}
    if payload.base_preset_id:
        base = repo.get_prompt_preset(payload.base_preset_id)
        if not base or (
            not base.is_builtin
            and base.owner_id
            and base.owner_id != current_user.id
        ):
            raise HTTPException(
                status_code=404,
                detail=f"Base preset '{payload.base_preset_id}' not found or access denied.",
            )
        for key in base.overridden_keys:
            if key not in base.prompts:
                continue
            if not is_admin and not base.is_builtin:
                cat = get_prompt_category(key) or ""
                if cat in disallowed:
                    continue
            base_prompts[key] = base.prompts[key]

    if payload.prompts:
        base_prompts.update(payload.prompts)

    try:
        return repo.create_prompt_preset(
            owner_id=current_user.id,
            name=payload.name,
            description=payload.description,
            prompts=base_prompts,
            is_builtin=False,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/api/prompts/presets/{preset_id}", response_model=PromptPresetRecord)
def update_prompt_preset(
    preset_id: str,
    payload: PromptPresetUpdatePayload,
    current_user: UserProfile = Depends(get_current_user),
) -> PromptPresetRecord:
    """Update a custom prompt preset's metadata or templates."""
    repo = get_repo()
    is_admin, perms, disallowed = _caller_permissions_and_disallowed(current_user)
    if payload.prompts:
        _validate_preset_prompt_writes(
            payload.prompts,
            is_admin=is_admin,
            perms=perms,
            disallowed=disallowed,
        )
    try:
        updated = repo.update_prompt_preset(
            preset_id,
            name=payload.name,
            description=payload.description,
            prompts=payload.prompts,
            user_id=current_user.id,
        )
        return repo.get_prompt_preset(
            updated.id,
            disallowed_categories=disallowed,
        ) or updated
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.delete("/api/prompts/presets/{preset_id}")
def delete_prompt_preset(
    preset_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, Any]:
    """Delete a custom prompt preset."""
    repo = get_repo()
    try:
        deleted = repo.delete_prompt_preset(
            preset_id,
            user_id=current_user.id,
        )
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Preset '{preset_id}' not found")
        return {"status": "deleted", "id": preset_id}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/api/prompts/presets/{preset_id}/reset", response_model=PromptPresetRecord)
def reset_prompt_preset(
    preset_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> PromptPresetRecord:
    """Reset a custom prompt preset back to factory default prompt templates."""
    repo = get_repo()
    try:
        return repo.reset_prompt_preset(
            preset_id,
            user_id=current_user.id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.put("/api/campaigns/{campaign_id}/prompt-preset", response_model=CampaignRecord)
def set_campaign_prompt_preset(
    campaign_id: str,
    payload: SetCampaignPresetRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CampaignRecord:
    """Assign or clear an active prompt preset on a specific campaign."""
    repo = get_repo()
    if payload.preset_id:
        preset = repo.get_prompt_preset(payload.preset_id)
        if not preset or (
            not preset.is_builtin
            and preset.owner_id
            and preset.owner_id != current_user.id
        ):
            raise HTTPException(
                status_code=404,
                detail=f"Preset '{payload.preset_id}' not found or access denied.",
            )
    try:
        return repo.set_campaign_prompt_preset(
            campaign_id,
            payload.preset_id,
            owner_id=current_user.id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/admin/system-prompts", response_model=SystemPromptsAdminResponse)
def get_admin_system_prompts(
    _admin: UserProfile = Depends(require_admin),
) -> SystemPromptsAdminResponse:
    """Return metadata, factory defaults, sparse overrides, and effective templates for System Prompts."""
    return _build_admin_system_prompts_response(get_repo())


@router.put("/api/admin/system-prompts/{prompt_key}", response_model=SystemPromptsAdminResponse)
def update_admin_system_prompt(
    prompt_key: str,
    payload: SystemPromptUpdatePayload,
    admin_user: UserProfile = Depends(require_admin),
) -> SystemPromptsAdminResponse:
    """Update or prune a sparse server-global System Prompt override."""
    if not is_system_prompt_key(prompt_key):
        raise HTTPException(status_code=404, detail=f"System prompt '{prompt_key}' not found")
    repo = get_repo()
    try:
        repo.upsert_system_prompt_override(
            prompt_key,
            payload.template,
            updated_by=admin_user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _build_admin_system_prompts_response(repo)


@router.delete("/api/admin/system-prompts/{prompt_key}", response_model=SystemPromptsAdminResponse)
def reset_admin_system_prompt(
    prompt_key: str,
    _admin: UserProfile = Depends(require_admin),
) -> SystemPromptsAdminResponse:
    """Reset a single System Prompt back to Factory Default."""
    if not is_system_prompt_key(prompt_key):
        raise HTTPException(status_code=404, detail=f"System prompt '{prompt_key}' not found")
    repo = get_repo()
    repo.delete_system_prompt_override(prompt_key)
    return _build_admin_system_prompts_response(repo)


@router.post("/api/admin/system-prompts/reset-all", response_model=SystemPromptsAdminResponse)
def reset_all_admin_system_prompts(
    _admin: UserProfile = Depends(require_admin),
) -> SystemPromptsAdminResponse:
    """Reset all System Prompts back to Factory Defaults."""
    repo = get_repo()
    repo.reset_all_system_prompt_overrides()
    return _build_admin_system_prompts_response(repo)
