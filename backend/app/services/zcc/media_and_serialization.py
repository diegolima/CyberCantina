"""Media staging, unsupported-field handling, and entity/theme ZCC serializers."""

from __future__ import annotations

import logging
import re
import zipfile
from pathlib import Path
from typing import Any

from app.db.repos.media_assets import extract_asset_id_from_url
from app.db.repository import CantinaRepository
from app.dependencies import (
    safe_resolve_media_path,
    safe_resolve_persona_media_path,
    safe_resolve_public_character_media_path,
    safe_resolve_world_media_path,
)
from app.schemas.character import (
    CANONICAL_CHARACTER_RECORD_KEYS,
    LEGACY_DEPRECATED_CHARACTER_KEYS,
    sanitize_unsupported_fields,
)
from app.schemas.persona import (
    CANONICAL_PERSONA_RECORD_KEYS,
    LEGACY_DEPRECATED_PERSONA_KEYS,
    PersonaRecord,
    canonicalize_persona_legacy_fields,
)
from app.schemas.theme import THEME_BACKGROUND_SLOTS, ThemeRecord
from app.schemas.world import (
    CANONICAL_WORLD_GLOBAL_RULE_KEYS,
    CANONICAL_WORLD_RECORD_KEYS,
    WorldRecord,
)
from app.security.log_sanitize import sanitize_log_value
from app.services.zcc.staging import _resolve_zip_member

logger = logging.getLogger("cybercantina.import_export")


def _extract_character_unsupported_fields(
    char_dict: dict[str, Any],
    *,
    strict: bool = False,
) -> dict[str, Any]:
    """Collect unrecognized future keys and non-duplicate deprecated legacy keys into unsupported_fields."""
    raw_unsupported: dict[str, Any] = {}
    nested_unsupported = char_dict.get("unsupported_fields")
    if isinstance(nested_unsupported, dict):
        for k, v in nested_unsupported.items():
            if isinstance(k, str) and k not in CANONICAL_CHARACTER_RECORD_KEYS:
                raw_unsupported[k] = v

    for k, v in char_dict.items():
        if not isinstance(k, str):
            continue
        if k in CANONICAL_CHARACTER_RECORD_KEYS or k in LEGACY_DEPRECATED_CHARACTER_KEYS:
            continue
        raw_unsupported[k] = v

    bio_norm = char_dict.get("character_bio")
    bio_str = bio_norm.strip() if isinstance(bio_norm, str) else ""
    raw_phys = char_dict.get("physical_appearance")
    if isinstance(raw_phys, str) and raw_phys.strip() and raw_phys.strip() != bio_str:
        raw_unsupported["physical_appearance"] = raw_phys.strip()

    raw_mods = char_dict.get("modifications")
    if isinstance(raw_mods, list):
        clean_mods = [m.strip() for m in raw_mods if isinstance(m, str) and m.strip()]
        if clean_mods:
            raw_unsupported["modifications"] = clean_mods

    return sanitize_unsupported_fields(raw_unsupported, strict=strict)


def _extract_persona_unsupported_fields(
    persona_dict: dict[str, Any],
    *,
    strict: bool = False,
) -> dict[str, Any]:
    """Collect unrecognized future keys and distinct legacy physical_appearance into unsupported_fields."""
    raw_unsupported: dict[str, Any] = {}
    nested_unsupported = persona_dict.get("unsupported_fields")
    if isinstance(nested_unsupported, dict):
        for k, v in nested_unsupported.items():
            if isinstance(k, str) and k not in CANONICAL_PERSONA_RECORD_KEYS:
                raw_unsupported[k] = v

    for k, v in persona_dict.items():
        if not isinstance(k, str):
            continue
        if k in CANONICAL_PERSONA_RECORD_KEYS or k in LEGACY_DEPRECATED_PERSONA_KEYS:
            continue
        raw_unsupported[k] = v

    bio_norm = persona_dict.get("persona_bio")
    bio_str = bio_norm.strip() if isinstance(bio_norm, str) else ""
    raw_phys = persona_dict.get("physical_appearance")
    phys_str = raw_phys.strip() if isinstance(raw_phys, str) else ""
    if phys_str and phys_str != bio_str:
        raw_unsupported["physical_appearance"] = phys_str
    _, merged = canonicalize_persona_legacy_fields(
        persona_bio=bio_str,
        physical_appearance="",
        unsupported_fields=raw_unsupported,
        strict=strict,
    )
    return merged


