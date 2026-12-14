"""Archive (.zcc) bundle assembly and encryption export helpers."""

from __future__ import annotations

import json
import uuid
import zipfile
from pathlib import Path
from typing import Any, Literal

from app.db.repository import CantinaRepository, utc_now_iso
from app.schemas.character import CANONICAL_CHARACTER_RECORD_KEYS
from app.schemas.import_export import ZccManifest, ZccManifestContents
from app.schemas.persona import PersonaRecord
from app.schemas.theme import ThemeRecord
from app.schemas.world import WorldRecord
from app.security.media_path import safe_resolve_staging_file_path
from app.security.zcc_crypto import encrypt_file_to_zcc_enc
from app.services import zcc_campaign_io
from app.services.video_processor import cleanup_staging_paths
from app.services.zcc.media_and_serialization import (
    _serialize_persona_for_zcc,
    _serialize_theme_for_zcc,
    _serialize_world_for_zcc,
    _stage_entity_image_and_optional_video,
)
from app.services.zcc.world_cast_io import collect_world_bundled_cast_ids_for_worlds


def _load_export_entities(
    repo: CantinaRepository,
    *,
    world_ids: list[str],
    persona_ids: list[str],
    theme_ids: list[str] | None,
    owner_id: str,
    base_only_worlds: bool,
) -> tuple[list[WorldRecord], list[PersonaRecord], list[ThemeRecord]]:
    worlds: list[WorldRecord] = []
    for wid in world_ids:
        try:
            worlds.append(repo.get_world(wid, base_only=base_only_worlds, owner_id=owner_id))
        except KeyError:
            continue

    personas: list[PersonaRecord] = []
    for pid in persona_ids:
        try:
            p = repo.get_persona(pid, owner_id=owner_id)
            if p:
                personas.append(p)
        except Exception:
            continue

    themes: list[ThemeRecord] = []
    for tid in theme_ids or []:
        try:
            themes.append(repo.get_user_theme(owner_id, tid))
        except KeyError:
            continue
    return worlds, personas, themes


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

    if char.world_id not in exported_world_ids:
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


def _write_zcc_zip_and_maybe_encrypt(
    *,
    repo: CantinaRepository,
    manifest: ZccManifest,
    exported_characters_json: list[dict[str, Any]],
    exported_worlds_json: list[dict[str, Any]],
    exported_personas_json: list[dict[str, Any]],
    exported_themes_json: list[dict[str, Any]],
    exported_campaigns_json: list[dict[str, Any]],
    media_sources: dict[str, Path],
    password: str | None,
) -> Path:
    out_path = safe_resolve_staging_file_path(repo.media_dir, f"export_{uuid.uuid4().hex}.zcc")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", manifest.model_dump_json(indent=2))
            for fname, data in (
                ("characters.json", exported_characters_json),
                ("worlds.json", exported_worlds_json),
                ("personas.json", exported_personas_json),
                ("themes.json", exported_themes_json),
                ("campaigns.json", exported_campaigns_json),
            ):
                if data:
                    zf.writestr(fname, json.dumps(data, indent=2, ensure_ascii=False))
            for rel_path, disk_path in media_sources.items():
                if disk_path.is_file():
                    zf.write(disk_path, arcname=rel_path, compress_type=zipfile.ZIP_STORED)

        if password:
            enc_path = safe_resolve_staging_file_path(
                repo.media_dir, f"export_{uuid.uuid4().hex}.zcc"
            )
            try:
                encrypt_file_to_zcc_enc(out_path, enc_path, password)
            finally:
                cleanup_staging_paths(out_path)
            return enc_path
        return out_path
    except Exception:
        cleanup_staging_paths(out_path)
        raise


