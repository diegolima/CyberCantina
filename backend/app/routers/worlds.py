"""Worlds and world creation wizard router."""

from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path
from typing import Literal
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.auth import get_current_user
from app.db.seed_updates import (
    dismiss_seeded_world_update,
    update_seeded_world_for_user,
)
from app.dependencies import (
    enforce_quota_and_write_webp,
    enforce_upload_policy,
    get_effective_user_model_settings,
    get_repo,
    get_user_media_lock,
    read_upload_bytes_bounded,
    render_webp_bytes,
    resolve_effective_models,
    run_entity_pruner,
    safe_resolve_asset_path,
    safe_resolve_world_media_path,
)
from app.engine.llm_client import ContentFilterBlockedError
from app.engine.movement import (
    compute_non_secret_reachable_location_ids,
    is_edge_traversable,
    is_world_clock_parseable,
)
from app.engine.parties import default_party_name
from app.engine.routine_extractor import suggest_unit_movement_plan
from app.errors import AppDomainError
from app.providers.local_relay import (
    RelayRemoteError,
    RelayUnavailableError,
    relay_tab_context,
    relay_user_context,
)
from app.routers.campaign_routes.turn_streaming import _RELAY_ERROR_MESSAGES
from app.routers.error_boundary import http_error_boundary
from app.routers.media import stage_and_commit_linked_video
from app.schemas.auth import UserProfile
from app.schemas.party import MovementPlanSuggestRequest, MovementPlanSuggestResponse
from app.schemas.seed import SeedUpdateRequest
from app.schemas.world import (
    LocationNode,
    WorldMapDraft,
    WorldMapReimagineRequest,
    WorldRecord,
    WorldSeedUpdateResponse,
    WorldUpdatePayload,
    WorldWizardCommitPayload,
    WorldWizardDraft,
    WorldWizardSeed,
)
from app.security.log_sanitize import sanitize_log_value
from app.wizards.world_wizard import generate_world_draft, reimagine_world_map

logger = logging.getLogger("cybercantina.routers.worlds")
router = APIRouter(tags=["worlds"])


@router.get("/api/worlds", response_model=list[WorldRecord])
def list_worlds(
    current_user: UserProfile = Depends(get_current_user),
) -> list[WorldRecord]:
    return get_repo().list_worlds(owner_id=current_user.id)


@router.get("/api/worlds/{world_id}", response_model=WorldRecord)
def get_world(
    world_id: str,
    base_only: bool = True,
    current_user: UserProfile = Depends(get_current_user),
) -> WorldRecord:
    with http_error_boundary(
        not_found_detail="World not found.",
        bad_request_detail="Invalid world request.",
    ):
        return get_repo().get_world(world_id, base_only=base_only, owner_id=current_user.id)


@router.post("/api/wizards/world/draft", response_model=WorldWizardDraft)
async def wizard_draft_world(
    seed: WorldWizardSeed,
    current_user: UserProfile = Depends(get_current_user),
) -> WorldWizardDraft:
    eff_actor, *_ = get_effective_user_model_settings(current_user.id)
    effective_prompts = get_repo().resolve_effective_prompts(user_id=current_user.id)
    try:
        return await generate_world_draft(
            seed,
            profile=eff_actor,
            prompt_template=effective_prompts.get("wizard_world_system"),
        )
    except (HTTPException, AppDomainError):
        raise
    except Exception as exc:
        logger.exception("World wizard draft failed: %s", sanitize_log_value(str(exc)))
        raise HTTPException(
            status_code=502,
            detail="Failed to generate world draft. Check your model provider and try again.",
        ) from exc


