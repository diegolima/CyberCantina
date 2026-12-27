"""Persona and character ingestion (conflict handling, CoW fields, and media commits)."""

from __future__ import annotations

import logging
import os
import sqlite3
import uuid
import zipfile
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.db.repos.base import _sanitize_world_character_starting_location_id
from app.db.repos.character_routine_helpers import (
    remap_and_prune_character_default_routine,
    parse_character_default_routine_json,
)
from app.db.repos.media_assets import build_asset_url
from app.db.repository import CantinaRepository, utc_now_iso
from app.dependencies import (
    enforce_quota_and_commit_staged_files,
    enforce_quota_and_write_webp,
    render_webp_bytes,
    safe_resolve_asset_path,
)
from app.schemas.auth import UserProfile
from app.schemas.character import VALID_EMOTIONS, CharacterWizardDraft, GalleryImage
from app.schemas.import_export import ImportCommitRequest
from app.schemas.persona import PersonaCreatePayload
from app.security.log_sanitize import sanitize_log_value
from app.services.zcc.campaign_remap_core import _remap_link_overrides_list
from app.services.zcc.ingest_media_prep import PreparedImportMedia, _resolve_conflict_strategy
from app.services.zcc.media_and_serialization import (
    _extract_character_unsupported_fields,
    _extract_persona_unsupported_fields,
)
from app.services.zcc.staging import _resolve_zip_member, read_zip_member_bounded

logger = logging.getLogger("cybercantina.import_export")


def _write_portrait_asset(
    repo: CantinaRepository,
    zf: zipfile.ZipFile,
    *,
    user_id: str,
    actor_user: UserProfile | None,
    entity_scope: str,
    zip_member: str,
    pre_bytes: bytes | None,
    written_files: list[Path],
    registered_asset_ids: list[str],
    budget_remaining: list[int] | None = None,
    conn: sqlite3.Connection | None = None,
) -> str:
    p_asset_id = f"por_{uuid.uuid4().hex[:10]}"
    filename = f"{p_asset_id}.webp"
    target_path = safe_resolve_asset_path("images", filename, media_dir=repo.media_dir)
    if pre_bytes is not None:
        webp_bytes = pre_bytes
    else:
        raw = read_zip_member_bounded(zf, zip_member, max_bytes=20 * 1024 * 1024, budget_remaining=budget_remaining)
        webp_bytes = render_webp_bytes(raw, square_crop=True, max_size=512)

    def _register() -> None:
        repo.register_media_asset(
            asset_id=p_asset_id, owner_id=user_id, entity_scope=entity_scope, media_type="image",
            role="portrait", filename=filename, mime_type="image/webp", byte_size=len(webp_bytes), conn=conn,
        )
        registered_asset_ids.append(p_asset_id)

    if actor_user is not None:
        enforce_quota_and_write_webp(repo, actor_user, webp_bytes, target_path, register_fn=_register)
    else:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(webp_bytes)
        _register()
    written_files.append(target_path)
    return build_asset_url(p_asset_id)