def _resolve_local_media_disk_path(
    repo: CantinaRepository,
    url: str,
    *,
    entity_scope: str,
    entity_id: str,
    category: str,
    owner_id: str | None = None,
) -> Path | None:
    """Resolve an authorized unified, public, or legacy local media URL to an existing file on disk."""
    aid = extract_asset_id_from_url(url)
    if aid:
        asset = repo.get_media_asset(aid)
        if asset:
            if owner_id is not None:
                asset_owner = asset.get("owner_id")
                if not bool(asset.get("is_public")) and asset_owner not in (None, owner_id):
                    return None
                if not repo.user_can_access_asset(owner_id, aid):
                    return None
            p = repo.resolve_asset_disk_path(asset)
            if p.is_file():
                return p
    if entity_scope == "character":
        pub_m = re.search(
            rf"/api/media/public/(v\d+)/characters/([^/]+)/{category}/([^/?#]+)",
            url or "",
        )
        if pub_m:
            p = safe_resolve_public_character_media_path(
                pub_m.group(1), pub_m.group(2), category, pub_m.group(3), media_dir=repo.media_dir
            )
            if p.is_file():
                return p
        m = re.search(rf"/api/media/characters/([^/]+)/{category}/([^/?#]+)", url or "")
        if m:
            c_id, fname = m.group(1), m.group(2)
            if owner_id is not None and not repo.user_can_access_character(owner_id, c_id):
                if c_id != entity_id and repo.user_can_access_character(owner_id, entity_id):
                    alt = safe_resolve_media_path(entity_id, category, fname, media_dir=repo.media_dir)
                    if alt.is_file():
                        return alt
                return None
            p = safe_resolve_media_path(c_id, category, fname, media_dir=repo.media_dir)
            if not p.is_file() and c_id != entity_id:
                if owner_id is None or repo.user_can_access_character(owner_id, entity_id):
                    alt = safe_resolve_media_path(entity_id, category, fname, media_dir=repo.media_dir)
                    if alt.is_file():
                        p = alt
            if p.is_file():
                return p
    elif entity_scope == "persona":
        m = re.search(rf"/api/media/personas/([^/]+)/{category}/([^/?#]+)", url or "")
        if m:
            p_id, fname = m.group(1), m.group(2)
            if owner_id is not None and not repo.user_can_access_persona_media(
                owner_id, p_id, category, fname
            ):
                if p_id != entity_id and repo.user_can_access_persona_media(
                    owner_id, entity_id, category, fname
                ):
                    alt = safe_resolve_persona_media_path(
                        entity_id, category, fname, media_dir=repo.media_dir
                    )
                    if alt.is_file():
                        return alt
                return None
            p = safe_resolve_persona_media_path(p_id, category, fname, media_dir=repo.media_dir)
            if not p.is_file() and p_id != entity_id:
                if owner_id is None or repo.user_can_access_persona_media(
                    owner_id, entity_id, category, fname
                ):
                    alt = safe_resolve_persona_media_path(
                        entity_id, category, fname, media_dir=repo.media_dir
                    )
                    if alt.is_file():
                        p = alt
            if p.is_file():
                return p
    elif entity_scope == "world":
        m = re.search(r"/api/media/worlds/(images|audio)/([^/?#]+)", url or "")
        if m:
            if owner_id is not None and not repo.user_can_access_world_media(
                owner_id, m.group(1), m.group(2)
            ):
                return None
            p = safe_resolve_world_media_path(m.group(1), m.group(2), media_dir=repo.media_dir)
            if p.is_file():
                return p
    return None


