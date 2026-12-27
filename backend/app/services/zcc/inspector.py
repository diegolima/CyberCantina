"""Upload inspection, archive validation, conflict detection, and unlock helpers."""

from __future__ import annotations

import json
import logging
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Literal

from fastapi import HTTPException

from app.config import settings
from app.db.repository import CantinaRepository, utc_now_iso
from app.dependencies import get_user_media_usage_bytes, get_user_quota_bytes
from app.schemas.import_export import (
    EntitySummary,
    ImportEntityConflict,
    ImportInspectResponse,
    ImportThemeSummary,
    ZccManifest,
    ZccManifestContents,
)
from app.schemas.theme import THEME_BACKGROUND_SLOTS, ThemeConfig, sanitize_plain_label
from app.schemas.world import extract_world_unsupported_fields, find_nested_world_unsupported_keys
from app.security.log_sanitize import sanitize_log_value
from app.security.media_path import safe_resolve_staging_file_path
from app.security.zcc_crypto import (
    ZccCryptoFormatError,
    ZccDecryptionError,
    decrypt_zcc_enc_to_file,
    is_encrypted_zcc_bytes,
    is_encrypted_zcc_file,
)
from app.services.video_processor import cleanup_staging_paths
from app.services.zcc.media_and_serialization import (
    _count_zcc_media,
    _extract_character_unsupported_fields,
    _extract_persona_unsupported_fields,
    _find_matching_user_theme,
    _format_unsupported_fields_warning,
)
from app.services.zcc.staging import (
    DEFAULT_MAX_CARD_IMPORT_BYTES,
    DEFAULT_MAX_TOTAL_UNCOMPRESSED_BYTES,
    StagedImport,
    _cleanup_expired_staged_imports,
    _cleanup_expired_staged_imports_locked,
    _open_safe_zip,
    _register_staged_import,
    _resolve_zip_member,
    _staged_imports,
    _staged_imports_lock,
    read_zip_member_bounded,
    resolve_import_export_limit,
)
from app.wizards.sillytavern_parser import extract_card_from_bytes

logger = logging.getLogger("cybercantina.import_export")