@router.post("/api/wizards/world/reimagine-map", response_model=WorldMapDraft)
async def wizard_reimagine_map(
    req: WorldMapReimagineRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> WorldMapDraft:
    eff_actor, *_ = get_effective_user_model_settings(current_user.id)
    effective_prompts = get_repo().resolve_effective_prompts(user_id=current_user.id)
    try:
        return await reimagine_world_map(
            req,
            profile=eff_actor,
            prompt_template=effective_prompts.get("wizard_map_reimagine_system"),
        )
    except (HTTPException, AppDomainError):
        raise
    except Exception as exc:
        logger.exception("World map reimagine failed: %s", sanitize_log_value(str(exc)))
        raise HTTPException(
            status_code=502,
            detail="Failed to reimagine world map. Check your model provider and try again.",
        ) from exc


@router.post("/api/wizards/world/commit", response_model=WorldRecord)
async def wizard_commit_world(
    draft: WorldWizardCommitPayload,
    current_user: UserProfile = Depends(get_current_user),
) -> WorldRecord:
    return await get_repo().acreate_world_from_draft(draft, owner_id=current_user.id)


@router.put("/api/worlds/{world_id}", response_model=WorldRecord)
async def update_world(
    world_id: str,
    payload: WorldUpdatePayload,
    current_user: UserProfile = Depends(get_current_user),
) -> WorldRecord:
    """Update a world in-place if unused, or silently fork a new version if used by campaigns."""
    with http_error_boundary(
        not_found_detail="World not found.",
        bad_request_detail="Invalid world update.",
    ):
        return await get_repo().aupdate_world(
            world_id, payload, owner_id=current_user.id
        )


class ConvertLocationToContainerRequest(BaseModel):
    container_name: str | None = None
    portal_name: str | None = None
    migrate_lore: bool = True


@router.post(
    "/api/worlds/{world_id}/locations/{location_id}/convert-to-container",
    response_model=WorldRecord,
)
def convert_location_to_container(
    world_id: str,
    location_id: str,
    req: ConvertLocationToContainerRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> WorldRecord:
    """Wrap an existing Level 0 location inside a new Level 1 container."""
    with http_error_boundary(
        not_found_detail="World or location not found.",
        bad_request_detail="Cannot convert location to container.",
    ):
        return get_repo().convert_location_to_container(
            world_id,
            location_id,
            container_name=req.container_name,
            portal_name=req.portal_name,
            migrate_lore=req.migrate_lore,
            owner_id=current_user.id,
        )


@router.delete(
    "/api/worlds/{world_id}/containers/{container_id}",
    response_model=WorldRecord,
)
def delete_world_container(
    world_id: str,
    container_id: str,
    reassign_to_container_id: str | None = Query(default=None),
    unparent_children: bool = Query(default=False),
    lore_disposal: Literal["delete", "reassign", "promote_to_world"] = Query(default="delete"),
    current_user: UserProfile = Depends(get_current_user),
) -> WorldRecord:
    """Delete a container from a world with explicit child reassignment/unparenting and Level 1 lore disposal."""
    with http_error_boundary(
        not_found_detail="World or container not found.",
        bad_request_detail="Cannot delete container.",
    ):
        return get_repo().delete_location_container(
            world_id,
            container_id,
            reassign_to_container_id=reassign_to_container_id,
            unparent_children=unparent_children,
            lore_disposal=lore_disposal,
            owner_id=current_user.id,
        )


@router.delete("/api/worlds/{world_id}")
def delete_world(
    world_id: str,
    background_tasks: BackgroundTasks,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, int | str | bool]:
    """Mark a world as pending deletion (hiding it from the UI) and trigger background pruning."""
    repo = get_repo()
    with http_error_boundary(
        not_found_detail="World not found.",
        bad_request_detail="Invalid world deletion request.",
    ):
        result = repo.mark_world_pending_deletion(world_id, owner_id=current_user.id)
        background_tasks.add_task(run_entity_pruner)
        return result


@router.post("/api/worlds/{world_id}/seed-update", response_model=WorldSeedUpdateResponse)
def apply_world_seed_update(
    world_id: str,
    req: SeedUpdateRequest,
    background_tasks: BackgroundTasks,
    current_user: UserProfile = Depends(get_current_user),
) -> WorldSeedUpdateResponse:
    """Apply a built-in seed update to a library world (in-place, CoW-forked, or copy-and-update)."""
    repo = get_repo()
    with http_error_boundary(
        not_found_detail="World not found.",
        bad_request_detail="Invalid seed update request.",
    ):
        with get_user_media_lock(current_user.id):
            updated_world, preserved_copy = update_seeded_world_for_user(
                repo,
                current_user.id,
                world_id,
                mode=req.mode,
                copy_name=req.copy_name,
            )
        background_tasks.add_task(run_entity_pruner)
        return WorldSeedUpdateResponse(
            updated_world=updated_world,
            preserved_copy=preserved_copy,
        )


@router.post("/api/worlds/{world_id}/seed-update/dismiss", response_model=WorldRecord)
def dismiss_world_seed_update(
    world_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> WorldRecord:
    """Dismiss the current seed update version badge for a library world."""
    repo = get_repo()
    with http_error_boundary(
        not_found_detail="World not found.",
        bad_request_detail="Invalid seed update dismissal request.",
    ), get_user_media_lock(current_user.id):
        return dismiss_seeded_world_update(repo, current_user.id, world_id)


# ------------------------------------------------------------------
# World Media (Images; extensible to Audio)
# ------------------------------------------------------------------


class WorldMediaLabelUpdateRequest(BaseModel):
    label: str = ""


class WorldMediaReorderRequest(BaseModel):
    ordered_media_ids: list[str]


@router.get("/api/media/worlds/{category}/{filename}")
def get_world_media(
    category: str,
    filename: str,
    current_user: UserProfile = Depends(get_current_user),
) -> FileResponse:
    """Serve a static world media asset (public showcase or legacy world path) when authorized."""
    repo = get_repo()
    target = safe_resolve_world_media_path(category, filename, media_dir=repo.media_dir)
    if not target.is_file():
        asset_fallback = safe_resolve_asset_path(category, filename, media_dir=repo.media_dir)
        if asset_fallback.is_file():
            target = asset_fallback
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Media asset not found.")

    if not repo.user_can_access_world_media(current_user.id, category, filename):
        raise HTTPException(status_code=404, detail="Media asset not found.")

    media_type = "image/webp" if category == "images" else "application/octet-stream"
    return FileResponse(
        target,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.post("/api/worlds/{world_id}/media", response_model=WorldRecord)
async def upload_world_media(
    world_id: str,
    file: UploadFile = File(...),
    label: str = Form(""),
    current_user: UserProfile = Depends(get_current_user),
) -> WorldRecord:
    """Upload a landscape/scene image to a saved world (CoW-forking if campaigns exist)."""
    enforce_upload_policy(current_user, "image")
    repo = get_repo()
    with http_error_boundary(not_found_detail="World not found."):
        repo.get_world(world_id, base_only=True, owner_id=current_user.id)

    file_bytes = await read_upload_bytes_bounded(file, 20 * 1024 * 1024)
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Empty upload payload.")

    media_id = f"wmed_{uuid.uuid4().hex[:10]}"
    filename = f"{media_id}.webp"
    target_path = safe_resolve_asset_path("images", filename, media_dir=repo.media_dir)

    webp_bytes = await asyncio.to_thread(
        render_webp_bytes, file_bytes, square_crop=False, max_size=1920
    )
    stem = Path(file.filename or "").stem.strip()
    effective_label = label.strip() or stem or "World Image"
    updated = await asyncio.to_thread(
        enforce_quota_and_write_webp,
        repo,
        current_user,
        webp_bytes,
        target_path,
        register_fn=lambda: repo.add_world_media(
            world_id,
            media_id=media_id,
            filename=filename,
            label=effective_label,
            mime_type="image/webp",
            byte_size=len(webp_bytes),
            media_type="image",
            owner_id=current_user.id,
        ),
    )
    assert updated is not None
    return updated


@router.post("/api/worlds/{world_id}/media/videos", response_model=WorldRecord)
async def upload_world_video(
    world_id: str,
    file: UploadFile = File(...),
    label: str = Form(""),
    linked_image_id: str | None = Form(None),
    current_user: UserProfile = Depends(get_current_user),
) -> WorldRecord:
    """Upload an MP4/WebM video linked to an existing world image or extracting a first-frame poster."""
    enforce_upload_policy(current_user, "video")
    repo = get_repo()
    with http_error_boundary(not_found_detail="World not found."):
        world = repo.get_world(world_id, base_only=True, owner_id=current_user.id)

    clean_linked_id = (
        linked_image_id.strip()
        if isinstance(linked_image_id, str) and linked_image_id.strip()
        else None
    )
    if clean_linked_id is not None:
        target_media = next((m for m in world.media if m.id == clean_linked_id), None)
        if target_media is None or target_media.media_type != "image":
            raise HTTPException(
                status_code=404,
                detail=f"World image '{clean_linked_id}' not found on world '{world_id}'.",
            )
        if target_media.is_public:
            raise HTTPException(
                status_code=400,
                detail="Cannot attach a private video to shared built-in artwork; upload the video standalone to create a new album image.",
            )

    stem = Path(file.filename or "").stem.strip()
    default_label = stem or "World Video"
    _probe, _vid_id, image_id, created_new_image = await stage_and_commit_linked_video(
        repo=repo,
        user=current_user,
        file=file,
        entity_scope="world",
        target_owner_id=current_user.id,
        linked_image_id=clean_linked_id,
        label_or_caption=label,
        default_image_label=default_label,
    )
    if created_new_image:
        try:
            return repo.link_existing_world_media_asset(
                world_id, image_id, owner_id=current_user.id
            )
        except Exception:
            repo.delete_media_asset(image_id)
            raise
    return repo.get_world(world_id, base_only=True, owner_id=current_user.id)


@router.delete("/api/worlds/{world_id}/media/{media_id}/video", response_model=WorldRecord)
def delete_world_media_video(
    world_id: str,
    media_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> WorldRecord:
    """Delete only the linked video on a world image while keeping the image itself."""
    repo = get_repo()
    with http_error_boundary(not_found_detail="World not found."):
        world = repo.get_world(world_id, base_only=True, owner_id=current_user.id)

    target_media = next((m for m in world.media if m.id == media_id), None)
    if target_media is None:
        raise HTTPException(status_code=404, detail=f"Media '{media_id}' not found on world '{world_id}'.")

    with http_error_boundary(
        not_found_detail="Linked video not found.",
        bad_request_detail="Invalid world media video deletion request.",
    ):
        deleted = repo.delete_linked_video(media_id, owner_id=current_user.id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"No linked video found for media '{media_id}'.")
    return repo.get_world(world_id, base_only=True, owner_id=current_user.id)


@router.patch("/api/worlds/{world_id}/media/{media_id}", response_model=WorldRecord)
def update_world_media_label(
    world_id: str,
    media_id: str,
    req: WorldMediaLabelUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> WorldRecord:
    """Update a world media item's label (CoW-forking if campaigns reference the world)."""
    with http_error_boundary(
        not_found_detail="World media not found.",
        bad_request_detail="Invalid world media label update.",
    ):
        return get_repo().update_world_media_label(
            world_id, media_id, req.label, owner_id=current_user.id
        )


@router.put("/api/worlds/{world_id}/media/reorder", response_model=WorldRecord)
def reorder_world_media(
    world_id: str,
    req: WorldMediaReorderRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> WorldRecord:
    """Reorder media items on a world (first image becomes the Home card primary visual)."""
    with http_error_boundary(
        not_found_detail="World not found.",
        bad_request_detail="Invalid world media reorder request.",
    ):
        return get_repo().reorder_world_media(
            world_id, req.ordered_media_ids, owner_id=current_user.id
        )


@router.get("/api/worlds/{world_id}/media/{media_id}/impact")
def get_world_media_delete_impact(
    world_id: str,
    media_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, str | int | bool]:
    """Return active campaign count (including sibling CoW forks) referencing media_id."""
    with http_error_boundary(not_found_detail="World media not found."):
        return get_repo().get_world_media_usage_summary(
            world_id, media_id, owner_id=current_user.id
        )


@router.get("/api/worlds/{world_id}/delete-impact")
def get_world_delete_impact(
    world_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, str | int]:
    """Return direct and sibling-fork campaign impact for deleting world_id."""
    with http_error_boundary(not_found_detail="World not found."):
        return get_repo().get_world_delete_impact(world_id, owner_id=current_user.id)


@router.delete("/api/worlds/{world_id}/media/{media_id}", response_model=WorldRecord)
def delete_world_media(
    world_id: str,
    media_id: str,
    current_user: UserProfile = Depends(get_current_user),
) -> WorldRecord:
    """Hard-delete a world media item (DB row + physical file) to reclaim quota immediately."""
    with http_error_boundary(not_found_detail="World media not found."):
        return get_repo().delete_world_media(
            world_id, media_id, owner_id=current_user.id
        )


def _compute_world_suggest_allowed_ids(
    world: WorldRecord,
    req: MovementPlanSuggestRequest,
    starting_loc: LocationNode | None,
) -> set[str]:
    """Compute non-secret-reachable IDs expanded by any explicitly enabled authoring link overrides."""
    valid_loc_ids = {loc.id for loc in world.locations}
    allowed_ids = compute_non_secret_reachable_location_ids(
        world.locations,
        world.edges,
        start_location_id=starting_loc.id if starting_loc is not None else None,
    )
    if req.known_secret_links or req.bypass_blocked_links:
        from collections import deque

        adj: dict[str, list[str]] = {}
        for edge in world.edges:
            if (
                edge.from_location_id in valid_loc_ids
                and edge.to_location_id in valid_loc_ids
                and is_edge_traversable(
                    edge,
                    known_secret_links=req.known_secret_links,
                    bypass_blocked_links=req.bypass_blocked_links,
                )
            ):
                adj.setdefault(edge.from_location_id, []).append(edge.to_location_id)
        seeds = list(allowed_ids)
        if req.start_location_id and req.start_location_id.strip() in allowed_ids:
            seeds.append(req.start_location_id.strip())
        queue = deque(seeds)
        while queue:
            cur = queue.popleft()
            for nxt in adj.get(cur, ()):
                if nxt not in allowed_ids:
                    allowed_ids.add(nxt)
                    queue.append(nxt)
    return allowed_ids


@router.post(
    "/api/worlds/{world_id}/movement-plan/suggest",
    response_model=MovementPlanSuggestResponse,
)
async def suggest_world_movement_plan(
    world_id: str,
    req: MovementPlanSuggestRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> MovementPlanSuggestResponse:
    """Draft a constrained Step 3 Mode 2 starting routine strictly within reachable world locations."""
    repo = get_repo()
    try:
        world = repo.get_world(world_id, base_only=True, owner_id=current_user.id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"World '{world_id}' not found.") from None
    except ValueError:
        raise HTTPException(status_code=400, detail="World request cannot be processed.") from None

    world_ts = getattr(world.global_rules, "starting_timestamp", None)
    if not is_world_clock_parseable(world_ts):
        raise HTTPException(
            status_code=422,
            detail="Daily clock routines require a parseable world clock (YYYY-MM-DD HH:MM).",
        )

    starting_loc = next(
        (loc for loc in world.locations if loc.is_starting_location),
        world.locations[0] if world.locations else None,
    )
    allowed_ids = _compute_world_suggest_allowed_ids(world, req, starting_loc)

    if len(allowed_ids) < 2:
        raise HTTPException(
            status_code=422,
            detail="Daily routine suggestions require at least 2 reachable locations in this world.",
        )
    allowed_locations = [loc for loc in world.locations if loc.id in allowed_ids]

    raw_cids: list[str] = []
    if req.unit_id and req.unit_id != "user":
        raw_cids.append(req.unit_id)
    for mid in req.member_ids:
        if mid and mid != "user" and mid not in raw_cids:
            raw_cids.append(mid)
    target_cids: list[str] = (
        raw_cids if req.unit_kind == "party" else raw_cids[:1] if raw_cids else []
    )
    # Enforce owner-scoped lookup on every submitted character ID regardless of unit_kind
    for cid in raw_cids:
        try:
            _ = repo.get_character(cid, owner_id=current_user.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"Character '{cid}' not found.") from exc

    char_summaries: list[str] = []
    loaded_names: dict[str, str] = {}
    for cid in target_cids:
        try:
            ch = repo.get_character(cid, owner_id=current_user.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"Character '{cid}' not found.") from exc
        loaded_names[cid] = ch.name
        char_summaries.append(f"{ch.name}: {ch.tagline or ch.core_persona[:160]}")

    unit_name = (req.unit_name or "").strip() or (
        default_party_name(target_cids, loaded_names)
        if req.unit_kind == "party"
        else (loaded_names.get(target_cids[0], target_cids[0]) if target_cids else "Traveler")
    )
    if not char_summaries and req.character_summary and req.character_summary.strip():
        char_summaries.append(f"{unit_name}: {req.character_summary.strip()[:300]}")
    start_loc_id = (req.start_location_id or "").strip() or (
        starting_loc.id if starting_loc is not None else None
    )
    if start_loc_id not in allowed_ids:
        start_loc_id = starting_loc.id if starting_loc is not None else None

    eff = resolve_effective_models(current_user.id)
    effective_prompts = repo.resolve_effective_prompts(user_id=current_user.id)
    origin_tab_id = relay_tab_context.get()
    user_tok = relay_user_context.set(current_user.id)
    tab_tok = relay_tab_context.set(origin_tab_id)
    try:
        res = await suggest_unit_movement_plan(
            unit_kind=req.unit_kind,
            unit_name=unit_name,
            character_summaries=char_summaries,
            allowed_locations=allowed_locations,
            edges=world.edges,
            start_location_id=start_loc_id,
            shared_goal=(req.shared_goal or "").strip() or None,
            world_timestamp=world_ts,
            preferred_mode=req.preferred_mode or "routine",
            preferred_layer=req.preferred_layer,
            user_hint=req.hint,
            clerk_profile=eff.clerk,
            prompt_template=effective_prompts.get("movement_plan_suggest_system"),
            known_secret_links=req.known_secret_links,
            bypass_blocked_links=req.bypass_blocked_links,
        )
        return MovementPlanSuggestResponse(
            mode=res.mode,
            routine_entries=res.routine_entries,
            route_stops=res.route_stops,
            target_location_ids=res.target_location_ids,
            loop=res.loop,
            dwell_minutes=res.dwell_minutes,
            unit_speed_modifier=res.unit_speed_modifier,
            rationale=res.rationale,
            clock_parseable=True,
        )
    except RelayUnavailableError:
        raise HTTPException(status_code=503, detail=_RELAY_ERROR_MESSAGES["relay_unavailable"]) from None
    except RelayRemoteError as exc:
        raise HTTPException(
            status_code=502,
            detail=_RELAY_ERROR_MESSAGES.get(exc.code, _RELAY_ERROR_MESSAGES["inference_failed"]),
        ) from None
    except ContentFilterBlockedError:
        raise HTTPException(status_code=422, detail="Route suggestion was blocked by content safety filters.") from None
    except ValueError:
        raise HTTPException(status_code=422, detail="Unable to build route suggestion from reachable locations.") from None
    except Exception:
        raise HTTPException(
            status_code=502,
            detail="Clerk could not suggest a route right now. Check your model provider and try again.",
        ) from None
    finally:
        relay_tab_context.reset(tab_tok)
        relay_user_context.reset(user_tok)