def _write_gallery_asset_and_video(
    repo: CantinaRepository,
    zf: zipfile.ZipFile,
    *,
    user_id: str,
    actor_user: UserProfile | None,
    entity_scope: str,
    entity_idx: int,
    g_idx: int,
    g_item: dict[str, Any],
    zip_member: str,
    prep: PreparedImportMedia,
    pre_map: dict[tuple[int, str, str], bytes],
    written_files: list[Path],
    registered_asset_ids: list[str],
    conn: sqlite3.Connection | None = None,
) -> GalleryImage:
    g_id = f"img_{uuid.uuid4().hex[:10]}"
    filename = f"{g_id}.webp"
    target_path = safe_resolve_asset_path("images", filename, media_dir=repo.media_dir)
    pre = pre_map.get((entity_idx, "gallery", str(g_idx)))
    if pre is not None:
        webp_bytes = pre
    else:
        raw = read_zip_member_bounded(zf, zip_member, max_bytes=20 * 1024 * 1024, budget_remaining=prep.archive_budget_remaining)
        webp_bytes = render_webp_bytes(raw, square_crop=False, max_size=1920)
    caption_str = str(g_item.get("caption") or "")

    def _register_img() -> None:
        repo.register_media_asset(
            asset_id=g_id, owner_id=user_id, entity_scope=entity_scope, media_type="image",
            role="album", filename=filename, mime_type="image/webp", byte_size=len(webp_bytes),
            label=caption_str, conn=conn,
        )
        registered_asset_ids.append(g_id)

    if actor_user is not None:
        enforce_quota_and_write_webp(repo, actor_user, webp_bytes, target_path, register_fn=_register_img)
    else:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(webp_bytes)
        _register_img()
    written_files.append(target_path)
    staged_v = prep.staged_videos.get((entity_scope, entity_idx, g_idx))
    if staged_v is not None:
        v_src, v_probe = staged_v
        vid_id = f"vid_{uuid.uuid4().hex[:10]}"
        vid_fname = f"{vid_id}{v_probe.extension}"
        vid_dst = safe_resolve_asset_path("videos", vid_fname, media_dir=repo.media_dir)

        def _register_vid() -> None:
            if conn is not None:
                repo.register_media_asset(
                    asset_id=vid_id, owner_id=user_id, entity_scope=entity_scope,
                    media_type="video", role="linked_video", filename=vid_fname,
                    mime_type=v_probe.mime_type, byte_size=v_probe.byte_size,
                    label=caption_str, parent_image_id=g_id, duration_ms=v_probe.duration_ms,
                    width=v_probe.width, height=v_probe.height, conn=conn,
                )
                registered_asset_ids.append(vid_id)
            else:
                repo.attach_or_replace_linked_video(
                    g_id, video_id=vid_id, owner_id=user_id, entity_scope=entity_scope,
                    filename=vid_fname, mime_type=v_probe.mime_type, byte_size=v_probe.byte_size,
                    duration_ms=v_probe.duration_ms, width=v_probe.width, height=v_probe.height,
                    label=caption_str,
                )

        if actor_user is not None:
            enforce_quota_and_commit_staged_files(repo, actor_user, [(v_src, vid_dst)], register_fn=_register_vid)
        else:
            vid_dst.parent.mkdir(parents=True, exist_ok=True)
            os.replace(v_src, vid_dst)
            _register_vid()
        written_files.append(vid_dst)
    return GalleryImage(
        id=g_id, url=build_asset_url(g_id), caption=caption_str,
        created_at=str(g_item.get("created_at") or utc_now_iso()),
    )


