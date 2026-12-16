"""Pre-rendering, quota preflight, and theme media preparation for commit_staged_import."""

from __future__ import annotations

import asyncio
import logging
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.config import settings
from app.db.repository import CantinaRepository
from app.dependencies import (
    format_mb,
    get_user_media_lock,
    get_user_media_usage_bytes,
    render_webp_bytes,
)
from app.schemas.auth import UserProfile
from app.schemas.character import VALID_EMOTIONS
from app.schemas.import_export import ImportCommitRequest
from app.schemas.theme import THEME_BACKGROUND_SLOTS, sanitize_plain_label
from app.security.log_sanitize import sanitize_log_value
from app.services.video_processor import VideoProbeMetadata
from app.services.zcc.media_and_serialization import _find_matching_user_theme
from app.services.zcc.staging import _extract_zip_video_to_staging, _resolve_zip_member

logger = logging.getLogger("cybercantina.import_export")


@dataclass
class PreparedImportMedia:
    """Pre-rendered image/video buffers and extracted staging paths for a commit session."""

    pre_rendered_media: dict[tuple[int, str, str], bytes] = field(default_factory=dict)
    pre_rendered_world_media: dict[tuple[int, int], bytes] = field(default_factory=dict)
    pre_rendered_persona_media: dict[tuple[int, str, str], bytes] = field(default_factory=dict)
    pre_rendered_campaign_persona_media: dict[tuple[int, str, str], bytes] = field(
        default_factory=dict
    )
    pre_rendered_theme_by_member: dict[str, bytes] = field(default_factory=dict)
    theme_slot_members: dict[tuple[int, str], str] = field(default_factory=dict)
    staged_videos: dict[tuple[str, int, int], tuple[Path, VideoProbeMetadata]] = field(
        default_factory=dict
    )
    temp_staging_files: list[Path] = field(default_factory=list)
    total_media_bytes: int = 0


def _resolve_conflict_strategy(
    req: ImportCommitRequest,
    entity_id: str,
    entity_name: str,
) -> str:
    return (
        req.conflict_strategies.get(entity_id)
        or req.conflict_strategies.get(entity_name)
        or req.default_conflict_strategy
    )


