"""Archive ZIP safety guards, upload staging registry, and video staging helpers."""

from __future__ import annotations

import io
import os
import sys
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.security.media_path import safe_resolve_staging_file_path
from app.services.video_processor import VideoProbeMetadata, cleanup_staging_paths, probe_video_file

FACADE_MODULE_NAME = "app.services.import_export_service"

DEFAULT_MAX_TOTAL_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
DEFAULT_MAX_ZIP_ENTRIES = 500
DEFAULT_STAGED_IMPORT_TTL_SECONDS = 1800
DEFAULT_MAX_CARD_IMPORT_BYTES = 20 * 1024 * 1024
DEFAULT_MAX_IMPORT_UPLOAD_MB = 100
DEFAULT_MAX_STAGED_IMPORTS_PER_USER = 3
DEFAULT_MAX_STAGED_IMPORTS_GLOBAL = 20
DEFAULT_MAX_STAGED_DISK_BYTES_GLOBAL = 256 * 1024 * 1024
DEFAULT_MAX_STAGED_RAM_BYTES_GLOBAL = 32 * 1024 * 1024


def resolve_import_export_limit(name: str, default: int) -> int:
    """Resolve a staging safety limit from ``app.services.import_export_service`` at call time."""
    facade_mod = sys.modules.get(FACADE_MODULE_NAME)
    if facade_mod is not None and hasattr(facade_mod, name):
        return int(getattr(facade_mod, name))
    return default


def get_max_import_upload_bytes() -> int:
    """Return compressed/raw upload byte ceiling for /api/import/inspect."""
    default_mb = resolve_import_export_limit(
        "DEFAULT_MAX_IMPORT_UPLOAD_MB", DEFAULT_MAX_IMPORT_UPLOAD_MB
    )
    raw = os.environ.get("CYBERCANTINA_MAX_IMPORT_UPLOAD_MB", "").strip()
    if raw:
        try:
            mb = int(raw)
        except ValueError:
            mb = default_mb
    else:
        mb = default_mb
    clamped_mb = max(1, min(mb, 1024))
    return clamped_mb * 1024 * 1024


@dataclass
class StagedImport:
    """Metadata and payload handles for a staged upload awaiting unlock or commit."""

    token: str
    user_id: str
    format_type: str
    is_native: bool
    data_bytes: bytes | None
    created_at_epoch: float
    parsed_payload: dict[str, Any]
    staged_file_path: Path | None = None
    requires_password: bool = False
    decrypted_file_path: Path | None = None
    in_progress: bool = False


_staged_imports: dict[str, StagedImport] = {}
_staged_imports_lock = threading.Lock()


def _staged_entry_disk_bytes(entry: StagedImport) -> int:
    total = 0
    for p in (entry.staged_file_path, entry.decrypted_file_path):
        if p is None:
            continue
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            continue
    return total


def _cleanup_staged_entry_paths(entry: StagedImport | None) -> None:
    if entry is None:
        return
    paths = [p for p in (entry.staged_file_path, entry.decrypted_file_path) if p is not None]
    if paths:
        cleanup_staging_paths(*paths)


def _staged_entry_ram_bytes(entry: StagedImport) -> int:
    return len(entry.data_bytes) if entry.data_bytes is not None else 0


def _cleanup_expired_staged_imports_locked(now: float | None = None) -> None:
    ttl_seconds = resolve_import_export_limit(
        "STAGED_IMPORT_TTL_SECONDS", DEFAULT_STAGED_IMPORT_TTL_SECONDS
    )
    ts = now if now is not None else time.time()
    expired = [k for k, v in _staged_imports.items() if ts - v.created_at_epoch > ttl_seconds]
    for k in expired:
        entry = _staged_imports.pop(k, None)
        _cleanup_staged_entry_paths(entry)


def _cleanup_expired_staged_imports() -> None:
    with _staged_imports_lock:
        _cleanup_expired_staged_imports_locked()


def _register_staged_import(entry: StagedImport) -> None:
    """Store a staged import under per-user FIFO eviction and global disk/RAM caps."""
    max_per_user = resolve_import_export_limit(
        "MAX_STAGED_IMPORTS_PER_USER", DEFAULT_MAX_STAGED_IMPORTS_PER_USER
    )
    max_global = resolve_import_export_limit(
        "MAX_STAGED_IMPORTS_GLOBAL", DEFAULT_MAX_STAGED_IMPORTS_GLOBAL
    )
    max_disk = resolve_import_export_limit(
        "MAX_STAGED_DISK_BYTES_GLOBAL", DEFAULT_MAX_STAGED_DISK_BYTES_GLOBAL
    )
    max_ram = resolve_import_export_limit(
        "MAX_STAGED_RAM_BYTES_GLOBAL", DEFAULT_MAX_STAGED_RAM_BYTES_GLOBAL
    )
    incoming_disk = _staged_entry_disk_bytes(entry)
    incoming_ram = _staged_entry_ram_bytes(entry)
    with _staged_imports_lock:
        _cleanup_expired_staged_imports_locked()

        user_entries = sorted(
            (v for v in _staged_imports.values() if v.user_id == entry.user_id),
            key=lambda item: item.created_at_epoch,
        )
        while len(user_entries) >= max_per_user:
            oldest = user_entries.pop(0)
            popped = _staged_imports.pop(oldest.token, None)
            _cleanup_staged_entry_paths(popped)

        total_disk = sum(_staged_entry_disk_bytes(v) for v in _staged_imports.values()) + incoming_disk
        total_ram = sum(_staged_entry_ram_bytes(v) for v in _staged_imports.values()) + incoming_ram
        if len(_staged_imports) >= max_global or total_disk > max_disk or total_ram > max_ram:
            _cleanup_staged_entry_paths(entry)
            raise HTTPException(
                status_code=503,
                detail="Too many pending import sessions are currently active. Please retry shortly.",
            )

        _staged_imports[entry.token] = entry