def _ingest_single_persona(
    repo: CantinaRepository,
    zf: zipfile.ZipFile,
    p: dict[str, Any],
    p_idx: int,
    *,
    user_id: str,
    actor_user: UserProfile | None,
    strategy: str,
    eff_images: bool,
    prep: PreparedImportMedia,
    zip_names: set[str],
    id_remap: dict[str, str],
    written_files: list[Path],
    registered_asset_ids: list[str],
) -> str:
    old_p_id = str(p.get("id") or "")
    p_name = str(p.get("name") or "Unnamed Persona").strip()
    new_p_id = f"persona_{uuid.uuid4().hex[:10]}"
    id_remap[old_p_id] = new_p_id
    final_name = p_name
    if strategy == "copy":
        existing = [
            ep for ep in repo.list_personas(owner_id=user_id) if ep.name.strip().lower() == p_name.lower()
        ]
        if existing:
            final_name = f"{p_name} (Imported)"

    try:
        persona_unsupported = _extract_persona_unsupported_fields(p, strict=True)
    except ValueError as exc:
        logger.warning(
            "Persona '%s' unsupported_fields rejected: %s",
            sanitize_log_value(p_name),
            sanitize_log_value(exc),
        )
        raise HTTPException(
            status_code=400, detail="Persona unsupported fields failed validation bounds."
        ) from exc

    new_portrait_url: str | None = None
    new_persona_gallery: list[GalleryImage] = []
    if eff_images:
        raw_portrait = p.get("portrait_url")
        if isinstance(raw_portrait, str) and raw_portrait.strip():
            zip_member = _resolve_zip_member(raw_portrait, zip_names)
            if zip_member:
                new_portrait_url = _write_portrait_asset(
                    repo,
                    zf,
                    user_id=user_id,
                    actor_user=actor_user,
                    entity_scope="persona",
                    zip_member=zip_member,
                    pre_bytes=prep.pre_rendered_persona_media.get((p_idx, "portrait", "default")),
                    written_files=written_files,
                    registered_asset_ids=registered_asset_ids,
                    budget_remaining=prep.archive_budget_remaining,
                )
            elif raw_portrait.strip().startswith(("http://", "https://")):
                new_portrait_url = raw_portrait.strip()

        for g_idx, g_item in enumerate(p.get("gallery") or []):
            if not isinstance(g_item, dict):
                continue
            rel_path = str(g_item.get("url") or "").strip()
            zip_member = _resolve_zip_member(rel_path, zip_names)
            if zip_member:
                new_persona_gallery.append(
                    _write_gallery_asset_and_video(
                        repo,
                        zf,
                        user_id=user_id,
                        actor_user=actor_user,
                        entity_scope="persona",
                        entity_idx=p_idx,
                        g_idx=g_idx,
                        g_item=g_item,
                        zip_member=zip_member,
                        prep=prep,
                        pre_map=prep.pre_rendered_persona_media,
                        written_files=written_files,
                        registered_asset_ids=registered_asset_ids,
                    )
                )
            elif rel_path.startswith(("http://", "https://")):
                new_persona_gallery.append(GalleryImage.model_validate(g_item))

    raw_age = p.get("age")
    persona_payload = PersonaCreatePayload(
        name=final_name,
        tagline=str(p.get("tagline") or ""),
        species=p.get("species") or "Human",
        age=str(raw_age) if raw_age is not None else None,
        age_is_secret=True if p.get("age_is_secret") is None else bool(p.get("age_is_secret")),
        sex=p.get("sex") or "",
        pronouns=p.get("pronouns") or "",
        persona_bio=p.get("persona_bio") or "",
        tags=p.get("tags") or [],
        build_and_height=p.get("build_and_height") or "",
        distinctive_features=p.get("distinctive_features") or [],
        physical_appearance="",
        equipped=p.get("equipped") or [],
        inventory=p.get("inventory") or [],
        lore_entries=p.get("lore_entries") or [],
        portrait_url=new_portrait_url,
        gallery=new_persona_gallery,
        unsupported_fields=persona_unsupported,
        autonomous_profile=p.get("autonomous_profile"),
    )
    repo.create_persona(persona_payload, owner_id=user_id, persona_id=new_p_id)
    return final_name


def ingest_personas(
    repo: CantinaRepository,
    zf: zipfile.ZipFile,
    req: ImportCommitRequest,
    prep: PreparedImportMedia,
    *,
    personas_data: list[dict[str, Any]],
    user_id: str,
    actor_user: UserProfile | None,
    has_campaigns: bool,
    standalone_campaign_assets: bool,
    campaign_persona_ids: set[str],
    eff_images: bool,
    zip_names: set[str],
    id_remap: dict[str, str],
    imported_personas: list[str],
    skipped_entities: list[str],
    errors: list[str],
) -> None:
    """Ingest user personas and their portrait/gallery media assets."""
    for p_idx, p in enumerate(personas_data):
        old_p_id = str(p.get("id") or "")
        p_name = str(p.get("name") or "Unnamed Persona").strip()
        if has_campaigns and old_p_id in campaign_persona_ids and not standalone_campaign_assets:
            continue
        strategy = _resolve_conflict_strategy(req, old_p_id, p_name)
        if strategy == "skip":
            skipped_entities.append(f"Persona: {p_name}")
            continue

        registered_asset_ids: list[str] = []
        written_files: list[Path] = []
        try:
            final_name = _ingest_single_persona(
                repo,
                zf,
                p,
                p_idx,
                user_id=user_id,
                actor_user=actor_user,
                strategy=strategy,
                eff_images=eff_images,
                prep=prep,
                zip_names=zip_names,
                id_remap=id_remap,
                written_files=written_files,
                registered_asset_ids=registered_asset_ids,
            )
            imported_personas.append(final_name)
        except HTTPException:
            for aid in registered_asset_ids:
                repo.delete_media_asset(aid)
            for pf in written_files:
                pf.unlink(missing_ok=True)
            raise
        except Exception as exc:
            for aid in registered_asset_ids:
                repo.delete_media_asset(aid)
            for pf in written_files:
                pf.unlink(missing_ok=True)
            logger.exception(
                "Failed importing persona '%s': %s",
                sanitize_log_value(p_name),
                sanitize_log_value(exc),
            )
            errors.append(f"Persona '{p_name}': failed to import.")


