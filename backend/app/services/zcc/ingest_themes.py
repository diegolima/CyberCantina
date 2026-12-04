"""Locked UI theme ingestion with quota budgeting, asset refcounting, and fallback colors."""

from __future__ import annotations

import logging
import uuid
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from app.db.repository import CantinaRepository
from app.dependencies import (
    get_user_media_lock,
    get_user_media_usage_bytes,
    safe_resolve_asset_path,
)
from app.schemas.auth import UserProfile
from app.schemas.import_export import ImportCommitRequest
from app.schemas.theme import (
    MAX_CUSTOM_THEMES_PER_USER,
    THEME_BACKGROUND_SLOTS,
    ThemeConfig,
    ThemeRecord,
    sanitize_plain_label,
)
from app.security.log_sanitize import sanitize_log_value
from app.services.zcc.ingest_media_prep import PreparedImportMedia, _resolve_conflict_strategy
from app.services.zcc.media_and_serialization import _find_matching_user_theme

logger = logging.getLogger("cybercantina.import_export")


def _plan_themes_and_enforce_quota(
    repo: CantinaRepository,
    req: ImportCommitRequest,
    prep: PreparedImportMedia,
    *,
    user_id: str,
    actor_user: UserProfile | None,
    quota_bytes: int | None,
    themes_data: list[dict[str, Any]],
    t_skipped: list[str],
    t_warnings: list[str],
) -> list[tuple[int, dict[str, Any], str, str, str, str]]:
    existing_custom = [t for t in repo.list_user_themes(user_id) if not t.is_builtin]
    planned: list[tuple[int, dict[str, Any], str, str, str, str]] = []
    active_members: set[str] = set()
    overwritten_themes: dict[str, ThemeRecord] = {}

    for t_idx, t_raw in enumerate(themes_data):
        if not isinstance(t_raw, dict):
            continue
        old_t_id = str(t_raw.get("id") or "").strip()
        t_name = sanitize_plain_label(str(t_raw.get("name") or "")) or "Imported Theme"
        t_desc = sanitize_plain_label(str(t_raw.get("description") or ""))
        strategy = _resolve_conflict_strategy(req, old_t_id, t_name)
        existing_match = _find_matching_user_theme(existing_custom, old_t_id, t_name)
        if existing_match is not None and strategy == "skip":
            t_skipped.append(f"Theme: {t_name}")
            continue
        if existing_match is not None and strategy == "overwrite":
            overwritten_themes[existing_match.id] = existing_match
        for slot in THEME_BACKGROUND_SLOTS:
            zm = prep.theme_slot_members.get((t_idx, slot))
            if zm and zm in prep.pre_rendered_theme_by_member:
                active_members.add(zm)
        planned.append((t_idx, t_raw, old_t_id, t_name, t_desc, strategy))

    theme_media_bytes = sum(
        len(prep.pre_rendered_theme_by_member[zm])
        for zm in active_members
        if zm in prep.pre_rendered_theme_by_member
    )
    if quota_bytes is not None and actor_user is not None and theme_media_bytes > 0:
        used_bytes = get_user_media_usage_bytes(repo, actor_user.id)
        external_refs: set[str] = set()
        for other_theme in existing_custom:
            if other_theme.id in overwritten_themes:
                continue
            for slot in THEME_BACKGROUND_SLOTS:
                aid = getattr(other_theme.config.backgrounds, slot).image_asset_id
                if aid:
                    external_refs.add(aid)
        overwrite_candidate_ids: set[str] = set()
        for ow_theme in overwritten_themes.values():
            for slot in THEME_BACKGROUND_SLOTS:
                aid = getattr(ow_theme.config.backgrounds, slot).image_asset_id
                if aid and aid not in external_refs:
                    overwrite_candidate_ids.add(aid)
        overwrite_freed_bytes = 0
        for aid in overwrite_candidate_ids:
            row = repo.get_media_asset(aid)
            if row is not None:
                try:
                    fp = repo.resolve_asset_disk_path(row)
                    overwrite_freed_bytes += (
                        fp.stat().st_size if fp.is_file() else int(row.get("byte_size") or 0)
                    )
                except Exception:
                    overwrite_freed_bytes += int(row.get("byte_size") or 0)

        available_headroom = quota_bytes - used_bytes + overwrite_freed_bytes
        if theme_media_bytes > available_headroom:
            prep.pre_rendered_theme_by_member.clear()
            t_warnings.append(
                "Theme background images exceed your remaining media quota; "
                "themes were imported using their fallback colors."
            )
    return planned