def _prerender_entity_media(
    repo: CantinaRepository,
    zf: zipfile.ZipFile,
    req: ImportCommitRequest,
    prep: PreparedImportMedia,
    *,
    personas_data: list[dict[str, Any]],
    worlds_data: list[dict[str, Any]],
    characters_data: list[dict[str, Any]],
    campaign_world_ids: set[str],
    campaign_char_ids: set[str],
    zip_names: set[str],
    eff_videos: bool,
    max_video_bytes: int,
    campaigns_data: list[dict[str, Any]] | None = None,
) -> None:
    for p_idx, p in enumerate(personas_data):
        old_p_id = str(p.get("id") or "")
        p_name = str(p.get("name") or "Unnamed Persona").strip()
        if _resolve_conflict_strategy(req, old_p_id, p_name) == "skip":
            continue
        raw_portrait = p.get("portrait_url")
        if isinstance(raw_portrait, str) and raw_portrait.strip():
            zip_member = _resolve_zip_member(raw_portrait, zip_names)
            if zip_member:
                webp_bytes = render_webp_bytes(zf.read(zip_member), square_crop=True, max_size=512)
                prep.pre_rendered_persona_media[(p_idx, "portrait", "default")] = webp_bytes
                prep.total_media_bytes += len(webp_bytes)
        for g_idx, g_item in enumerate(p.get("gallery") or []):
            if not isinstance(g_item, dict):
                continue
            zip_member = _resolve_zip_member(g_item.get("url", ""), zip_names)
            if zip_member:
                webp_bytes = render_webp_bytes(zf.read(zip_member), square_crop=False, max_size=1920)
                prep.pre_rendered_persona_media[(p_idx, "gallery", str(g_idx))] = webp_bytes
                prep.total_media_bytes += len(webp_bytes)
                if eff_videos:
                    v_member = _resolve_zip_member(g_item.get("video_url", ""), zip_names)
                    if v_member:
                        v_path, v_probe = _extract_zip_video_to_staging(
                            zf, v_member, media_dir=repo.media_dir, max_bytes=max_video_bytes
                        )
                        prep.temp_staging_files.append(v_path)
                        prep.staged_videos[("persona", p_idx, g_idx)] = (v_path, v_probe)
                        prep.total_media_bytes += v_probe.byte_size

    for w_idx, w in enumerate(worlds_data):
        old_world_id = str(w.get("id") or "")
        w_name = str(w.get("name") or "Unnamed World").strip()
        if _resolve_conflict_strategy(req, old_world_id, w_name) == "skip" and old_world_id not in campaign_world_ids:
            continue
        for m_idx, m_item in enumerate(w.get("media") or []):
            if not isinstance(m_item, dict) or str(m_item.get("media_type") or "image") != "image":
                continue
            zip_member = _resolve_zip_member(m_item.get("url", ""), zip_names)
            if zip_member:
                webp_bytes = render_webp_bytes(zf.read(zip_member), square_crop=False, max_size=1920)
                prep.pre_rendered_world_media[(w_idx, m_idx)] = webp_bytes
                prep.total_media_bytes += len(webp_bytes)
                if eff_videos:
                    v_member = _resolve_zip_member(m_item.get("video_url", ""), zip_names)
                    if v_member:
                        v_path, v_probe = _extract_zip_video_to_staging(
                            zf, v_member, media_dir=repo.media_dir, max_bytes=max_video_bytes
                        )
                        prep.temp_staging_files.append(v_path)
                        prep.staged_videos[("world", w_idx, m_idx)] = (v_path, v_probe)
                        prep.total_media_bytes += v_probe.byte_size

    for c_idx, c in enumerate(characters_data):
        old_c_id = str(c.get("id") or "")
        c_name = str(c.get("name") or "Unnamed Character").strip()
        if _resolve_conflict_strategy(req, old_c_id, c_name) == "skip" and old_c_id not in campaign_char_ids:
            continue
        for emotion, rel_path in (c.get("portraits") or {}).items():
            clean_emotion = str(emotion).strip().lower()
            zip_member = _resolve_zip_member(rel_path, zip_names)
            if zip_member and clean_emotion in VALID_EMOTIONS:
                webp_bytes = render_webp_bytes(zf.read(zip_member), square_crop=True, max_size=512)
                prep.pre_rendered_media[(c_idx, "portrait", clean_emotion)] = webp_bytes
                prep.total_media_bytes += len(webp_bytes)
        for g_idx, g_item in enumerate(c.get("gallery") or []):
            if not isinstance(g_item, dict):
                continue
            zip_member = _resolve_zip_member(g_item.get("url", ""), zip_names)
            if zip_member:
                webp_bytes = render_webp_bytes(zf.read(zip_member), square_crop=False, max_size=1920)
                prep.pre_rendered_media[(c_idx, "gallery", str(g_idx))] = webp_bytes
                prep.total_media_bytes += len(webp_bytes)
                if eff_videos:
                    v_member = _resolve_zip_member(g_item.get("video_url", ""), zip_names)
                    if v_member:
                        v_path, v_probe = _extract_zip_video_to_staging(
                            zf, v_member, media_dir=repo.media_dir, max_bytes=max_video_bytes
                        )
                        prep.temp_staging_files.append(v_path)
                        prep.staged_videos[("character", c_idx, g_idx)] = (v_path, v_probe)
                        prep.total_media_bytes += v_probe.byte_size

    for camp_idx, camp_item in enumerate(campaigns_data or ()):
        if not isinstance(camp_item, dict):
            continue
        raw_pc = camp_item.get("campaign_persona_character")
        if not isinstance(raw_pc, dict):
            continue
        for emotion, rel_path in (raw_pc.get("portraits") or {}).items():
            clean_emotion = str(emotion).strip().lower()
            zip_member = _resolve_zip_member(rel_path, zip_names)
            if zip_member and clean_emotion in VALID_EMOTIONS:
                webp_bytes = render_webp_bytes(zf.read(zip_member), square_crop=True, max_size=512)
                prep.pre_rendered_campaign_persona_media[(-1 - camp_idx, "portrait", clean_emotion)] = webp_bytes
                prep.total_media_bytes += len(webp_bytes)
        for g_idx, g_item in enumerate(raw_pc.get("gallery") or []):
            if not isinstance(g_item, dict):
                continue
            zip_member = _resolve_zip_member(g_item.get("url", ""), zip_names)
            if zip_member:
                webp_bytes = render_webp_bytes(zf.read(zip_member), square_crop=False, max_size=1920)
                prep.pre_rendered_campaign_persona_media[(-1 - camp_idx, "gallery", str(g_idx))] = webp_bytes
                prep.total_media_bytes += len(webp_bytes)
                if eff_videos:
                    v_member = _resolve_zip_member(g_item.get("video_url", ""), zip_names)
                    if v_member:
                        v_path, v_probe = _extract_zip_video_to_staging(
                            zf, v_member, media_dir=repo.media_dir, max_bytes=max_video_bytes
                        )
                        prep.temp_staging_files.append(v_path)
                        prep.staged_videos[("character", -1 - camp_idx, g_idx)] = (v_path, v_probe)
                        prep.total_media_bytes += v_probe.byte_size