def _resolve_imported_default_starting_location_id(
    repo: CantinaRepository,
    new_world_id: str | None,
    raw_default_loc_id: Any,
    id_remap: dict[str, str],
    *,
    character_scope: str = "library",
) -> str | None:
    """Remap and validate an imported character's default_starting_location_id."""
    if not new_world_id or not raw_default_loc_id:
        return None
    mapped_default_loc_id = id_remap.get(str(raw_default_loc_id))
    if not mapped_default_loc_id:
        return None
    conn = repo._connect()
    try:
        return _sanitize_world_character_starting_location_id(
            conn, new_world_id, mapped_default_loc_id, character_scope=character_scope
        )
    finally:
        conn.close()


def _resolve_imported_default_routine(
    repo: CantinaRepository,
    new_world_id: str | None,
    raw_routine: Any,
    id_remap: dict[str, str],
) -> Any:
    """Remap and prune an imported character's default_routine against the imported world."""
    if not new_world_id or not raw_routine:
        return None
    conn = repo._connect()
    try:
        valid_loc_ids = {
            str(r["id"])
            for r in conn.execute(
                """
                SELECT id FROM location_nodes
                WHERE world_id = ? AND created_at_turn_id IS NULL AND superseded_at_turn_id IS NULL
                """,
                (new_world_id,),
            ).fetchall()
        }
        valid_edge_pairs = {
            (str(r["from_location_id"]), str(r["to_location_id"]))
            for r in conn.execute(
                """
                SELECT from_location_id, to_location_id FROM location_edges
                WHERE world_id = ? AND created_at_turn_id IS NULL AND superseded_at_turn_id IS NULL
                """,
                (new_world_id,),
            ).fetchall()
        }
    finally:
        conn.close()
    remapped_json = remap_and_prune_character_default_routine(
        raw_routine,
        valid_loc_ids=valid_loc_ids,
        valid_edge_pairs=valid_edge_pairs,
        loc_id_map=id_remap,
    )
    return parse_character_default_routine_json(remapped_json)


def _remap_imported_character_items(
    raw_items: Any,
    id_remap: dict[str, str],
    *,
    has_target_world: bool = False,
) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for it in raw_items or []:
        it_copy = dict(it) if isinstance(it, dict) else {"name": str(it)}
        if it_copy.get("lore_id"):
            it_copy["lore_id"] = id_remap.get(it_copy["lore_id"])
        if has_target_world:
            it_copy["unlocks_links"] = _remap_link_overrides_list(
                it_copy.get("unlocks_links"), id_remap
            )
        else:
            it_copy["unlocks_links"] = []
        cleaned.append(it_copy)
    return cleaned