def clear_staged_imports() -> None:
    """Clear all staged imports and unlink any temporary staging files (for tests)."""
    with _staged_imports_lock:
        entries = list(_staged_imports.values())
        _staged_imports.clear()
    for entry in entries:
        _cleanup_staged_entry_paths(entry)


def _open_safe_zip(source: bytes | Path) -> zipfile.ZipFile:
    """Validate archive integrity, total size, entry count, and path traversal safety."""
    max_entries = resolve_import_export_limit("MAX_ZIP_ENTRIES", DEFAULT_MAX_ZIP_ENTRIES)
    max_bytes = resolve_import_export_limit(
        "MAX_TOTAL_UNCOMPRESSED_BYTES", DEFAULT_MAX_TOTAL_UNCOMPRESSED_BYTES
    )
    try:
        zf = zipfile.ZipFile(source, "r") if isinstance(source, Path) else zipfile.ZipFile(io.BytesIO(source), "r")
    except zipfile.BadZipFile as exc:
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid ZIP archive.") from exc

    infolist = zf.infolist()
    if len(infolist) > max_entries:
        zf.close()
        raise HTTPException(
            status_code=400,
            detail=f"Archive contains too many entries ({len(infolist)} > {max_entries}).",
        )

    total_size = sum(info.file_size for info in infolist)
    if total_size > max_bytes:
        zf.close()
        raise HTTPException(
            status_code=400,
            detail=f"Uncompressed archive exceeds size limit ({total_size} bytes > {max_bytes} bytes).",
        )

    for info in infolist:
        norm_name = info.filename.replace("\\", "/")
        if (
            norm_name.startswith("/")
            or Path(info.filename).is_absolute()
            or ".." in norm_name.split("/")
        ):
            zf.close()
            raise HTTPException(
                status_code=400,
                detail=f"Archive contains illegal path traversal member: '{info.filename}'.",
            )

    return zf


def read_zip_member_bounded(
    zf: zipfile.ZipFile,
    member_name: str,
    *,
    max_bytes: int,
    budget_remaining: list[int] | None = None,
) -> bytes:
    """Stream a ZIP member in 64 KB chunks enforcing per-member and cumulative archive byte limits."""
    info = zf.getinfo(member_name)
    buf = bytearray()
    with zf.open(info, "r") as src_f:
        while True:
            chunk = src_f.read(65536)
            if not chunk:
                break
            if len(buf) + len(chunk) > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail="Archive entry exceeds maximum allowed uncompressed size.",
                )
            if budget_remaining is not None:
                if budget_remaining[0] - len(chunk) < 0:
                    raise HTTPException(
                        status_code=413,
                        detail="Uncompressed archive exceeds maximum allowed size.",
                    )
                budget_remaining[0] -= len(chunk)
            buf.extend(chunk)
    return bytes(buf)


_read_zip_member_bounded = read_zip_member_bounded


def _safe_zip_read(zip_bytes: bytes) -> zipfile.ZipFile:
    return _open_safe_zip(zip_bytes)


def _resolve_zip_member(rel_path: Any, zip_names: set[str]) -> str | None:
    """Resolve a JSON media reference against ZIP archive entry names."""
    if not isinstance(rel_path, str) or not rel_path:
        return None
    if rel_path in zip_names:
        return rel_path
    normalized = rel_path.replace("\\", "/").lstrip("/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    if normalized in zip_names:
        return normalized
    return None


def _extract_zip_video_to_staging(
    zf: zipfile.ZipFile,
    member_name: str,
    *,
    media_dir: str | Path,
    max_bytes: int,
    budget_remaining: list[int] | None = None,
) -> tuple[Path, VideoProbeMetadata]:
    """Stream a .zcc video entry in 64 KB chunks to .staging/, enforce max_bytes, and probe."""
    info = zf.getinfo(member_name)
    max_mb = max_bytes / (1024 * 1024)
    if int(info.file_size or 0) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Imported video '{Path(member_name).name}' exceeds the maximum allowed upload size ({max_mb:.1f} MB).",
        )
    staged_path = safe_resolve_staging_file_path(media_dir, f"zcc_vid_{uuid.uuid4().hex}.part")
    staged_path.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    try:
        with zf.open(info, "r") as src_f, staged_path.open("wb") as dst_f:
            while True:
                chunk = src_f.read(65536)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Imported video '{Path(member_name).name}' exceeds the maximum allowed upload size ({max_mb:.1f} MB).",
                    )
                if budget_remaining is not None:
                    if budget_remaining[0] - len(chunk) < 0:
                        raise HTTPException(
                            status_code=413,
                            detail="Uncompressed archive exceeds maximum allowed size.",
                        )
                    budget_remaining[0] -= len(chunk)
                dst_f.write(chunk)
        probe = probe_video_file(staged_path)
        return staged_path, probe
    except BaseException:
        cleanup_staging_paths(staged_path)
        raise
