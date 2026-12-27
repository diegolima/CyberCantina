"""Orchestrator for transactional commit_staged_import of staged .zcc archives."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.config import settings
from app.db.repository import CantinaRepository
from app.dependencies import get_user_quota_bytes
from app.schemas.auth import UserProfile
from app.schemas.import_export import ImportCommitRequest, ImportCommitResponse
from app.services import zcc_campaign_io
from app.services.video_processor import cleanup_staging_paths
from app.services.zcc.ingest_media_prep import prepare_import_media
from app.services.zcc.ingest_personas_characters import ingest_characters, ingest_personas
from app.services.zcc.ingest_themes import ingest_themes_locked
from app.services.zcc.ingest_worlds import ingest_worlds
from app.services.zcc.staging import (
    StagedImport,
    _cleanup_expired_staged_imports_locked,
    _cleanup_staged_entry_paths,
    _open_safe_zip,
    _staged_imports,
    _staged_imports_lock,
)


def _claim_staged_for_commit(staged_token: str, user_id: str) -> StagedImport:
    with _staged_imports_lock:
        _cleanup_expired_staged_imports_locked()
        staged = _staged_imports.get(staged_token)
        if not staged:
            raise HTTPException(status_code=404, detail="Staged import session expired or not found.")
        if staged.user_id != user_id:
            raise HTTPException(status_code=403, detail="Unauthorized access to staged import session.")
        if not staged.is_native:
            raise HTTPException(
                status_code=400,
                detail="Staged file is a SillyTavern card. SillyTavern cards must be committed via the Character Creation Wizard.",
            )
        if staged.requires_password:
            raise HTTPException(
                status_code=400,
                detail="Archive is password-protected and must be unlocked before importing.",
            )
        if staged.in_progress:
            raise HTTPException(
                status_code=409,
                detail="This import is already being processed.",
            )
        staged.in_progress = True
        return staged


def _collect_campaign_asset_refs(
    campaigns_data: list[dict[str, Any]],
) -> tuple[set[str], set[str], set[str]]:
    campaign_world_ids: set[str] = {
        str(c.get("world_id") or "")
        for c in campaigns_data
        if isinstance(c, dict) and c.get("world_id")
    }
    campaign_char_ids: set[str] = set()
    campaign_persona_ids: set[str] = set()
    for camp_item in campaigns_data:
        if not isinstance(camp_item, dict):
            continue
        if camp_item.get("character_id"):
            campaign_char_ids.add(str(camp_item["character_id"]))
        if camp_item.get("persona_character_id"):
            campaign_char_ids.add(str(camp_item["persona_character_id"]))
        if camp_item.get("active_pov_actor_id"):
            campaign_char_ids.add(str(camp_item["active_pov_actor_id"]))
        for cc in camp_item.get("campaign_characters") or []:
            if isinstance(cc, dict) and cc.get("character_id"):
                campaign_char_ids.add(str(cc["character_id"]))
        for turn in camp_item.get("turns") or []:
            if isinstance(turn, dict) and turn.get("pov_actor_id"):
                campaign_char_ids.add(str(turn["pov_actor_id"]))
        if camp_item.get("persona_id"):
            campaign_persona_ids.add(str(camp_item["persona_id"]))
    return campaign_world_ids, campaign_char_ids, campaign_persona_ids


def _resolve_actor_and_media_policy(
    repo: CantinaRepository,
    req: ImportCommitRequest,
    staged: StagedImport,
    user_id: str,
) -> tuple[UserProfile | None, int | None, bool, bool, list[str]]:
    try:
        actor_user = repo.get_user_by_id(user_id)
    except KeyError:
        actor_user = None
    is_admin = actor_user is not None and actor_user.role == "admin"
    quota_bytes = get_user_quota_bytes(actor_user) if actor_user is not None else None
    eff_images = bool(req.import_images) and (is_admin or bool(settings.allow_image_uploads))
    eff_videos = (
        bool(req.import_videos) and eff_images and (is_admin or bool(settings.allow_video_uploads))
    )
    commit_warnings: list[str] = []
    archive_images_count = int(staged.parsed_payload.get("images_count") or 0)
    archive_videos_count = int(staged.parsed_payload.get("videos_count") or 0)
    if req.import_images and not eff_images and archive_images_count > 0:
        commit_warnings.append(
            "Image uploads are disabled by the server administrator; archive images (and linked videos) were skipped."
        )
    elif req.import_videos and not eff_videos and archive_videos_count > 0:
        commit_warnings.append(
            "Videos require importing their parent images; archive videos were skipped."
            if not eff_images
            else "Video uploads are disabled by the server administrator; archive videos were skipped."
        )
    return actor_user, quota_bytes, eff_images, eff_videos, commit_warnings


def _build_commit_response(
    *,
    imported_characters: list[str],
    imported_worlds: list[str],
    imported_personas: list[str],
    imported_campaigns: list[str],
    imported_themes: list[str],
    activated_theme_id: str | None,
    skipped_entities: list[str],
    errors: list[str],
    commit_warnings: list[str],
) -> ImportCommitResponse:
    parts = [
        f"{len(imported_characters)} characters",
        f"{len(imported_worlds)} worlds",
        f"{len(imported_personas)} personas",
    ]
    if imported_campaigns:
        parts.append(f"{len(imported_campaigns)} campaign(s)")
    if imported_themes:
        parts.append(f"{len(imported_themes)} theme(s)")
    msg = f"Import completed: {', '.join(parts)}."
    if skipped_entities:
        msg += f" Skipped {len(skipped_entities)} entities."
    if commit_warnings:
        msg += f" {len(commit_warnings)} media warning(s)."
    if errors:
        msg += f" Encountered {len(errors)} error(s)."

    return ImportCommitResponse(
        success=len(errors) == 0,
        imported_characters=imported_characters,
        imported_worlds=imported_worlds,
        imported_personas=imported_personas,
        imported_campaigns=imported_campaigns,
        imported_themes=imported_themes,
        activated_theme_id=activated_theme_id,
        skipped_entities=skipped_entities,
        errors=errors,
        warnings=commit_warnings,
        message=msg,
    )


async def commit_staged_import(
    repo: CantinaRepository,
    req: ImportCommitRequest,
    user_id: str,
) -> ImportCommitResponse:
    """Execute transactional ingestion of a staged native CyberCantina bundle."""
    staged = _claim_staged_for_commit(req.staged_token, user_id)
    committed = False
    zip_source: bytes | Path = (
        staged.decrypted_file_path
        if staged.decrypted_file_path is not None
        else (staged.staged_file_path if staged.staged_file_path is not None else (staged.data_bytes or b""))
    )
    zf: Any = None
    temp_staging_files: list[Path] = []
    try:
        zf = _open_safe_zip(zip_source)
        characters_data: list[dict[str, Any]] = staged.parsed_payload.get("characters", [])
        worlds_data: list[dict[str, Any]] = staged.parsed_payload.get("worlds", [])
        personas_data: list[dict[str, Any]] = staged.parsed_payload.get("personas", [])
        campaigns_data: list[dict[str, Any]] = staged.parsed_payload.get("campaigns", [])
        themes_data: list[dict[str, Any]] = staged.parsed_payload.get("themes", [])
        has_campaigns = len(campaigns_data) > 0
        standalone = bool(req.import_campaign_assets_as_standalone)
        camp_world_ids, camp_char_ids, camp_persona_ids = _collect_campaign_asset_refs(campaigns_data)
        actor_user, quota_bytes, eff_images, eff_videos, commit_warnings = _resolve_actor_and_media_policy(
            repo, req, staged, user_id
        )
        prep = await prepare_import_media(
            repo, zf, req, user_id=user_id, actor_user=actor_user, quota_bytes=quota_bytes,
            eff_images=eff_images, eff_videos=eff_videos, personas_data=personas_data,
            worlds_data=worlds_data, characters_data=characters_data, themes_data=themes_data,
            campaign_world_ids=camp_world_ids, campaign_char_ids=camp_char_ids,
            commit_warnings=commit_warnings, campaigns_data=campaigns_data,
        )
        temp_staging_files = prep.temp_staging_files

        imported_characters: list[str] = []
        imported_worlds: list[str] = []
        imported_personas: list[str] = []
        imported_campaigns: list[str] = []
        imported_themes: list[str] = []
        activated_theme_id: str | None = None
        skipped_entities: list[str] = []
        errors: list[str] = []
        id_remap: dict[str, str] = {}
        campaign_private_world_ids: set[str] = set()
        campaign_private_char_ids: set[str] = set()
        pending_origin_campaign_remaps: dict[str, str] = {}
        zip_names = set(zf.namelist())

        def _run_sync_ingestion() -> None:
            ingest_worlds(
                repo, zf, req, prep, worlds_data=worlds_data, user_id=user_id, actor_user=actor_user,
                has_campaigns=has_campaigns, standalone_campaign_assets=standalone,
                campaign_world_ids=camp_world_ids, eff_images=eff_images, zip_names=zip_names,
                id_remap=id_remap, imported_worlds=imported_worlds,
                campaign_private_world_ids=campaign_private_world_ids,
                skipped_entities=skipped_entities, errors=errors,
            )
            ingest_personas(
                repo, zf, req, prep, personas_data=personas_data, user_id=user_id, actor_user=actor_user,
                has_campaigns=has_campaigns, standalone_campaign_assets=standalone,
                campaign_persona_ids=camp_persona_ids, eff_images=eff_images, zip_names=zip_names,
                id_remap=id_remap, imported_personas=imported_personas,
                skipped_entities=skipped_entities, errors=errors,
            )
            incoming_campaign_ids = {
                str(c.get("id") or "").strip()
                for c in campaigns_data
                if isinstance(c, dict) and str(c.get("id") or "").strip()
            }
            ingest_characters(
                repo, zf, req, prep, characters_data=characters_data, user_id=user_id, actor_user=actor_user,
                has_campaigns=has_campaigns, standalone_campaign_assets=standalone,
                campaign_char_ids=camp_char_ids, eff_images=eff_images, zip_names=zip_names,
                id_remap=id_remap, imported_characters=imported_characters,
                campaign_private_char_ids=campaign_private_char_ids,
                skipped_entities=skipped_entities, errors=errors,
                pending_origin_campaign_remaps=pending_origin_campaign_remaps,
                incoming_campaign_ids=incoming_campaign_ids,
            )
            if campaigns_data:
                camp_names, camp_errors = zcc_campaign_io.ingest_campaigns_atomic(
                    repo, campaigns_data=campaigns_data, user_id=user_id, id_remap=id_remap,
                    import_as_standalone=standalone,
                    campaign_private_world_ids=campaign_private_world_ids,
                    campaign_private_char_ids=campaign_private_char_ids,
                    pending_origin_campaign_remaps=pending_origin_campaign_remaps,
                    zf=zf, prep=prep, eff_images=eff_images, actor_user=actor_user,
                )
                imported_campaigns.extend(camp_names)
                errors.extend(camp_errors)

        await asyncio.to_thread(_run_sync_ingestion)

        if themes_data:
            imported_themes, activated_theme_id, t_skipped, t_errors, t_warn = await asyncio.to_thread(
                ingest_themes_locked, repo, req, prep, user_id=user_id, actor_user=actor_user,
                quota_bytes=quota_bytes, themes_data=themes_data,
            )
            skipped_entities.extend(t_skipped)
            errors.extend(t_errors)
            commit_warnings.extend(t_warn)

        with _staged_imports_lock:
            popped = _staged_imports.pop(req.staged_token, None)
        committed = True
        _cleanup_staged_entry_paths(popped)

        return _build_commit_response(
            imported_characters=imported_characters, imported_worlds=imported_worlds,
            imported_personas=imported_personas, imported_campaigns=imported_campaigns,
            imported_themes=imported_themes, activated_theme_id=activated_theme_id,
            skipped_entities=skipped_entities, errors=errors, commit_warnings=commit_warnings,
        )
    finally:
        if not committed:
            with _staged_imports_lock:
                cur = _staged_imports.get(req.staged_token)
                if cur is not None and cur is staged:
                    cur.in_progress = False
        cleanup_staging_paths(*temp_staging_files)
        if zf is not None:
            zf.close()