def _build_draft_from_zcc_character(
    c: dict[str, Any],
    *,
    final_name: str,
    clean_default_loc_id: str | None,
    default_routine: Any,
    clean_equipped: list[Any],
    clean_inventory: list[Any],
    new_portraits: dict[str, str],
    new_gallery: list[GalleryImage],
    unsupported_fields: dict[str, Any],
) -> CharacterWizardDraft:
    raw_char_age = c.get("age")
    return CharacterWizardDraft(
        name=final_name,
        default_starting_location_id=clean_default_loc_id,
        default_routine=default_routine,
        tagline=c.get("tagline") or "",
        character_bio=c.get("character_bio") or "",
        physical_appearance="",
        species=c.get("species") or "Human",
        sex=c.get("sex") or "",
        pronouns=c.get("pronouns") or "",
        age=str(raw_char_age) if raw_char_age is not None else "",
        age_is_secret=bool(c.get("age_is_secret", False)),
        build_and_height=c.get("build_and_height") or "",
        distinctive_features=c.get("distinctive_features") or [],
        posture=c.get("posture") or "",
        mannerisms=c.get("mannerisms") or [],
        modifications=[],
        visual_aesthetic=c.get("visual_aesthetic") or "",
        personality_traits=c.get("personality_traits") or [],
        core_persona=c.get("core_persona") or "",
        moral_code=c.get("moral_code") or [],
        quirks_flaws=c.get("quirks_flaws") or [],
        communication_style=c.get("communication_style") or [],
        initial_message=c.get("initial_message") or "",
        equipped=clean_equipped,
        inventory=clean_inventory,
        voice_anchors=c.get("voice_anchors") or [],
        baseline_psyche=c.get("baseline_psyche") or {},
        memory_shards=c.get("memory_shards") or [],
        lore_entries=c.get("lore_entries") or [],
        tags=c.get("tags") or [],
        address_aliases=c.get("address_aliases") or [],
        creator=c.get("creator") or "",
        creator_notes=c.get("creator_notes") or "",
        portraits=new_portraits,
        gallery=new_gallery,
        unsupported_fields=unsupported_fields,
    )


def _resolve_imported_campaign_persona_media(
    repo: CantinaRepository,
    zf: zipfile.ZipFile | None,
    raw_persona_char: dict[str, Any],
    camp_idx: int,
    *,
    user_id: str,
    actor_user: UserProfile | None,
    eff_images: bool,
    prep: PreparedImportMedia | None,
    zip_names: set[str],
    written_files: list[Path],
    registered_asset_ids: list[str],
    imported_persona: Any = None,
    conn: sqlite3.Connection | None = None,
) -> tuple[dict[str, str], list[GalleryImage]]:
    """Extract and register portraits/gallery assets for an imported campaign_persona character."""
    new_portraits: dict[str, str] = {}
    new_gallery: list[GalleryImage] = []
    if eff_images and zf is not None and prep is not None:
        neg_idx = -1 - camp_idx
        for emotion, rel_path in (raw_persona_char.get("portraits") or {}).items():
            clean_emotion = str(emotion).strip().lower()
            zip_member = _resolve_zip_member(rel_path, zip_names)
            if zip_member and clean_emotion in VALID_EMOTIONS:
                new_portraits[clean_emotion] = _write_portrait_asset(
                    repo,
                    zf,
                    user_id=user_id,
                    actor_user=actor_user,
                    entity_scope="character",
                    zip_member=zip_member,
                    pre_bytes=prep.pre_rendered_campaign_persona_media.get(
                        (neg_idx, "portrait", clean_emotion)
                    ),
                    written_files=written_files,
                    registered_asset_ids=registered_asset_ids,
                    budget_remaining=prep.archive_budget_remaining,
                    conn=conn,
                )
            elif isinstance(rel_path, str) and rel_path.startswith(("http://", "https://")):
                new_portraits[clean_emotion] = rel_path

        for g_idx, g_item in enumerate(raw_persona_char.get("gallery") or []):
            if not isinstance(g_item, dict):
                continue
            rel_path = str(g_item.get("url") or "").strip()
            zip_member = _resolve_zip_member(rel_path, zip_names)
            if zip_member:
                new_gallery.append(
                    _write_gallery_asset_and_video(
                        repo,
                        zf,
                        user_id=user_id,
                        actor_user=actor_user,
                        entity_scope="character",
                        entity_idx=neg_idx,
                        g_idx=g_idx,
                        g_item=g_item,
                        zip_member=zip_member,
                        prep=prep,
                        pre_map=prep.pre_rendered_campaign_persona_media,
                        written_files=written_files,
                        registered_asset_ids=registered_asset_ids,
                        conn=conn,
                    )
                )
            elif rel_path.startswith(("http://", "https://")):
                new_gallery.append(GalleryImage.model_validate(g_item))

    if imported_persona is not None and eff_images:
        if not new_portraits and imported_persona.portrait_url:
            new_portraits = {"default": imported_persona.portrait_url}
        if not new_gallery and imported_persona.gallery:
            new_gallery = list(imported_persona.gallery)
    return new_portraits, new_gallery