def _stage_entity_image_and_optional_video(
    repo: CantinaRepository,
    *,
    entity_scope: str,
    entity_id: str,
    image_url: str,
    image_category: str,
    item_copy: dict[str, Any] | None,
    media_sources: dict[str, Path],
    include_videos: bool,
    selected_video_ids: set[str] | None,
    owner_id: str | None = None,
) -> str:
    """Stage image (and optionally linked video on item_copy) into media_sources; return relative image ZIP path."""
    scope_dir = (
        "characters"
        if entity_scope == "character"
        else ("personas" if entity_scope == "persona" else "worlds")
    )
    staged_img_url = image_url
    try:
        fpath = _resolve_local_media_disk_path(
            repo,
            image_url,
            entity_scope=entity_scope,
            entity_id=entity_id,
            category=image_category,
            owner_id=owner_id,
        )
        if fpath is not None and fpath.is_file():
            rel_zip_path = f"media/{scope_dir}/{entity_id}/{image_category}/{fpath.name}"
            media_sources[rel_zip_path] = fpath
            staged_img_url = rel_zip_path
    except Exception as exc:
        logger.warning(
            "Failed staging %s %s asset for export: %s",
            entity_scope,
            image_category,
            sanitize_log_value(exc),
        )

    if item_copy is not None:
        vid_id = str(item_copy.get("video_asset_id") or "").strip()
        vid_url = str(item_copy.get("video_url") or "").strip()
        should_stage_vid = (
            include_videos
            and bool(vid_url)
            and (selected_video_ids is None or (vid_id and vid_id in selected_video_ids))
        )
        staged_vid_path: str | None = None
        if should_stage_vid:
            try:
                vfpath = _resolve_local_media_disk_path(
                    repo,
                    vid_url,
                    entity_scope=entity_scope,
                    entity_id=entity_id,
                    category="videos",
                    owner_id=owner_id,
                )
                if vfpath is not None and vfpath.is_file():
                    rel_vid_zip = f"media/{scope_dir}/{entity_id}/videos/{vfpath.name}"
                    media_sources[rel_vid_zip] = vfpath
                    staged_vid_path = rel_vid_zip
            except Exception as exc:
                logger.warning(
                    "Failed staging %s video asset for export: %s",
                    entity_scope,
                    sanitize_log_value(exc),
                )
        if staged_vid_path:
            item_copy["video_url"] = staged_vid_path
        else:
            item_copy.pop("video_url", None)
            item_copy.pop("video_mime_type", None)
        item_copy.pop("video_asset_id", None)
        item_copy.pop("video_byte_size", None)
    return staged_img_url


def _serialize_character_for_zcc(
    repo: CantinaRepository,
    char: Any,
    *,
    exported_world_ids: set[str],
    media_sources: dict[str, Path],
    include_videos: bool,
    video_filter: set[str] | None,
    owner_id: str,
) -> dict[str, Any]:
    char_data = char.model_dump()
    char_data.pop("unsupported_fields", None)
    char_data.pop("seed_update", None)
    bio_norm = (char.character_bio or "").strip()
    phys_norm = str(char_data.get("physical_appearance") or "").strip()
    if not phys_norm or phys_norm == bio_norm:
        char_data.pop("physical_appearance", None)
    if not char_data.get("modifications"):
        char_data.pop("modifications", None)

    for ext_k, ext_v in (char.unsupported_fields or {}).items():
        if ext_k in CANONICAL_CHARACTER_RECORD_KEYS:
            continue
        if ext_k == "physical_appearance" and (
            not isinstance(ext_v, str) or not ext_v.strip() or ext_v.strip() == bio_norm
        ):
            continue
        if ext_k == "modifications" and (not isinstance(ext_v, list) or len(ext_v) == 0):
            continue
        char_data[ext_k] = ext_v

    if char.character_scope != "campaign_persona" and char.world_id not in exported_world_ids:
        char_data["world_id"] = None
        char_data["default_starting_location_id"] = None
        char_data["default_routine"] = None
        for it in char_data.get("equipped", []):
            if it.get("lore_id"):
                it["lore_id"] = None
            if it.get("unlocks_links"):
                it["unlocks_links"] = []
        for it in char_data.get("inventory", []):
            if it.get("lore_id"):
                it["lore_id"] = None
            if it.get("unlocks_links"):
                it["unlocks_links"] = []

    char_data["portraits"] = {
        emotion: _stage_entity_image_and_optional_video(
            repo,
            entity_scope="character",
            entity_id=char.id,
            image_url=url,
            image_category="portraits",
            item_copy=None,
            media_sources=media_sources,
            include_videos=False,
            selected_video_ids=None,
            owner_id=owner_id,
        )
        for emotion, url in char.portraits.items()
    }

    rewritten_gallery: list[dict[str, Any]] = []
    for g_item in char_data.get("gallery", []):
        item_copy = dict(g_item)
        item_copy["url"] = _stage_entity_image_and_optional_video(
            repo,
            entity_scope="character",
            entity_id=char.id,
            image_url=str(g_item.get("url") or ""),
            image_category="gallery",
            item_copy=item_copy,
            media_sources=media_sources,
            include_videos=include_videos,
            selected_video_ids=video_filter,
            owner_id=owner_id,
        )
        rewritten_gallery.append(item_copy)
    char_data["gallery"] = rewritten_gallery
    return char_data