async def _prerender_theme_media(
    repo: CantinaRepository,
    zf: zipfile.ZipFile,
    req: ImportCommitRequest,
    prep: PreparedImportMedia,
    *,
    user_id: str,
    themes_data: list[dict[str, Any]],
    zip_names: set[str],
    commit_warnings: list[str],
) -> None:
    max_theme_image_bytes = 20 * 1024 * 1024
    existing_custom_pre = [t for t in repo.list_user_themes(user_id) if not t.is_builtin]
    failed_theme_members: set[str] = set()
    for t_idx, t_raw in enumerate(themes_data):
        if not isinstance(t_raw, dict):
            continue
        old_t_id = str(t_raw.get("id") or "").strip()
        t_name = sanitize_plain_label(str(t_raw.get("name") or "")) or "Imported Theme"
        t_strategy = _resolve_conflict_strategy(req, old_t_id, t_name)
        if _find_matching_user_theme(existing_custom_pre, old_t_id, t_name) is not None and t_strategy == "skip":
            continue
        bgs = (t_raw.get("config") or {}).get("backgrounds") or {}
        if not isinstance(bgs, dict):
            continue
        for slot in THEME_BACKGROUND_SLOTS:
            slot_cfg = bgs.get(slot)
            if not isinstance(slot_cfg, dict):
                continue
            zip_member = _resolve_zip_member(slot_cfg.get("bundled_image", ""), zip_names)
            if not zip_member or zip_member in failed_theme_members:
                continue
            if zip_member not in prep.pre_rendered_theme_by_member:
                try:
                    member_size = int(zf.getinfo(zip_member).file_size or 0)
                    if member_size > max_theme_image_bytes:
                        raise ValueError("Theme background image exceeds 20 MB limit.")
                    raw_member_bytes = zf.read(zip_member)
                    webp_bytes = await asyncio.to_thread(
                        render_webp_bytes,
                        raw_member_bytes,
                        square_crop=False,
                        max_size=2560,
                    )
                    prep.pre_rendered_theme_by_member[zip_member] = webp_bytes
                except Exception as exc:
                    failed_theme_members.add(zip_member)
                    logger.warning(
                        "Skipping invalid theme image '%s' in archive: %s",
                        sanitize_log_value(zip_member),
                        sanitize_log_value(type(exc).__name__),
                    )
                    commit_warnings.append(
                        f"Theme '{t_name}' background image could not be processed; "
                        "using fallback color instead."
                    )
                    continue
            prep.theme_slot_members[(t_idx, slot)] = zip_member


async def prepare_import_media(
    repo: CantinaRepository,
    zf: zipfile.ZipFile,
    req: ImportCommitRequest,
    *,
    user_id: str,
    actor_user: UserProfile | None,
    quota_bytes: int | None,
    eff_images: bool,
    eff_videos: bool,
    personas_data: list[dict[str, Any]],
    worlds_data: list[dict[str, Any]],
    characters_data: list[dict[str, Any]],
    themes_data: list[dict[str, Any]],
    campaign_world_ids: set[str],
    campaign_char_ids: set[str],
    commit_warnings: list[str],
    campaigns_data: list[dict[str, Any]] | None = None,
) -> PreparedImportMedia:
    """Pre-render entity/theme images, stage videos, and enforce entity media quota preflight."""
    prep = PreparedImportMedia()
    zip_names = set(zf.namelist())
    max_video_bytes = int(round(float(settings.max_video_upload_mb) * 1024 * 1024))
    try:
        if eff_images:
            _prerender_entity_media(
                repo,
                zf,
                req,
                prep,
                personas_data=personas_data,
                worlds_data=worlds_data,
                characters_data=characters_data,
                campaign_world_ids=campaign_world_ids,
                campaign_char_ids=campaign_char_ids,
                zip_names=zip_names,
                eff_videos=eff_videos,
                max_video_bytes=max_video_bytes,
                campaigns_data=campaigns_data,
            )

        if quota_bytes is not None and actor_user is not None and prep.total_media_bytes > 0:
            with get_user_media_lock(actor_user.id):
                used_bytes = get_user_media_usage_bytes(repo, actor_user.id)
                if used_bytes + prep.total_media_bytes > quota_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=(
                            f"Import media ({format_mb(prep.total_media_bytes)}) exceeds your remaining "
                            f"media quota ({format_mb(used_bytes)} / {format_mb(quota_bytes)} used)."
                        ),
                    )

        if eff_images and themes_data:
            await _prerender_theme_media(
                repo,
                zf,
                req,
                prep,
                user_id=user_id,
                themes_data=themes_data,
                zip_names=zip_names,
                commit_warnings=commit_warnings,
            )
        return prep
    except BaseException:
        from app.services.video_processor import cleanup_staging_paths

        cleanup_staging_paths(*prep.temp_staging_files)
        raise