def _ingest_single_character(
    repo: CantinaRepository,
    zf: zipfile.ZipFile,
    c: dict[str, Any],
    c_idx: int,
    *,
    user_id: str,
    actor_user: UserProfile | None,
    strategy: str,
    character_scope: str = "library",
    is_campaign_private_char: bool,
    eff_images: bool,
    prep: PreparedImportMedia,
    zip_names: set[str],
    id_remap: dict[str, str],
    written_files: list[Path],
    registered_asset_ids: list[str],
) -> tuple[str, str]:
    old_c_id = str(c.get("id") or "")
    c_name = str(c.get("name") or "Unnamed Character").strip()
    new_c_id = f"char_{uuid.uuid4().hex[:10]}"
    id_remap[old_c_id] = new_c_id
    final_name = c_name
    if character_scope == "library" and not is_campaign_private_char and strategy == "copy":
        existing = [
            ec
            for ec in repo.list_characters(include_pending_deletion=False, owner_id=user_id)
            if ec.name.strip().lower() == c_name.lower()
        ]
        if existing:
            final_name = f"{c_name} (Imported)"

    raw_world_id = None if character_scope == "campaign_persona" else c.get("world_id")
    new_world_id = id_remap.get(raw_world_id) if raw_world_id else None
    clean_default_loc_id = _resolve_imported_default_starting_location_id(
        repo,
        new_world_id,
        c.get("default_starting_location_id"),
        id_remap,
        character_scope=character_scope,
    )

    new_portraits: dict[str, str] = {}
    new_gallery: list[GalleryImage] = []
    if eff_images:
        for emotion, rel_path in (c.get("portraits") or {}).items():
            clean_emotion = str(emotion).strip().lower()
            zip_member = _resolve_zip_member(rel_path, zip_names)
            if zip_member and clean_emotion in VALID_EMOTIONS:
                new_portraits[clean_emotion] = _write_portrait_asset(
                    repo,
                    zf,
                    user_id=user_id,
                    actor_user=actor_user,
                    entity_scope="character",
                    zip_member=zip_member,
                    pre_bytes=prep.pre_rendered_media.get((c_idx, "portrait", clean_emotion)),
                    written_files=written_files,
                    registered_asset_ids=registered_asset_ids,
                    budget_remaining=prep.archive_budget_remaining,
                )
            elif isinstance(rel_path, str) and rel_path.startswith(("http://", "https://")):
                new_portraits[clean_emotion] = rel_path

        for g_idx, g_item in enumerate(c.get("gallery") or []):
            if not isinstance(g_item, dict):
                continue
            rel_path = str(g_item.get("url") or "").strip()
            zip_member = _resolve_zip_member(rel_path, zip_names)
            if zip_member:
                new_gallery.append(
                    _write_gallery_asset_and_video(
                        repo,
                        zf,
                        user_id=user_id,
                        actor_user=actor_user,
                        entity_scope="character",
                        entity_idx=c_idx,
                        g_idx=g_idx,
                        g_item=g_item,
                        zip_member=zip_member,
                        prep=prep,
                        pre_map=prep.pre_rendered_media,
                        written_files=written_files,
                        registered_asset_ids=registered_asset_ids,
                    )
                )
            elif rel_path.startswith(("http://", "https://")):
                new_gallery.append(GalleryImage.model_validate(g_item))

    has_world = bool(new_world_id)
    clean_equipped = _remap_imported_character_items(c.get("equipped", []), id_remap, has_target_world=has_world)
    clean_inventory = _remap_imported_character_items(c.get("inventory", []), id_remap, has_target_world=has_world)

    try:
        unsupported_fields = _extract_character_unsupported_fields(c, strict=True)
    except ValueError as exc:
        logger.warning(
            "Character '%s' unsupported_fields rejected: %s",
            sanitize_log_value(c_name),
            sanitize_log_value(exc),
        )
        raise HTTPException(
            status_code=400, detail="Character unsupported fields failed validation bounds."
        ) from exc

    draft = _build_draft_from_zcc_character(
        c,
        final_name=final_name,
        clean_default_loc_id=clean_default_loc_id,
        default_routine=_resolve_imported_default_routine(repo, new_world_id, c.get("default_routine"), id_remap),
        clean_equipped=clean_equipped,
        clean_inventory=clean_inventory,
        new_portraits=new_portraits,
        new_gallery=new_gallery,
        unsupported_fields=unsupported_fields,
    )
    repo.create_character_from_draft(
        draft=draft,
        world_id=new_world_id,
        character_id=new_c_id,
        owner_id=user_id,
        character_scope="world_bundled" if character_scope == "world_bundled" else "library",
    )
    return new_c_id, final_name


