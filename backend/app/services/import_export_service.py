"""Facade for packaging, inspecting, and ingesting CyberCantina archives (.zcc)."""

from __future__ import annotations

from app.services.zcc.exporter import (  # noqa: F401
    build_campaign_zcc_export_to_file,
    build_zcc_export,
    build_zcc_export_to_file,
)
from app.services.zcc.importer import commit_staged_import  # noqa: F401
from app.services.zcc.inspector import (  # noqa: F401
    _inspect_zcc_archive,
    inspect_uploaded_file,
    inspect_uploaded_path,
    unlock_staged_import,
)
from app.services.zcc.media_and_serialization import (  # noqa: F401
    _count_zcc_media,
    _extract_character_unsupported_fields,
    _extract_persona_unsupported_fields,
    _find_matching_user_theme,
    _format_unsupported_fields_warning,
    _resolve_local_media_disk_path,
    _serialize_persona_for_zcc,
    _serialize_theme_for_zcc,
    _serialize_world_for_zcc,
    _stage_entity_image_and_optional_video,
)
from app.services.zcc.staging import (  # noqa: F401
    DEFAULT_MAX_CARD_IMPORT_BYTES,
    DEFAULT_MAX_IMPORT_UPLOAD_MB,
    DEFAULT_MAX_STAGED_DISK_BYTES_GLOBAL,
    DEFAULT_MAX_STAGED_IMPORTS_GLOBAL,
    DEFAULT_MAX_STAGED_IMPORTS_PER_USER,
    DEFAULT_MAX_STAGED_RAM_BYTES_GLOBAL,
    DEFAULT_MAX_TOTAL_UNCOMPRESSED_BYTES,
    DEFAULT_MAX_ZIP_ENTRIES,
    DEFAULT_STAGED_IMPORT_TTL_SECONDS,
    StagedImport,
    _cleanup_expired_staged_imports,
    _cleanup_expired_staged_imports_locked,
    _cleanup_staged_entry_paths,
    _extract_zip_video_to_staging,
    _open_safe_zip,
    _register_staged_import,
    _resolve_zip_member,
    _safe_zip_read,
    _staged_entry_disk_bytes,
    _staged_entry_ram_bytes,
    _staged_imports,
    _staged_imports_lock,
    clear_staged_imports,
    get_max_import_upload_bytes,
)

# Safety limits for ZIP decompression, upload staging, and memory bounds
# (Kept on the facade module so tests can monkeypatch import_export_service.<CONST> dynamically.)
MAX_TOTAL_UNCOMPRESSED_BYTES = DEFAULT_MAX_TOTAL_UNCOMPRESSED_BYTES
MAX_ZIP_ENTRIES = DEFAULT_MAX_ZIP_ENTRIES
STAGED_IMPORT_TTL_SECONDS = DEFAULT_STAGED_IMPORT_TTL_SECONDS
MAX_CARD_IMPORT_BYTES = DEFAULT_MAX_CARD_IMPORT_BYTES
DEFAULT_MAX_IMPORT_UPLOAD_MB = DEFAULT_MAX_IMPORT_UPLOAD_MB
MAX_STAGED_IMPORTS_PER_USER = DEFAULT_MAX_STAGED_IMPORTS_PER_USER
MAX_STAGED_IMPORTS_GLOBAL = DEFAULT_MAX_STAGED_IMPORTS_GLOBAL
MAX_STAGED_DISK_BYTES_GLOBAL = DEFAULT_MAX_STAGED_DISK_BYTES_GLOBAL
MAX_STAGED_RAM_BYTES_GLOBAL = DEFAULT_MAX_STAGED_RAM_BYTES_GLOBAL