def _parse_archive_json_members(
    zf: zipfile.ZipFile,
) -> tuple[
    ZccManifest | None,
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    names = set(zf.namelist())
    max_total_bytes = resolve_import_export_limit(
        "MAX_TOTAL_UNCOMPRESSED_BYTES", DEFAULT_MAX_TOTAL_UNCOMPRESSED_BYTES
    )
    budget = [max_total_bytes]
    max_json_bytes = min(max_total_bytes, 64 * 1024 * 1024)
    manifest: ZccManifest | None = None
    if "manifest.json" in names:
        try:
            raw = read_zip_member_bounded(
                zf, "manifest.json", max_bytes=max_json_bytes, budget_remaining=budget
            )
            manifest = ZccManifest.model_validate(json.loads(raw.decode("utf-8")))
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Manifest parse failure: %s", sanitize_log_value(exc))

    def _load_list(member: str) -> list[dict[str, Any]]:
        if member not in names:
            return []
        try:
            raw = read_zip_member_bounded(
                zf, member, max_bytes=max_json_bytes, budget_remaining=budget
            )
            loaded = json.loads(raw.decode("utf-8"))
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("%s parse failure: %s", member, sanitize_log_value(exc))
            return []
        if not isinstance(loaded, list):
            logger.warning("%s has non-list root payload (%s)", member, type(loaded).__name__)
            return []
        if member == "themes.json":
            return loaded
        return [item for item in loaded if isinstance(item, dict)]

    characters_raw = _load_list("characters.json")
    worlds_raw = _load_list("worlds.json")
    personas_raw = _load_list("personas.json")
    campaigns_raw = _load_list("campaigns.json")
    loaded_themes = _load_list("themes.json")
    themes_raw = loaded_themes if isinstance(loaded_themes, list) else []

    if (
        not manifest
        and not characters_raw
        and not worlds_raw
        and not personas_raw
        and not campaigns_raw
        and not themes_raw
    ):
        raise HTTPException(
            status_code=400,
            detail="Archive is not a valid CyberCantina package (no manifest or entity files found).",
        )

    for t_raw in themes_raw:
        if not isinstance(t_raw, dict):
            raise HTTPException(status_code=400, detail="Invalid theme entry in archive.")
        try:
            ThemeConfig.model_validate(t_raw.get("config") or {})
        except Exception as exc:
            raise HTTPException(
                status_code=400, detail="Invalid theme configuration in archive."
            ) from exc

    return manifest, characters_raw, worlds_raw, personas_raw, campaigns_raw, themes_raw


def _detect_archive_conflicts(
    repo: CantinaRepository,
    user_id: str,
    characters_raw: list[dict[str, Any]],
    worlds_raw: list[dict[str, Any]],
    personas_raw: list[dict[str, Any]],
    themes_raw: list[dict[str, Any]],
) -> tuple[list[ImportEntityConflict], dict[str, str]]:
    conflicts: list[ImportEntityConflict] = []
    user_char_names = {
        c.name.strip().lower(): c.id
        for c in repo.list_characters(include_pending_deletion=False, owner_id=user_id)
    }
    for c in characters_raw:
        if c.get("character_scope") in ("world_bundled", "campaign_persona"):
            continue
        c_name = str(c.get("name") or "").strip()
        if c_name.lower() in user_char_names:
            conflicts.append(
                ImportEntityConflict(
                    category="character",
                    incoming_id=str(c.get("id") or ""),
                    name=c_name,
                    existing_id=user_char_names[c_name.lower()],
                )
            )

    user_world_names = {
        w.name.strip().lower(): w.id
        for w in repo.list_worlds(include_pending_deletion=False, owner_id=user_id)
    }
    for w in worlds_raw:
        w_name = str(w.get("name") or "").strip()
        if w_name.lower() in user_world_names:
            conflicts.append(
                ImportEntityConflict(
                    category="world",
                    incoming_id=str(w.get("id") or ""),
                    name=w_name,
                    existing_id=user_world_names[w_name.lower()],
                )
            )

    user_persona_names = {p.name.strip().lower(): p.id for p in repo.list_personas(owner_id=user_id)}
    for p in personas_raw:
        p_name = str(p.get("name") or "").strip()
        if p_name.lower() in user_persona_names:
            conflicts.append(
                ImportEntityConflict(
                    category="persona",
                    incoming_id=str(p.get("id") or ""),
                    name=p_name,
                    existing_id=user_persona_names[p_name.lower()],
                )
            )

    existing_custom_themes = [t for t in repo.list_user_themes(user_id) if not t.is_builtin]
    theme_conflict_map: dict[str, str] = {}
    for t_raw in themes_raw:
        t_id = str(t_raw.get("id") or "").strip()
        t_name = sanitize_plain_label(str(t_raw.get("name") or "")) or "Imported Theme"
        matched_existing = _find_matching_user_theme(existing_custom_themes, t_id, t_name)
        if matched_existing is not None:
            conflict_key = t_id or t_name
            theme_conflict_map[conflict_key] = matched_existing.id
            conflicts.append(
                ImportEntityConflict(
                    category="theme",
                    incoming_id=conflict_key,
                    name=t_name,
                    existing_id=matched_existing.id,
                )
            )
    return conflicts, theme_conflict_map


def _collect_archive_warnings(
    characters_raw: list[dict[str, Any]],
    worlds_raw: list[dict[str, Any]],
    personas_raw: list[dict[str, Any]],
    *,
    is_admin: bool,
    images_count: int,
    videos_count: int,
) -> list[str]:
    warnings: list[str] = []
    if not is_admin:
        if images_count > 0 and not settings.allow_image_uploads:
            warnings.append(
                "Image uploads are currently disabled by the server administrator. "
                "Allowed entities will import without images (and linked videos will be skipped)."
            )
        elif videos_count > 0 and not settings.allow_video_uploads:
            warnings.append(
                "Video uploads are currently disabled by the server administrator. "
                "Entities and images can still import, but videos will be skipped."
            )

    for c in characters_raw:
        if isinstance(c, dict):
            c_name = str(c.get("name") or "Unnamed Character").strip() or "Unnamed Character"
            ext_fields = _extract_character_unsupported_fields(c, strict=False)
            if ext_fields:
                warnings.append(
                    _format_unsupported_fields_warning("Character", c_name, list(ext_fields.keys()))
                )

    for w in worlds_raw:
        if isinstance(w, dict):
            w_name = str(w.get("name") or "Unnamed World").strip() or "Unnamed World"
            ext_fields = extract_world_unsupported_fields(w, strict=False)
            if ext_fields:
                warnings.append(
                    _format_unsupported_fields_warning("World", w_name, list(ext_fields.keys()))
                )
            nested_keys = find_nested_world_unsupported_keys(w)
            if nested_keys:
                preview = ", ".join(nested_keys[:5])
                suffix = f" (+{len(nested_keys) - 5} more)" if len(nested_keys) > 5 else ""
                warnings.append(
                    f"World '{w_name}' contains unrecognized keys on nested map entities ({preview}{suffix}) "
                    "which cannot be preserved in this version."
                )

    for p in personas_raw:
        if isinstance(p, dict):
            p_name = str(p.get("name") or "Unnamed Persona").strip() or "Unnamed Persona"
            ext_fields = _extract_persona_unsupported_fields(p, strict=False)
            if ext_fields:
                warnings.append(
                    _format_unsupported_fields_warning("Persona", p_name, list(ext_fields.keys()))
                )
    return warnings


def _build_entity_summaries(
    characters_raw: list[dict[str, Any]],
    worlds_raw: list[dict[str, Any]],
    personas_raw: list[dict[str, Any]],
    campaigns_raw: list[dict[str, Any]],
) -> tuple[list[EntitySummary], list[EntitySummary], list[EntitySummary], list[EntitySummary]]:
    from app.services.zcc.world_cast_io import (
        count_bundled_cast_by_world,
        normalize_imported_character_scope,
    )

    bundled_counts_by_world = count_bundled_cast_by_world(characters_raw)
    char_summaries = [
        EntitySummary(
            id=str(c.get("id") or ""),
            name=str(c.get("name") or "Unnamed Character"),
            tagline=str(c.get("tagline") or ""),
            category="character",
            extra_info={"tags": c.get("tags", []), "has_portraits": bool(c.get("portraits"))},
        )
        for c in characters_raw
        if normalize_imported_character_scope(c.get("character_scope")) not in ("world_bundled", "campaign_persona")
    ]
    world_summaries = [
        EntitySummary(
            id=str(w.get("id") or ""),
            name=str(w.get("name") or "Unnamed World"),
            category="world",
            bundled_cast_count=bundled_counts_by_world.get(str(w.get("id") or "").strip(), 0),
            extra_info={
                "containers_count": len(w.get("containers", [])),
                "locations_count": len(w.get("locations", [])),
                "lore_count": len(w.get("lore_nodes", [])),
            },
        )
        for w in worlds_raw
    ]
    persona_summaries = [
        EntitySummary(
            id=str(p.get("id") or ""),
            name=str(p.get("name") or "Unnamed Persona"),
            tagline=str(p.get("tagline") or ""),
            category="persona",
            extra_info={"equipped_count": len(p.get("equipped", []))},
        )
        for p in personas_raw
    ]
    campaign_summaries: list[EntitySummary] = []
    for camp in campaigns_raw:
        if not isinstance(camp, dict):
            continue
        camp_turns = camp.get("turns") or []
        camp_chunks = camp.get("episodic_chunks") or []
        bookmarked_count = sum(1 for t in camp_turns if isinstance(t, dict) and t.get("is_bookmarked"))
        campaign_summaries.append(
            EntitySummary(
                id=str(camp.get("id") or ""),
                name=str(camp.get("name") or "Imported Campaign"),
                tagline=f"{camp.get('world_name') or 'World'} • {camp.get('character_name') or ('No Main Character' if not camp.get('character_id') else 'Companion')}",
                category="campaign",
                extra_info={
                    "turns_count": len(camp_turns),
                    "summaries_count": len(camp_chunks),
                    "bookmarks_count": bookmarked_count,
                    "timeline_scope": str(camp.get("timeline_scope") or "full"),
                    "world_name": camp.get("world_name"),
                    "character_name": camp.get("character_name"),
                },
            )
        )
    return char_summaries, world_summaries, persona_summaries, campaign_summaries


def _build_theme_summaries(
    zf: zipfile.ZipFile,
    themes_raw: list[dict[str, Any]],
    *,
    is_admin: bool,
    used_bytes_inspect: int,
    quota_bytes_inspect: int | None,
    images_bytes: int,
    theme_conflict_map: dict[str, str],
    warnings: list[str],
) -> list[ImportThemeSummary]:
    zip_names_inspect = set(zf.namelist())
    theme_summaries: list[ImportThemeSummary] = []
    for t_raw in themes_raw:
        t_id = str(t_raw.get("id") or "").strip()
        t_name = sanitize_plain_label(str(t_raw.get("name") or "")) or "Imported Theme"
        t_desc = sanitize_plain_label(str(t_raw.get("description") or ""))
        cfg = ThemeConfig.model_validate(t_raw.get("config") or {})
        bgs = (t_raw.get("config") or {}).get("backgrounds") or {}
        t_img_members: set[str] = set()
        if isinstance(bgs, dict):
            for slot in THEME_BACKGROUND_SLOTS:
                slot_cfg = bgs.get(slot)
                if isinstance(slot_cfg, dict):
                    tm = _resolve_zip_member(slot_cfg.get("bundled_image", ""), zip_names_inspect)
                    if tm:
                        t_img_members.add(tm)
        t_img_bytes = 0
        for tm in t_img_members:
            try:
                t_img_bytes += int(zf.getinfo(tm).file_size or 0)
            except KeyError:
                pass
        strip_reason: Literal["uploads_disabled", "quota_exceeded"] | None = None
        if len(t_img_members) > 0:
            if not is_admin and not settings.allow_image_uploads:
                strip_reason = "uploads_disabled"
            elif quota_bytes_inspect is not None and (used_bytes_inspect + images_bytes) > quota_bytes_inspect:
                strip_reason = "quota_exceeded"
                warnings.append(
                    f"Theme '{t_name}' background images exceed your remaining media quota; "
                    "it will import using its fallback colors."
                )
        conflict_id = theme_conflict_map.get(t_id or t_name)
        theme_summaries.append(
            ImportThemeSummary(
                id=t_id,
                name=t_name,
                description=t_desc,
                swatches=[
                    cfg.colors.bg_deep,
                    cfg.colors.bg_panel,
                    cfg.colors.bg_card,
                    cfg.colors.accent_primary,
                    cfg.colors.accent_secondary,
                ],
                images_count=len(t_img_members),
                images_bytes=t_img_bytes,
                will_strip_images_reason=strip_reason,
                has_conflict=conflict_id is not None,
                existing_id=conflict_id,
            )
        )
    return theme_summaries


def _inspect_zcc_archive(
    repo: CantinaRepository,
    *,
    source: bytes | Path,
    user_id: str,
    staged_token: str,
    register_entry: bool = True,
    existing_encrypted_path: Path | None = None,
) -> ImportInspectResponse:
    zf = _open_safe_zip(source)
    try:
        manifest, characters_raw, worlds_raw, personas_raw, campaigns_raw, themes_raw = (
            _parse_archive_json_members(zf)
        )
        images_count, images_bytes, videos_count, videos_bytes = _count_zcc_media(
            zf, characters_raw, worlds_raw, personas_raw, themes_raw, campaigns_raw
        )
        if not manifest:
            manifest = ZccManifest(
                format_version=2 if campaigns_raw else 1,
                generator="CyberCantina (Synthesized)",
                generator_version="0.30.0" if campaigns_raw else "0.5.0",
                exported_at=utc_now_iso(),
                contents=ZccManifestContents(
                    characters_count=len(characters_raw),
                    worlds_count=len(worlds_raw),
                    personas_count=len(personas_raw),
                    campaigns_count=len(campaigns_raw),
                    themes_count=len(themes_raw),
                    media_files_count=images_count + videos_count,
                    images_count=images_count,
                    videos_count=videos_count,
                ),
            )

        conflicts, theme_conflict_map = _detect_archive_conflicts(
            repo, user_id, characters_raw, worlds_raw, personas_raw, themes_raw
        )
        try:
            actor_user = repo.get_user_by_id(user_id)
        except KeyError:
            actor_user = None
        is_admin = actor_user is not None and actor_user.role == "admin"
        warnings = _collect_archive_warnings(
            characters_raw,
            worlds_raw,
            personas_raw,
            is_admin=is_admin,
            images_count=images_count,
            videos_count=videos_count,
        )
        char_summaries, world_summaries, persona_summaries, campaign_summaries = (
            _build_entity_summaries(characters_raw, worlds_raw, personas_raw, campaigns_raw)
        )
        theme_summaries = _build_theme_summaries(
            zf,
            themes_raw,
            is_admin=is_admin,
            used_bytes_inspect=get_user_media_usage_bytes(repo, user_id) if actor_user is not None else 0,
            quota_bytes_inspect=get_user_quota_bytes(actor_user) if actor_user is not None else None,
            images_bytes=images_bytes,
            theme_conflict_map=theme_conflict_map,
            warnings=warnings,
        )

        parsed_payload = {
            "manifest": manifest.model_dump(),
            "characters": characters_raw,
            "worlds": worlds_raw,
            "personas": personas_raw,
            "campaigns": campaigns_raw,
            "themes": themes_raw,
            "images_count": images_count,
            "videos_count": videos_count,
        }
        if register_entry:
            _register_staged_import(
                StagedImport(
                    token=staged_token,
                    user_id=user_id,
                    format_type="zcc",
                    is_native=True,
                    data_bytes=source if isinstance(source, bytes) else None,
                    staged_file_path=existing_encrypted_path or (source if isinstance(source, Path) else None),
                    decrypted_file_path=(source if (existing_encrypted_path and isinstance(source, Path)) else None),
                    requires_password=False,
                    created_at_epoch=time.time(),
                    parsed_payload=parsed_payload,
                )
            )
        else:
            old_decrypted: Path | None = None
            with _staged_imports_lock:
                existing = _staged_imports.get(staged_token)
                if existing is None:
                    raise HTTPException(
                        status_code=404, detail="Staged import session expired or not found."
                    )
                if existing.decrypted_file_path is not None and existing.decrypted_file_path != source:
                    old_decrypted = existing.decrypted_file_path
                existing.requires_password = False
                existing.decrypted_file_path = source if isinstance(source, Path) else None
                existing.parsed_payload = parsed_payload
                existing.in_progress = False
            if old_decrypted is not None:
                cleanup_staging_paths(old_decrypted)

        return ImportInspectResponse(
            is_native=True,
            format_type="zcc",
            staged_token=staged_token,
            requires_password=False,
            manifest=manifest,
            characters=char_summaries,
            worlds=world_summaries,
            personas=persona_summaries,
            campaigns=campaign_summaries,
            themes=theme_summaries,
            conflicts=conflicts,
            warnings=warnings,
            images_count=images_count,
            images_bytes=images_bytes,
            videos_count=videos_count,
            videos_bytes=videos_bytes,
        )
    finally:
        zf.close()


def inspect_uploaded_path(
    repo: CantinaRepository,
    staged_path: Path,
    filename: str,
    user_id: str,
) -> ImportInspectResponse:
    """Inspect a streamed file stored in .staging/, keeping large .zcc archives on disk."""
    _cleanup_expired_staged_imports()
    if not staged_path.is_file() or staged_path.stat().st_size == 0:
        cleanup_staging_paths(staged_path)
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    staged_token = f"stg_{uuid.uuid4().hex[:12]}"
    if is_encrypted_zcc_file(staged_path):
        _register_staged_import(
            StagedImport(
                token=staged_token,
                user_id=user_id,
                format_type="zcc",
                is_native=True,
                data_bytes=None,
                staged_file_path=staged_path,
                requires_password=True,
                created_at_epoch=time.time(),
                parsed_payload={},
            )
        )
        return ImportInspectResponse(
            is_native=True,
            format_type="zcc",
            staged_token=staged_token,
            requires_password=True,
        )

    with staged_path.open("rb") as f:
        lead = f.read(4)
    if lead.startswith(b"PK\x03\x04"):
        try:
            return _inspect_zcc_archive(
                repo, source=staged_path, user_id=user_id, staged_token=staged_token
            )
        except Exception:
            cleanup_staging_paths(staged_path)
            raise

    max_card_bytes = resolve_import_export_limit(
        "MAX_CARD_IMPORT_BYTES", DEFAULT_MAX_CARD_IMPORT_BYTES
    )
    try:
        file_size = staged_path.stat().st_size
        if file_size > max_card_bytes:
            max_mb = max_card_bytes // (1024 * 1024)
            raise HTTPException(
                status_code=413,
                detail=f"Uploaded character card exceeds maximum allowed size ({max_mb} MB).",
            )
        file_bytes = staged_path.read_bytes()
    finally:
        cleanup_staging_paths(staged_path)
    return inspect_uploaded_file(repo, file_bytes, filename, user_id)


def unlock_staged_import(
    repo: CantinaRepository,
    *,
    staged_token: str,
    password: str,
    user_id: str,
) -> ImportInspectResponse:
    """Decrypt a password-protected staged .zcc archive and inspect its contents."""
    with _staged_imports_lock:
        _cleanup_expired_staged_imports_locked()
        staged = _staged_imports.get(staged_token)
        if not staged:
            raise HTTPException(status_code=404, detail="Staged import session expired or not found.")
        if staged.user_id != user_id:
            raise HTTPException(status_code=403, detail="Unauthorized access to staged import session.")
        if not staged.requires_password:
            raise HTTPException(
                status_code=400, detail="Staged import is not password-protected or is already unlocked."
            )
        if staged.in_progress:
            raise HTTPException(
                status_code=409, detail="This archive is already being unlocked."
            )
        staged.in_progress = True

    src_path = staged.staged_file_path
    temp_enc_path: Path | None = None
    succeeded = False
    decrypted_path: Path | None = None
    try:
        if src_path is None:
            if staged.data_bytes is None:
                raise HTTPException(status_code=404, detail="Encrypted archive payload is no longer available.")
            temp_enc_path = safe_resolve_staging_file_path(
                repo.media_dir, f"import_{uuid.uuid4().hex}.part"
            )
            temp_enc_path.parent.mkdir(parents=True, exist_ok=True)
            temp_enc_path.write_bytes(staged.data_bytes)
            src_path = temp_enc_path

        decrypted_path = safe_resolve_staging_file_path(
            repo.media_dir, f"unlock_{uuid.uuid4().hex}.zcc"
        )
        max_total_bytes = resolve_import_export_limit(
            "MAX_TOTAL_UNCOMPRESSED_BYTES", DEFAULT_MAX_TOTAL_UNCOMPRESSED_BYTES
        )
        try:
            decrypt_zcc_enc_to_file(
                src_path,
                decrypted_path,
                password,
                max_output_bytes=max_total_bytes,
            )
        except ZccDecryptionError:
            cleanup_staging_paths(decrypted_path)
            raise HTTPException(
                status_code=401,
                detail="Incorrect password or corrupted encrypted archive.",
            ) from None
        except ZccCryptoFormatError as exc:
            cleanup_staging_paths(decrypted_path)
            logger.warning("Encrypted archive format error: %s", sanitize_log_value(type(exc).__name__))
            raise HTTPException(
                status_code=400, detail="Invalid or unsupported encrypted archive format."
            ) from None

        try:
            res = _inspect_zcc_archive(
                repo,
                source=decrypted_path,
                user_id=user_id,
                staged_token=staged_token,
                register_entry=False,
            )
            succeeded = True
            return res
        except Exception:
            cleanup_staging_paths(decrypted_path)
            raise
    finally:
        if not succeeded:
            with _staged_imports_lock:
                cur = _staged_imports.get(staged_token)
                if cur is not None and cur is staged:
                    cur.in_progress = False
        if temp_enc_path is not None:
            cleanup_staging_paths(temp_enc_path)


def inspect_uploaded_file(
    repo: CantinaRepository,
    file_bytes: bytes,
    filename: str,
    user_id: str,
) -> ImportInspectResponse:
    """Inspect and stage an uploaded file, detecting whether it is a .zcc archive or a SillyTavern card."""
    _cleanup_expired_staged_imports()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    staged_token = f"stg_{uuid.uuid4().hex[:12]}"
    if is_encrypted_zcc_bytes(file_bytes):
        staged_path = safe_resolve_staging_file_path(
            repo.media_dir, f"import_{uuid.uuid4().hex}.part"
        )
        staged_path.parent.mkdir(parents=True, exist_ok=True)
        staged_path.write_bytes(file_bytes)
        _register_staged_import(
            StagedImport(
                token=staged_token,
                user_id=user_id,
                format_type="zcc",
                is_native=True,
                data_bytes=None,
                staged_file_path=staged_path,
                requires_password=True,
                created_at_epoch=time.time(),
                parsed_payload={},
            )
        )
        return ImportInspectResponse(
            is_native=True,
            format_type="zcc",
            staged_token=staged_token,
            requires_password=True,
        )

    if file_bytes.startswith(b"PK\x03\x04"):
        return _inspect_zcc_archive(
            repo, source=file_bytes, user_id=user_id, staged_token=staged_token
        )

    max_card_bytes = resolve_import_export_limit(
        "MAX_CARD_IMPORT_BYTES", DEFAULT_MAX_CARD_IMPORT_BYTES
    )
    if len(file_bytes) > max_card_bytes:
        max_mb = max_card_bytes // (1024 * 1024)
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded character card exceeds maximum allowed size ({max_mb} MB).",
        )

    try:
        pkg = extract_card_from_bytes(file_bytes, filename=filename)
        fmt = "sillytavern_png" if file_bytes.startswith(b"\x89PNG") else "sillytavern_json"
        _register_staged_import(
            StagedImport(
                token=staged_token,
                user_id=user_id,
                format_type=fmt,
                is_native=False,
                data_bytes=file_bytes,
                created_at_epoch=time.time(),
                parsed_payload={
                    "name": pkg.card.name,
                    "description": pkg.card.description,
                    "creator_notes": pkg.card.creator_notes,
                },
            )
        )
        return ImportInspectResponse(
            is_native=False,
            format_type=fmt,
            staged_token=staged_token,
            characters=[
                EntitySummary(
                    id="draft_st",
                    name=pkg.card.name or "SillyTavern Character",
                    tagline=pkg.card.creator_notes or pkg.card.description[:80],
                    category="character",
                )
            ],
            manifest=None,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.debug("Not a SillyTavern card: %s", sanitize_log_value(exc))

    raise HTTPException(
        status_code=400,
        detail="Unrecognized file format. Please upload a .zcc archive, .zip package, or SillyTavern character card (.png / .json).",
    )