def ingest_characters(
    repo: CantinaRepository,
    zf: zipfile.ZipFile,
    req: ImportCommitRequest,
    prep: PreparedImportMedia,
    *,
    characters_data: list[dict[str, Any]],
    user_id: str,
    actor_user: UserProfile | None,
    has_campaigns: bool,
    standalone_campaign_assets: bool,
    campaign_char_ids: set[str],
    eff_images: bool,
    zip_names: set[str],
    id_remap: dict[str, str],
    imported_characters: list[str],
    campaign_private_char_ids: set[str],
    skipped_entities: list[str],
    errors: list[str],
    pending_origin_campaign_remaps: dict[str, str] | None = None,
    incoming_campaign_ids: set[str] | None = None,
) -> None:
    """Ingest characters, CoW unsupported fields, portraits, galleries, and videos."""
    from app.services.zcc.world_cast_io import normalize_imported_character_scope

    for c_idx, c in enumerate(characters_data):
        old_c_id = str(c.get("id") or "")
        c_name = str(c.get("name") or "Unnamed Character").strip()
        char_scope = normalize_imported_character_scope(c.get("character_scope"))
        if char_scope == "campaign_persona":
            continue
        raw_origin_camp_id = str(c.get("origin_campaign_id") or "").strip() or None

        if raw_origin_camp_id is not None and (
            not has_campaigns
            or (incoming_campaign_ids is not None and raw_origin_camp_id not in incoming_campaign_ids)
        ):
            skipped_entities.append(f"Campaign NPC: {c_name} (requires matching campaign import)")
            continue

        if char_scope == "world_bundled":
            raw_parent_wid = str(c.get("world_id") or "").strip()
            if not raw_parent_wid or not id_remap.get(raw_parent_wid):
                skipped_entities.append(f"World Cast: {c_name} (missing parent world)")
                continue

        strategy = _resolve_conflict_strategy(req, old_c_id, c_name)

        is_camp_char = has_campaigns and old_c_id in campaign_char_ids
        is_campaign_private_char = False
        if is_camp_char and not standalone_campaign_assets:
            is_campaign_private_char = True
        elif char_scope == "library" and strategy == "skip":
            skipped_entities.append(f"Character: {c_name}")
            if is_camp_char:
                is_campaign_private_char = True
            else:
                continue

        registered_asset_ids: list[str] = []
        written_files: list[Path] = []
        try:
            new_c_id, final_name = _ingest_single_character(
                repo,
                zf,
                c,
                c_idx,
                user_id=user_id,
                actor_user=actor_user,
                strategy=strategy,
                character_scope=char_scope,
                is_campaign_private_char=is_campaign_private_char,
                eff_images=eff_images,
                prep=prep,
                zip_names=zip_names,
                id_remap=id_remap,
                written_files=written_files,
                registered_asset_ids=registered_asset_ids,
            )
            if is_campaign_private_char:
                campaign_private_char_ids.add(new_c_id)
            elif char_scope == "library":
                imported_characters.append(final_name)
            if raw_origin_camp_id and pending_origin_campaign_remaps is not None:
                pending_origin_campaign_remaps[new_c_id] = raw_origin_camp_id
        except HTTPException:
            for aid in registered_asset_ids:
                repo.delete_media_asset(aid)
            for cf in written_files:
                cf.unlink(missing_ok=True)
            raise
        except Exception as exc:
            for aid in registered_asset_ids:
                repo.delete_media_asset(aid)
            for cf in written_files:
                cf.unlink(missing_ok=True)
            logger.exception(
                "Failed importing character '%s': %s",
                sanitize_log_value(c_name),
                sanitize_log_value(exc),
            )
            errors.append(f"Character '{c_name}': failed to import.")