def _serialize_persona_for_zcc(
    persona: PersonaRecord,
    *,
    repo: CantinaRepository | None = None,
    media_sources: dict[str, Path] | None = None,
    include_videos: bool = False,
    selected_video_ids: set[str] | None = None,
    owner_id: str | None = None,
) -> dict[str, Any]:
    """Serialize a PersonaRecord for .zcc export with top-level unsupported_fields re-emission."""
    persona_data = persona.model_dump()
    persona_data.pop("unsupported_fields", None)
    bio_norm = (persona.persona_bio or "").strip()
    phys_norm = str(persona_data.get("physical_appearance") or "").strip()
    if not phys_norm or phys_norm == bio_norm:
        persona_data.pop("physical_appearance", None)
    if repo is not None and media_sources is not None:
        if persona.portrait_url:
            persona_data["portrait_url"] = _stage_entity_image_and_optional_video(
                repo,
                entity_scope="persona",
                entity_id=persona.id,
                image_url=persona.portrait_url,
                image_category="portraits",
                item_copy=None,
                media_sources=media_sources,
                include_videos=False,
                selected_video_ids=None,
                owner_id=owner_id,
            )
        rewritten_gallery: list[dict[str, Any]] = []
        for g_item in persona_data.get("gallery", []):
            item_copy = dict(g_item)
            item_copy["url"] = _stage_entity_image_and_optional_video(
                repo,
                entity_scope="persona",
                entity_id=persona.id,
                image_url=str(g_item.get("url") or ""),
                image_category="gallery",
                item_copy=item_copy,
                media_sources=media_sources,
                include_videos=include_videos,
                selected_video_ids=selected_video_ids,
                owner_id=owner_id,
            )
            rewritten_gallery.append(item_copy)
        persona_data["gallery"] = rewritten_gallery
    for ext_k, ext_v in (persona.unsupported_fields or {}).items():
        if ext_k in CANONICAL_PERSONA_RECORD_KEYS:
            continue
        if ext_k == "physical_appearance" and (
            not isinstance(ext_v, str) or not ext_v.strip() or ext_v.strip() == bio_norm
        ):
            continue
        persona_data[ext_k] = ext_v
    return persona_data