def _ingest_single_theme(
    repo: CantinaRepository,
    req: ImportCommitRequest,
    prep: PreparedImportMedia,
    *,
    user_id: str,
    t_idx: int,
    t_raw: dict[str, Any],
    old_t_id: str,
    t_name: str,
    t_desc: str,
    strategy: str,
    member_to_asset: dict[str, tuple[str, Path]],
    t_imported: list[str],
    t_errors: list[str],
) -> str | None:
    newly_created_assets: list[tuple[str, str, Path]] = []
    try:
        cfg = ThemeConfig.model_validate(t_raw.get("config") or {})
        for slot in THEME_BACKGROUND_SLOTS:
            slot_cfg = getattr(cfg.backgrounds, slot)
            slot_cfg.image_asset_id = None
            slot_cfg.image_url = None
            zm = prep.theme_slot_members.get((t_idx, slot))
            pre_bytes = prep.pre_rendered_theme_by_member.get(zm) if zm else None
            if zm and pre_bytes is not None:
                if zm in member_to_asset:
                    aid, _t_path = member_to_asset[zm]
                    slot_cfg.image_asset_id = aid
                else:
                    aid = f"tbg_{uuid.uuid4().hex[:10]}"
                    fname = f"{aid}.webp"
                    t_path = safe_resolve_asset_path("images", fname, media_dir=repo.media_dir)
                    t_path.parent.mkdir(parents=True, exist_ok=True)
                    t_path.write_bytes(pre_bytes)
                    repo.register_media_asset(
                        asset_id=aid,
                        owner_id=user_id,
                        entity_scope="theme",
                        media_type="image",
                        role="theme_bg",
                        filename=fname,
                        mime_type="image/webp",
                        byte_size=len(pre_bytes),
                    )
                    member_to_asset[zm] = (aid, t_path)
                    newly_created_assets.append((zm, aid, t_path))
                    slot_cfg.image_asset_id = aid

        current_custom = [t for t in repo.list_user_themes(user_id) if not t.is_builtin]
        existing_match = _find_matching_user_theme(current_custom, old_t_id, t_name)
        if strategy == "overwrite" and existing_match is not None:
            saved_theme = repo.update_user_theme(
                user_id,
                existing_match.id,
                name=t_name[:60],
                description=t_desc[:200],
                config=cfg,
                allow_asset_replace=True,
            )
        else:
            final_t_name = t_name
            if existing_match is not None:
                existing_names = {t.name.strip().lower() for t in current_custom}
                candidate = f"{t_name[:49]} (Imported)"
                suffix_num = 2
                while candidate.strip().lower() in existing_names:
                    candidate = f"{t_name[:45]} (Imported {suffix_num})"
                    suffix_num += 1
                final_t_name = candidate
            saved_theme = repo.create_user_theme(
                user_id,
                name=final_t_name[:60],
                description=t_desc[:200],
                config=cfg,
                activate=False,
            )

        t_imported.append(saved_theme.id)
        if req.activate_theme_id and req.activate_theme_id in (old_t_id, saved_theme.id, t_name):
            repo.set_active_theme_id(user_id, saved_theme.id)
            return saved_theme.id
        return None
    except Exception as exc:
        for zm_key, aid, tf in newly_created_assets:
            if repo.count_theme_asset_references(user_id, aid) == 0:
                repo.delete_media_asset(aid)
                tf.unlink(missing_ok=True)
                member_to_asset.pop(zm_key, None)
        logger.warning(
            "Failed importing theme '%s': %s",
            sanitize_log_value(t_name),
            sanitize_log_value(type(exc).__name__),
        )
        t_errors.append(
            f"Theme '{t_name}': failed to import (custom theme limit may be reached: max {MAX_CUSTOM_THEMES_PER_USER})."
        )
        return None


def ingest_themes_locked(
    repo: CantinaRepository,
    req: ImportCommitRequest,
    prep: PreparedImportMedia,
    *,
    user_id: str,
    actor_user: UserProfile | None,
    quota_bytes: int | None,
    themes_data: list[dict[str, Any]],
) -> tuple[list[str], str | None, list[str], list[str], list[str]]:
    """Ingest UI themes under the per-user media lock with quota headroom and rollback."""
    t_imported: list[str] = []
    t_activated: str | None = None
    t_skipped: list[str] = []
    t_errors: list[str] = []
    t_warnings: list[str] = []
    lock_cm = get_user_media_lock(actor_user.id) if actor_user is not None else nullcontext()
    with lock_cm:
        planned = _plan_themes_and_enforce_quota(
            repo,
            req,
            prep,
            user_id=user_id,
            actor_user=actor_user,
            quota_bytes=quota_bytes,
            themes_data=themes_data,
            t_skipped=t_skipped,
            t_warnings=t_warnings,
        )
        member_to_asset: dict[str, tuple[str, Path]] = {}
        for t_idx, t_raw, old_t_id, t_name, t_desc, strategy in planned:
            activated_id = _ingest_single_theme(
                repo,
                req,
                prep,
                user_id=user_id,
                t_idx=t_idx,
                t_raw=t_raw,
                old_t_id=old_t_id,
                t_name=t_name,
                t_desc=t_desc,
                strategy=strategy,
                member_to_asset=member_to_asset,
                t_imported=t_imported,
                t_errors=t_errors,
            )
            if activated_id is not None:
                t_activated = activated_id
    return t_imported, t_activated, t_skipped, t_errors, t_warnings