def build_zcc_export_to_file(
    repo: CantinaRepository,
    character_ids: list[str],
    world_ids: list[str],
    persona_ids: list[str],
    owner_id: str,
    description: str = "",
    include_world_media: bool = True,
    include_videos: bool = False,
    selected_video_ids: list[str] | None = None,
    campaigns_json: list[dict[str, Any]] | None = None,
    base_only_worlds: bool = False,
    password: str | None = None,
    theme_ids: list[str] | None = None,
    include_theme_media: bool = True,
) -> Path:
    """Stream selected characters, worlds, personas, themes, optional campaigns, and media into a .zcc file."""
    video_filter = set(selected_video_ids) if selected_video_ids is not None else None
    worlds, personas, themes = _load_export_entities(
        repo,
        world_ids=world_ids,
        persona_ids=persona_ids,
        theme_ids=theme_ids,
        owner_id=owner_id,
        base_only_worlds=base_only_worlds,
    )
    exported_world_ids = {w.id for w in worlds}
    bundled_extra_ids = collect_world_bundled_cast_ids_for_worlds(
        repo,
        exported_world_ids=exported_world_ids,
        already_included_ids=set(character_ids),
        owner_id=owner_id,
    )
    all_export_character_ids = [*dict.fromkeys([*character_ids, *bundled_extra_ids])]
    media_sources: dict[str, Path] = {}
    exported_characters_json: list[dict[str, Any]] = []
    for cid in all_export_character_ids:
        try:
            char = repo.get_character(cid, owner_id=owner_id)
        except KeyError:
            continue
        exported_characters_json.append(
            _serialize_character_for_zcc(
                repo,
                char,
                exported_world_ids=exported_world_ids,
                media_sources=media_sources,
                include_videos=include_videos,
                video_filter=video_filter,
                owner_id=owner_id,
            )
        )

    exported_worlds_json = [
        _serialize_world_for_zcc(
            w,
            repo=repo,
            media_sources=media_sources,
            include_media=include_world_media,
            include_videos=include_videos,
            selected_video_ids=video_filter,
            owner_id=owner_id,
        )
        for w in worlds
    ]
    exported_personas_json = [
        _serialize_persona_for_zcc(
            p,
            repo=repo,
            media_sources=media_sources,
            include_videos=include_videos,
            selected_video_ids=video_filter,
            owner_id=owner_id,
        )
        for p in personas
    ]
    exported_themes_json = [
        _serialize_theme_for_zcc(
            t,
            repo=repo,
            owner_id=owner_id,
            media_sources=media_sources,
            include_media=include_theme_media,
        )
        for t in themes
    ]

    exported_campaigns_json = list(campaigns_json or [])
    videos_count = sum(1 for p in media_sources if "/videos/" in p)
    images_count = len(media_sources) - videos_count
    manifest = ZccManifest(
        format_version=2 if exported_campaigns_json else 1,
        generator="CyberCantina",
        generator_version="0.30.0" if exported_campaigns_json else "0.5.0",
        exported_at=utc_now_iso(),
        description=description or f"CyberCantina bundle exported by {owner_id}",
        contents=ZccManifestContents(
            characters_count=len(exported_characters_json),
            worlds_count=len(exported_worlds_json),
            personas_count=len(exported_personas_json),
            campaigns_count=len(exported_campaigns_json),
            themes_count=len(exported_themes_json),
            media_files_count=len(media_sources),
            images_count=images_count,
            videos_count=videos_count,
        ),
        dependencies={"worlds": list(exported_world_ids)},
    )
    return _write_zcc_zip_and_maybe_encrypt(
        repo=repo,
        manifest=manifest,
        exported_characters_json=exported_characters_json,
        exported_worlds_json=exported_worlds_json,
        exported_personas_json=exported_personas_json,
        exported_themes_json=exported_themes_json,
        exported_campaigns_json=exported_campaigns_json,
        media_sources=media_sources,
        password=password,
    )


def build_campaign_zcc_export_to_file(
    repo: CantinaRepository,
    campaign_id: str,
    owner_id: str,
    *,
    timeline_scope: Literal["full", "active"] = "full",
    strip_bookmark_comments: bool = False,
    include_world_media: bool = True,
    include_videos: bool = False,
    include_gm_chat: bool = False,
    selected_video_ids: list[str] | None = None,
    password: str | None = None,
) -> tuple[Path, str]:
    """Export a running campaign (and its base world, characters, persona, and state) into a .zcc v2 file."""
    extracted = zcc_campaign_io.extract_campaign_export_bundle(
        repo=repo,
        campaign_id=campaign_id,
        owner_id=owner_id,
        timeline_scope=timeline_scope,
        strip_bookmark_comments=strip_bookmark_comments,
        include_gm_chat=include_gm_chat,
    )
    camp_name = str(extracted.campaign_payload.get("name") or "campaign")
    out_path = build_zcc_export_to_file(
        repo=repo,
        character_ids=extracted.character_ids,
        world_ids=[extracted.world_id],
        persona_ids=[extracted.persona_id] if extracted.persona_id else [],
        owner_id=owner_id,
        description=f"Campaign export ({timeline_scope} timeline): {camp_name}",
        include_world_media=include_world_media,
        include_videos=include_videos,
        selected_video_ids=selected_video_ids,
        campaigns_json=[extracted.campaign_payload],
        base_only_worlds=True,
        password=password,
    )
    return out_path, camp_name


def build_zcc_export(
    repo: CantinaRepository,
    character_ids: list[str],
    world_ids: list[str],
    persona_ids: list[str],
    owner_id: str,
    description: str = "",
    include_world_media: bool = True,
    include_videos: bool = False,
    selected_video_ids: list[str] | None = None,
    password: str | None = None,
) -> bytes:
    """Bundle selected characters, worlds, personas, and media into .zcc bytes (for tests and callers)."""
    tmp_path = build_zcc_export_to_file(
        repo=repo,
        character_ids=character_ids,
        world_ids=world_ids,
        persona_ids=persona_ids,
        owner_id=owner_id,
        description=description,
        include_world_media=include_world_media,
        include_videos=include_videos,
        selected_video_ids=selected_video_ids,
        password=password,
    )
    try:
        return tmp_path.read_bytes()
    finally:
        cleanup_staging_paths(tmp_path)