def _serialize_world_for_zcc(
    world: WorldRecord,
    *,
    repo: CantinaRepository | None = None,
    media_sources: dict[str, Path] | None = None,
    include_media: bool = True,
    include_videos: bool = False,
    selected_video_ids: set[str] | None = None,
    owner_id: str | None = None,
) -> dict[str, Any]:
    """Serialize a WorldRecord for .zcc export, restoring extension keys and optionally staging media."""
    world_data = world.model_dump()
    world_data.pop("unsupported_fields", None)
    world_data.pop("seed_update", None)
    world_data.pop("bundled_cast_count", None)
    if include_media and repo is not None and media_sources is not None:
        staged_media: list[dict[str, Any]] = []
        for m_item in world_data.get("media") or []:
            item_copy = dict(m_item)
            cat_dir = "audio" if item_copy.get("media_type") == "audio" else "images"
            item_copy["url"] = _stage_entity_image_and_optional_video(
                repo,
                entity_scope="world",
                entity_id=world.id,
                image_url=str(item_copy.get("url") or ""),
                image_category=cat_dir,
                item_copy=item_copy,
                media_sources=media_sources,
                include_videos=include_videos,
                selected_video_ids=selected_video_ids,
                owner_id=owner_id,
            )
            staged_media.append(item_copy)
        world_data["media"] = staged_media
    elif not include_media:
        world_data["media"] = []
        for coll_key in ("containers", "locations"):
            for entry in world_data.get(coll_key) or []:
                if isinstance(entry, dict):
                    entry["image_media_id"] = None
                    entry["image_url"] = None
                    entry["image_label"] = None
                    entry.pop("video_url", None)
                    entry.pop("video_mime_type", None)
    elif not include_videos:
        for coll_key in ("containers", "locations"):
            for entry in world_data.get(coll_key) or []:
                if isinstance(entry, dict):
                    entry.pop("video_url", None)
                    entry.pop("video_mime_type", None)
    rules_dict = world_data.get("global_rules")
    if not isinstance(rules_dict, dict):
        rules_dict = {}
        world_data["global_rules"] = rules_dict
    for ext_k, ext_v in (world.unsupported_fields or {}).items():
        if ext_k.startswith("global_rules."):
            sub_k = ext_k[len("global_rules.") :]
            if sub_k and sub_k not in CANONICAL_WORLD_GLOBAL_RULE_KEYS:
                rules_dict[sub_k] = ext_v
        elif ext_k not in CANONICAL_WORLD_RECORD_KEYS:
            world_data[ext_k] = ext_v
    return world_data


def _format_unsupported_fields_warning(
    entity_label: str,
    entity_name: str,
    keys_list: list[str],
) -> str:
    """Format a non-blocking import inspect warning for unsupported/deprecated fields."""
    preview = ", ".join(keys_list[:5])
    suffix = f" (+{len(keys_list) - 5} more)" if len(keys_list) > 5 else ""
    return (
        f"{entity_label} '{entity_name}' contains unsupported or deprecated fields ({preview}{suffix}). "
        "They will be preserved read-only under the Unsupported tab and excluded from AI roleplay context."
    )


def _find_matching_user_theme(
    existing_custom: list[ThemeRecord],
    incoming_id: str,
    incoming_name: str,
) -> ThemeRecord | None:
    """Match an incoming theme against user custom themes (ID first, then case-insensitive name)."""
    if incoming_id:
        by_id = next((t for t in existing_custom if t.id == incoming_id), None)
        if by_id is not None:
            return by_id
    clean_lower = incoming_name.strip().lower()
    if clean_lower:
        return next((t for t in existing_custom if t.name.strip().lower() == clean_lower), None)
    return None


def _serialize_theme_for_zcc(
    theme: ThemeRecord,
    *,
    repo: CantinaRepository,
    owner_id: str,
    media_sources: dict[str, Path],
    include_media: bool = True,
) -> dict[str, Any]:
    """Serialize a UI theme for .zcc export, bundling theme background images under media/themes/."""
    theme_data = theme.model_dump()
    cfg = theme_data.get("config") or {}
    bgs = cfg.get("backgrounds") or {}
    for slot in THEME_BACKGROUND_SLOTS:
        slot_cfg = bgs.get(slot)
        if not isinstance(slot_cfg, dict):
            continue
        aid = slot_cfg.get("image_asset_id")
        slot_cfg["image_url"] = None
        slot_cfg["image_asset_id"] = None
        if include_media and isinstance(aid, str) and aid.strip():
            asset = repo.get_media_asset(aid.strip())
            if (
                asset is not None
                and asset.get("entity_scope") == "theme"
                and asset.get("owner_id") == owner_id
            ):
                try:
                    disk_path = repo.resolve_asset_disk_path(asset)
                except Exception:
                    disk_path = None
                if disk_path is not None and disk_path.is_file():
                    rel_path = f"media/themes/{aid.strip()}.webp"
                    media_sources[rel_path] = disk_path
                    slot_cfg["bundled_image"] = rel_path
    return theme_data


