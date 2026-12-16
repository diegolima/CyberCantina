"""World-bundled cast CRUD and non-destructive library cloning router."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from app.auth import get_current_user
from app.dependencies import (
    format_mb,
    get_repo,
    get_user_media_lock,
    get_user_media_usage_bytes,
    get_user_quota_bytes,
    run_entity_pruner,
)
from app.routers.error_boundary import http_error_boundary
from app.security.media_path import PathTraversalError, safe_resolve_character_media_dir
from app.schemas.auth import UserProfile
from app.schemas.character import (
    CharacterRecord,
    CopyToLibraryRequest,
    WorldCastCreatePayload,
    WorldCastImportFromLibraryRequest,
)

router = APIRouter(tags=["world_cast"])


@router.get("/api/worlds/{world_id}/cast", response_model=list[CharacterRecord])
def list_world_cast(
    world_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> list[CharacterRecord]:
    """List non-deleted world-bundled secondary cast for world_id."""
    repo = get_repo()
    with http_error_boundary(
        not_found_detail="World not found.",
        bad_request_detail="Invalid world cast query.",
    ):
        return repo.list_world_cast(world_id, owner_id=current_user.id)


@router.post("/api/worlds/{world_id}/cast", response_model=CharacterRecord)
def create_world_cast_member(
    world_id: str,
    req: WorldCastCreatePayload,
    current_user: UserProfile = Depends(get_current_user),
) -> CharacterRecord:
    """Create a world-bundled secondary character inside world_id."""
    repo = get_repo()
    with http_error_boundary(
        not_found_detail="World not found.",
        bad_request_detail="Invalid world cast payload.",
    ), get_user_media_lock(current_user.id):
        return repo.create_world_bundled_character(
            world_id, req, owner_id=current_user.id
        )


@router.put("/api/worlds/{world_id}/cast/{character_id}", response_model=CharacterRecord)
def update_world_cast_member(
    world_id: str,
    character_id: str,
    req: WorldCastCreatePayload,
    background_tasks: BackgroundTasks,
    current_user: UserProfile = Depends(get_current_user),
) -> CharacterRecord:
    """Update a world-bundled cast member (CoW-forking if campaigns reference it)."""
    repo = get_repo()
    with http_error_boundary(
        not_found_detail="World or cast member not found.",
        bad_request_detail="Invalid world cast payload.",
    ):
        with get_user_media_lock(current_user.id):
            updated = repo.update_world_bundled_character(
                world_id, character_id, req, owner_id=current_user.id
            )
        background_tasks.add_task(run_entity_pruner)
        return updated


@router.delete("/api/worlds/{world_id}/cast/{character_id}")
def delete_world_cast_member(
    world_id: str,
    character_id: str,
    background_tasks: BackgroundTasks,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, int | str | bool]:
    """Soft-delete a world-bundled cast member and schedule background pruning."""
    repo = get_repo()
    with http_error_boundary(
        not_found_detail="World or cast member not found.",
        bad_request_detail="Invalid cast deletion request.",
    ):
        repo.get_world(world_id, base_only=True, owner_id=current_user.id)
        existing = repo.get_character(character_id, owner_id=current_user.id)
        if (
            existing.character_scope != "world_bundled"
            or existing.world_id != world_id
            or existing.origin_campaign_id is not None
        ):
            raise HTTPException(
                status_code=400,
                detail="Character is not a base bundled cast member of this world.",
            )
        result = repo.mark_character_pending_deletion(character_id, owner_id=current_user.id)
        background_tasks.add_task(run_entity_pruner)
        return result


def _enforce_clone_media_quota(
    repo: object,
    user: UserProfile,
    source_character_id: str,
) -> None:
    """Enforce per-user media storage quota before cloning a character's media directory."""
    quota = get_user_quota_bytes(user)
    if quota is None:
        return
    media_dir = getattr(repo, "media_dir", None)
    if not media_dir:
        return
    try:
        src_dir = safe_resolve_character_media_dir(media_dir, source_character_id)
    except (PathTraversalError, ValueError):
        return
    if not src_dir.is_dir():
        return
    clone_bytes = 0
    for item in src_dir.rglob("*"):
        try:
            if item.is_file():
                clone_bytes += item.stat().st_size
        except OSError:
            continue
    if clone_bytes <= 0:
        return
    used = get_user_media_usage_bytes(repo, user.id)  # type: ignore[arg-type]
    if (used + clone_bytes) > quota:
        raise HTTPException(
            status_code=413,
            detail=(
                f"Media storage quota exceeded ({format_mb(used)} / {format_mb(quota)} used). "
                "Delete existing character, persona, or world media files to free space."
            ),
        )


@router.post(
    "/api/worlds/{world_id}/cast/import-from-library",
    response_model=CharacterRecord,
)
def import_library_character_into_world_cast(
    world_id: str,
    req: WorldCastImportFromLibraryRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> CharacterRecord:
    """Clone an existing library character into world_id's bundled cast."""
    repo = get_repo()
    with http_error_boundary(
        not_found_detail="World or source character not found.",
        bad_request_detail="Invalid cast import request.",
    ), get_user_media_lock(current_user.id):
        repo.get_world(world_id, owner_id=current_user.id, base_only=True)
        repo.get_character(req.source_character_id, owner_id=current_user.id)
        _enforce_clone_media_quota(repo, current_user, req.source_character_id)
        return repo.copy_library_character_to_world_cast(
            world_id, req.source_character_id, owner_id=current_user.id
        )


@router.post(
    "/api/characters/{character_id}/copy-to-library",
    response_model=CharacterRecord,
)
def copy_character_to_library(
    character_id: str,
    req: CopyToLibraryRequest | None = None,
    current_user: UserProfile = Depends(get_current_user),
) -> CharacterRecord:
    """Clone a world-bundled (or existing) character into the top-level Characters library."""
    repo = get_repo()
    with http_error_boundary(
        not_found_detail="Character not found.",
        bad_request_detail="Invalid copy-to-library request.",
    ), get_user_media_lock(current_user.id):
        repo.get_character(character_id, owner_id=current_user.id)
        _enforce_clone_media_quota(repo, current_user, character_id)
        return repo.copy_character_to_library(
            character_id,
            owner_id=current_user.id,
            name=req.name if req is not None else None,
            clear_world_link=req.clear_world_link if req is not None else False,
        )
