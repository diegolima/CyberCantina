"""Router for user UI theme library management, activation, and background media uploads."""

from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.auth import get_current_user
from app.dependencies import (
    enforce_upload_policy,
    format_mb,
    get_repo,
    get_user_media_lock,
    get_user_media_usage_bytes,
    get_user_quota_bytes,
    read_upload_bytes_bounded,
    render_webp_bytes,
    safe_resolve_asset_path,
)
from app.schemas.auth import UserProfile
from app.schemas.theme import (
    ThemeActivateRequest,
    ThemeBackgroundSlot,
    ThemeCreateRequest,
    ThemeDuplicateRequest,
    ThemeLibraryResponse,
    ThemeRecord,
    ThemeUpdateRequest,
    get_builtin_theme,
)
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.routers.themes")
router = APIRouter(tags=["themes"])


@router.get("/api/themes", response_model=ThemeLibraryResponse)
def list_themes(current_user: UserProfile = Depends(get_current_user)) -> ThemeLibraryResponse:
    """List built-in presets and user-owned custom themes plus active_theme_id."""
    repo = get_repo()
    return ThemeLibraryResponse(
        active_theme_id=repo.get_active_theme_id(current_user.id),
        themes=repo.list_user_themes(current_user.id),
    )


@router.put("/api/themes/active", response_model=ThemeLibraryResponse)
def activate_theme(
    req: ThemeActivateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> ThemeLibraryResponse:
    """Switch the current user's globally active UI theme."""
    repo = get_repo()
    try:
        active_id = repo.set_active_theme_id(current_user.id, req.theme_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Theme not found.") from exc
    logger.info(
        "User '%s' activated UI theme '%s'",
        sanitize_log_value(current_user.username),
        sanitize_log_value(active_id),
    )
    return ThemeLibraryResponse(
        active_theme_id=active_id,
        themes=repo.list_user_themes(current_user.id),
    )


@router.post("/api/themes", response_model=ThemeRecord, status_code=201)
def create_theme(
    req: ThemeCreateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> ThemeRecord:
    """Create a new custom UI theme immediately (ready for background uploads)."""
    repo = get_repo()
    try:
        created = repo.create_user_theme(
            current_user.id,
            name=req.name,
            description=req.description,
            config=req.config,
            activate=req.activate,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    logger.info(
        "User '%s' created UI theme '%s' (%s)",
        sanitize_log_value(current_user.username),
        sanitize_log_value(created.name),
        sanitize_log_value(created.id),
    )
    return created


@router.post("/api/themes/{theme_id}/duplicate", response_model=ThemeRecord, status_code=201)
def duplicate_theme(
    theme_id: str,
    req: ThemeDuplicateRequest | None = None,
    current_user: UserProfile = Depends(get_current_user),
) -> ThemeRecord:
    """Clone a built-in preset or user-owned custom theme into a new custom theme."""
    repo = get_repo()
    body = req or ThemeDuplicateRequest()
    try:
        with get_user_media_lock(current_user.id):
            duplicated = repo.duplicate_theme(
                current_user.id,
                theme_id,
                name=body.name,
                activate=body.activate,
            )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Theme not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return duplicated


@router.put("/api/themes/{theme_id}", response_model=ThemeRecord)
def update_theme(
    theme_id: str,
    req: ThemeUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> ThemeRecord:
    """Update a user-owned custom theme's colors, atmosphere, fallback colors, and labels."""
    repo = get_repo()
    try:
        updated = repo.update_user_theme(
            current_user.id,
            theme_id,
            name=req.name,
            description=req.description,
            config=req.config,
            allow_asset_replace=False,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Theme not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return updated


@router.delete("/api/themes/{theme_id}")
def delete_theme(
    theme_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, object]:
    """Delete a user-owned custom theme and clean up any unreferenced background media."""
    repo = get_repo()
    try:
        with get_user_media_lock(current_user.id):
            deleted = repo.delete_user_theme(current_user.id, theme_id)
            if deleted:
                active_id = repo.get_active_theme_id(current_user.id)
            else:
                active_id = ""
    except PermissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Theme not found.")
    return {
        "deleted": True,
        "theme_id": theme_id,
        "active_theme_id": active_id,
    }


@router.post("/api/themes/{theme_id}/backgrounds/{slot}", response_model=ThemeRecord)
async def upload_theme_background(
    theme_id: str,
    slot: ThemeBackgroundSlot,
    file: UploadFile = File(...),
    current_user: UserProfile = Depends(get_current_user),
) -> ThemeRecord:
    """Upload and WebP-encode a background image for one of a custom theme's 4 slots."""
    enforce_upload_policy(current_user, "image")
    if get_builtin_theme(theme_id) is not None:
        raise HTTPException(
            status_code=400,
            detail="Built-in themes cannot be modified; duplicate to customize.",
        )

    repo = get_repo()
    try:
        repo.get_user_theme(current_user.id, theme_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Theme not found.") from exc

    raw_bytes = await read_upload_bytes_bounded(file, 20 * 1024 * 1024)
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Empty upload payload.")

    webp_bytes = await asyncio.to_thread(
        render_webp_bytes, raw_bytes, square_crop=False, max_size=2560
    )

    asset_id = f"tbg_{uuid.uuid4().hex[:10]}"
    filename = f"{asset_id}.webp"
    target_path: Path = safe_resolve_asset_path("images", filename, media_dir=repo.media_dir)

    def _commit_slot_upload() -> ThemeRecord:
        with get_user_media_lock(current_user.id):
            fresh_theme = repo.get_user_theme(current_user.id, theme_id)
            old_slot = getattr(fresh_theme.config.backgrounds, slot)
            old_asset_id = old_slot.image_asset_id
            replaced_bytes = 0
            if old_asset_id:
                refcount = repo.count_theme_asset_references(current_user.id, old_asset_id)
                if refcount == 1:
                    old_row = repo.get_media_asset(old_asset_id)
                    if old_row is not None:
                        replaced_bytes = int(old_row.get("byte_size") or 0)

            quota = get_user_quota_bytes(current_user)
            if quota is not None:
                used = get_user_media_usage_bytes(repo, current_user.id)
                net_added = len(webp_bytes) - max(0, replaced_bytes)
                if net_added > 0 and (used + net_added) > quota:
                    raise HTTPException(
                        status_code=413,
                        detail=(
                            f"Media storage quota exceeded ({format_mb(used)} / {format_mb(quota)} used). "
                            "Delete existing character, persona, world, or theme media files to free space."
                        ),
                    )

            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_bytes(webp_bytes)
            try:
                return repo.set_theme_background_asset(
                    current_user.id,
                    theme_id,
                    slot,
                    asset_id=asset_id,
                    filename=filename,
                    mime_type="image/webp",
                    byte_size=len(webp_bytes),
                )
            except Exception:
                target_path.unlink(missing_ok=True)
                raise

    try:
        return await asyncio.to_thread(_commit_slot_upload)
    except HTTPException:
        raise
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Theme not found.") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning(
            "Failed to persist theme background for '%s': %s",
            sanitize_log_value(theme_id),
            sanitize_log_value(type(exc).__name__),
        )
        raise HTTPException(status_code=500, detail="Failed to save theme background.") from exc


@router.delete("/api/themes/{theme_id}/backgrounds/{slot}", response_model=ThemeRecord)
def clear_theme_background(
    theme_id: str,
    slot: ThemeBackgroundSlot,
    current_user: UserProfile = Depends(get_current_user),
) -> ThemeRecord:
    """Clear a custom theme's background slot image back to its fallback color."""
    repo = get_repo()
    try:
        with get_user_media_lock(current_user.id):
            return repo.clear_theme_background_asset(current_user.id, theme_id, slot)
    except PermissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Theme not found.") from exc