def _count_zcc_media(
    zf: zipfile.ZipFile,
    characters_raw: list[dict[str, Any]],
    worlds_raw: list[dict[str, Any]],
    personas_raw: list[dict[str, Any]],
    themes_raw: list[dict[str, Any]] | None = None,
    campaigns_raw: list[dict[str, Any]] | None = None,
) -> tuple[int, int, int, int]:
    """Count unique image and video entries referenced in a .zcc archive and sum uncompressed sizes."""
    zip_names = set(zf.namelist())
    image_members: set[str] = set()
    video_members: set[str] = set()

    for w in worlds_raw:
        if not isinstance(w, dict):
            continue
        for m in w.get("media") or []:
            if isinstance(m, dict):
                im = _resolve_zip_member(m.get("url", ""), zip_names)
                if im:
                    image_members.add(im)
                vm = _resolve_zip_member(m.get("video_url", ""), zip_names)
                if vm:
                    video_members.add(vm)

    for p in personas_raw:
        if not isinstance(p, dict):
            continue
        pm = _resolve_zip_member(p.get("portrait_url", ""), zip_names)
        if pm:
            image_members.add(pm)
        for g in p.get("gallery") or []:
            if isinstance(g, dict):
                gm = _resolve_zip_member(g.get("url", ""), zip_names)
                if gm:
                    image_members.add(gm)
                vm = _resolve_zip_member(g.get("video_url", ""), zip_names)
                if vm:
                    video_members.add(vm)

    for c in characters_raw:
        if not isinstance(c, dict):
            continue
        for rel in (c.get("portraits") or {}).values():
            pm = _resolve_zip_member(rel, zip_names)
            if pm:
                image_members.add(pm)
        for g in c.get("gallery") or []:
            if isinstance(g, dict):
                gm = _resolve_zip_member(g.get("url", ""), zip_names)
                if gm:
                    image_members.add(gm)
                vm = _resolve_zip_member(g.get("video_url", ""), zip_names)
                if vm:
                    video_members.add(vm)

    for camp in campaigns_raw or []:
        if not isinstance(camp, dict):
            continue
        cp = camp.get("campaign_persona_character")
        if not isinstance(cp, dict):
            continue
        for rel in (cp.get("portraits") or {}).values():
            pm = _resolve_zip_member(rel, zip_names)
            if pm:
                image_members.add(pm)
        for g in cp.get("gallery") or []:
            if isinstance(g, dict):
                gm = _resolve_zip_member(g.get("url", ""), zip_names)
                if gm:
                    image_members.add(gm)
                vm = _resolve_zip_member(g.get("video_url", ""), zip_names)
                if vm:
                    video_members.add(vm)

    for t in themes_raw or []:
        if not isinstance(t, dict):
            continue
        bgs = (t.get("config") or {}).get("backgrounds") or {}
        if isinstance(bgs, dict):
            for slot in THEME_BACKGROUND_SLOTS:
                slot_cfg = bgs.get(slot)
                if isinstance(slot_cfg, dict):
                    tm = _resolve_zip_member(slot_cfg.get("bundled_image", ""), zip_names)
                    if tm:
                        image_members.add(tm)

    def _sum_members(members: set[str]) -> int:
        tot = 0
        for name in members:
            try:
                tot += int(zf.getinfo(name).file_size or 0)
            except KeyError:
                pass
        return tot

    return len(image_members), _sum_members(image_members), len(video_members), _sum_members(video_members)
