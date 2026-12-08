"""User UI theme library CRUD, active selection, and background asset refcounting."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Iterable
from typing import Any

from app.db.repos.base import utc_now_iso
from app.db.repos.media_assets import build_asset_url
from app.errors import DomainBadRequestError
from app.schemas.theme import (
    BUILTIN_THEMES,
    DEFAULT_THEME_ID,
    MAX_CUSTOM_THEMES_PER_USER,
    THEME_BACKGROUND_SLOTS,
    ThemeBackgroundSlot,
    ThemeConfig,
    ThemeRecord,
    get_builtin_theme,
    sanitize_plain_label,
)


def _extract_slot_asset_ids(config_dict: dict[str, Any]) -> set[str]:
    bgs = config_dict.get("backgrounds")
    if not isinstance(bgs, dict):
        return set()
    ids: set[str] = set()
    for slot in THEME_BACKGROUND_SLOTS:
        slot_cfg = bgs.get(slot)
        if isinstance(slot_cfg, dict):
            aid = slot_cfg.get("image_asset_id")
            if isinstance(aid, str) and aid.strip():
                ids.add(aid.strip())
    return ids


def _hydrate_theme_config(raw_config: dict[str, Any]) -> ThemeConfig:
    cfg = ThemeConfig.model_validate(raw_config)
    for slot in THEME_BACKGROUND_SLOTS:
        slot_cfg = getattr(cfg.backgrounds, slot)
        slot_cfg.image_url = (
            build_asset_url(slot_cfg.image_asset_id) if slot_cfg.image_asset_id else None
        )
    return cfg


def _strip_runtime_urls_for_storage(cfg: ThemeConfig) -> dict[str, Any]:
    data = cfg.model_dump()
    bgs = data.get("backgrounds", {})
    for slot in THEME_BACKGROUND_SLOTS:
        if isinstance(bgs.get(slot), dict):
            bgs[slot]["image_url"] = None
    return data


def _row_to_theme_record(row: sqlite3.Row) -> ThemeRecord:
    raw = json.loads(row["config_json"] or "{}")
    cfg = _hydrate_theme_config(raw)
    return ThemeRecord(
        id=str(row["id"]),
        name=str(row["name"]),
        description=str(row["description"] or ""),
        is_builtin=False,
        config=cfg,
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


class ThemesMixin:
    """Repository operations for per-user custom UI themes and theme background media."""

    def count_theme_asset_references(
        self,
        owner_id: str,
        asset_id: str,
        *,
        conn: sqlite3.Connection | None = None,
    ) -> int:
        """Count how many background slots across all custom themes owned by owner_id reference asset_id."""
        if not asset_id:
            return 0
        own_conn = conn is None
        c = conn if conn is not None else self._connect()
        try:
            rows = c.execute(
                "SELECT config_json FROM user_themes WHERE owner_id = ?",
                (owner_id,),
            ).fetchall()
            count = 0
            for row in rows:
                try:
                    raw = json.loads(row["config_json"] or "{}")
                except (ValueError, TypeError):
                    continue
                bgs = raw.get("backgrounds")
                if not isinstance(bgs, dict):
                    continue
                for slot in THEME_BACKGROUND_SLOTS:
                    slot_cfg = bgs.get(slot)
                    if isinstance(slot_cfg, dict) and slot_cfg.get("image_asset_id") == asset_id:
                        count += 1
            return count
        finally:
            if own_conn:
                c.close()

    def _cleanup_unreferenced_theme_assets_conn(
        self,
        conn: sqlite3.Connection,
        owner_id: str,
        asset_ids: Iterable[str],
    ) -> list[dict[str, Any]]:
        """Delete media_assets rows for unreferenced theme assets and return rows to unlink after commit."""
        unlinked_rows: list[dict[str, Any]] = []
        for aid in sorted({a for a in asset_ids if a}):
            if self.count_theme_asset_references(owner_id, aid, conn=conn) > 0:
                continue
            row = conn.execute(
                """
                SELECT * FROM media_assets
                WHERE id = ? AND owner_id = ? AND entity_scope = 'theme' AND is_public = 0
                """,
                (aid, owner_id),
            ).fetchone()
            if row:
                unlinked_rows.append(dict(row))
                conn.execute(
                    "DELETE FROM media_assets WHERE id = ? AND owner_id = ? AND entity_scope = 'theme' AND is_public = 0",
                    (aid, owner_id),
                )
        return unlinked_rows

    def get_active_theme_id(self, user_id: str) -> str:
        """Return the caller's active theme ID, falling back to DEFAULT_THEME_ID if missing/deleted."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT active_theme_id FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if not row:
                return DEFAULT_THEME_ID
            active_id = str(row["active_theme_id"] or DEFAULT_THEME_ID)
            if get_builtin_theme(active_id) is not None:
                return active_id
            exists = conn.execute(
                "SELECT 1 FROM user_themes WHERE id = ? AND owner_id = ?",
                (active_id, user_id),
            ).fetchone()
            return active_id if exists else DEFAULT_THEME_ID
        finally:
            conn.close()

    def list_user_themes(self, user_id: str) -> list[ThemeRecord]:
        """Return the 3 immutable built-in presets followed by the user's saved custom themes."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT id, owner_id, name, description, config_json, created_at, updated_at
                FROM user_themes
                WHERE owner_id = ?
                ORDER BY updated_at DESC, created_at DESC
                """,
                (user_id,),
            ).fetchall()
        finally:
            conn.close()

        themes = [t.model_copy(deep=True) for t in BUILTIN_THEMES]
        for row in rows:
            themes.append(_row_to_theme_record(row))
        return themes

    def get_user_theme(self, user_id: str, theme_id: str) -> ThemeRecord:
        """Return a built-in preset or user-owned custom theme, raising KeyError if not found."""
        builtin = get_builtin_theme(theme_id)
        if builtin is not None:
            return builtin
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT id, owner_id, name, description, config_json, created_at, updated_at
                FROM user_themes
                WHERE id = ? AND owner_id = ?
                """,
                (theme_id, user_id),
            ).fetchone()
            if not row:
                raise KeyError(f"Theme '{theme_id}' not found")
            return _row_to_theme_record(row)
        finally:
            conn.close()

    def set_active_theme_id(self, user_id: str, theme_id: str) -> str:
        """Activate a built-in or user-owned custom theme for user_id."""
        # Validate existence/ownership first
        self.get_user_theme(user_id, theme_id)
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE users SET active_theme_id = ? WHERE id = ?",
                (theme_id, user_id),
            )
            conn.commit()
            return theme_id
        finally:
            conn.close()

    def create_user_theme(
        self,
        user_id: str,
        *,
        name: str,
        description: str = "",
        config: ThemeConfig,
        activate: bool = False,
        theme_id: str | None = None,
    ) -> ThemeRecord:
        """Create a new custom theme owned by user_id, verifying any referenced theme asset ownership."""
        clean_name = sanitize_plain_label(name)[:60]
        if not clean_name:
            raise DomainBadRequestError("Theme name cannot be empty.")
        clean_desc = sanitize_plain_label(description)[:200]
        tid = theme_id or f"thm_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()

        conn = self._connect()
        try:
            count_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM user_themes WHERE owner_id = ?",
                (user_id,),
            ).fetchone()
            if int(count_row["cnt"] or 0) >= MAX_CUSTOM_THEMES_PER_USER:
                raise DomainBadRequestError(
                    f"Maximum of {MAX_CUSTOM_THEMES_PER_USER} custom themes reached."
                )

            sanitized_cfg = config.model_copy(deep=True)
            for slot in THEME_BACKGROUND_SLOTS:
                slot_cfg = getattr(sanitized_cfg.backgrounds, slot)
                slot_cfg.image_url = None
                if slot_cfg.image_asset_id:
                    asset_ok = conn.execute(
                        """
                        SELECT 1 FROM media_assets
                        WHERE id = ? AND owner_id = ? AND entity_scope = 'theme' AND is_public = 0
                        """,
                        (slot_cfg.image_asset_id, user_id),
                    ).fetchone()
                    if not asset_ok:
                        slot_cfg.image_asset_id = None

            stored_json = json.dumps(_strip_runtime_urls_for_storage(sanitized_cfg))
            conn.execute(
                """
                INSERT INTO user_themes (id, owner_id, name, description, config_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (tid, user_id, clean_name, clean_desc, stored_json, now, now),
            )
            if activate:
                conn.execute(
                    "UPDATE users SET active_theme_id = ? WHERE id = ?",
                    (tid, user_id),
                )
            conn.commit()
        finally:
            conn.close()

        return self.get_user_theme(user_id, tid)

    def duplicate_theme(
        self,
        user_id: str,
        source_theme_id: str,
        *,
        name: str | None = None,
        activate: bool = False,
    ) -> ThemeRecord:
        """Clone a built-in or user-owned theme into a new persisted custom theme (sharing owned media refs)."""
        source = self.get_user_theme(user_id, source_theme_id)
        sanitized_override = sanitize_plain_label(name) if isinstance(name, str) else ""
        copy_name = (sanitized_override if sanitized_override else f"{source.name[:53]} (Copy)")[:60]
        return self.create_user_theme(
            user_id,
            name=copy_name,
            description=source.description,
            config=source.config,
            activate=activate,
        )

    def update_user_theme(
        self,
        user_id: str,
        theme_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        config: ThemeConfig | None = None,
        allow_asset_replace: bool = False,
    ) -> ThemeRecord:
        """Update a user-owned custom theme while keeping server-owned per-slot image_asset_id intact by default."""
        if get_builtin_theme(theme_id) is not None:
            raise PermissionError("Built-in themes cannot be modified; duplicate to customize.")

        now = utc_now_iso()
        unlinked_assets: list[dict[str, Any]] = []
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM user_themes WHERE id = ? AND owner_id = ?",
                (theme_id, user_id),
            ).fetchone()
            if not row:
                raise KeyError(f"Theme '{theme_id}' not found")

            existing_cfg = ThemeConfig.model_validate(json.loads(row["config_json"] or "{}"))
            outgoing_asset_ids = _extract_slot_asset_ids(existing_cfg.model_dump())

            sanitized_name = sanitize_plain_label(name)[:60] if isinstance(name, str) else ""
            if isinstance(name, str) and not sanitized_name:
                raise DomainBadRequestError("Theme name cannot be empty.")
            new_name = sanitized_name if sanitized_name else str(row["name"])
            new_desc = (
                sanitize_plain_label(description)[:200]
                if description is not None
                else str(row["description"] or "")
            )

            if config is not None:
                merged_cfg = config.model_copy(deep=True)
                for slot in THEME_BACKGROUND_SLOTS:
                    new_slot = getattr(merged_cfg.backgrounds, slot)
                    old_slot = getattr(existing_cfg.backgrounds, slot)
                    new_slot.image_url = None
                    if not allow_asset_replace:
                        # Server-owned image_asset_id: PUT never attaches/detaches media assets
                        new_slot.image_asset_id = old_slot.image_asset_id
                    elif new_slot.image_asset_id:
                        asset_ok = conn.execute(
                            """
                            SELECT 1 FROM media_assets
                            WHERE id = ? AND owner_id = ? AND entity_scope = 'theme' AND is_public = 0
                            """,
                            (new_slot.image_asset_id, user_id),
                        ).fetchone()
                        if not asset_ok:
                            new_slot.image_asset_id = None
            else:
                merged_cfg = existing_cfg

            conn.execute(
                """
                UPDATE user_themes
                SET name = ?, description = ?, config_json = ?, updated_at = ?
                WHERE id = ? AND owner_id = ?
                """,
                (
                    new_name,
                    new_desc,
                    json.dumps(_strip_runtime_urls_for_storage(merged_cfg)),
                    now,
                    theme_id,
                    user_id,
                ),
            )
            if allow_asset_replace:
                new_asset_ids = _extract_slot_asset_ids(merged_cfg.model_dump())
                removed = outgoing_asset_ids - new_asset_ids
                if removed:
                    unlinked_assets = self._cleanup_unreferenced_theme_assets_conn(
                        conn, user_id, removed
                    )
            conn.commit()
        finally:
            conn.close()

        for asset_row in unlinked_assets:
            self._unlink_asset_file(asset_row)

        return self.get_user_theme(user_id, theme_id)

    def delete_user_theme(self, user_id: str, theme_id: str) -> bool:
        """Delete a user-owned custom theme, reset active_theme_id if active, and clean unreferenced assets."""
        if get_builtin_theme(theme_id) is not None:
            raise PermissionError("Built-in themes cannot be deleted.")

        unlinked_assets: list[dict[str, Any]] = []
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT config_json FROM user_themes WHERE id = ? AND owner_id = ?",
                (theme_id, user_id),
            ).fetchone()
            if not row:
                return False

            raw_cfg = json.loads(row["config_json"] or "{}")
            candidate_asset_ids = _extract_slot_asset_ids(raw_cfg)

            conn.execute(
                "DELETE FROM user_themes WHERE id = ? AND owner_id = ?",
                (theme_id, user_id),
            )
            conn.execute(
                "UPDATE users SET active_theme_id = ? WHERE id = ? AND active_theme_id = ?",
                (DEFAULT_THEME_ID, user_id, theme_id),
            )
            if candidate_asset_ids:
                unlinked_assets = self._cleanup_unreferenced_theme_assets_conn(
                    conn, user_id, candidate_asset_ids
                )
            conn.commit()
        finally:
            conn.close()

        for asset_row in unlinked_assets:
            self._unlink_asset_file(asset_row)
        return True

    def set_theme_background_asset(
        self,
        user_id: str,
        theme_id: str,
        slot: ThemeBackgroundSlot,
        *,
        asset_id: str,
        filename: str,
        mime_type: str,
        byte_size: int,
    ) -> ThemeRecord:
        """Register a theme_bg media_assets row, attach it to slot, and clean up unreferenced prior asset."""
        if get_builtin_theme(theme_id) is not None:
            raise PermissionError("Built-in themes cannot be modified.")

        now = utc_now_iso()
        unlinked_assets: list[dict[str, Any]] = []
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT config_json FROM user_themes WHERE id = ? AND owner_id = ?",
                (theme_id, user_id),
            ).fetchone()
            if not row:
                raise KeyError(f"Theme '{theme_id}' not found")

            cfg = ThemeConfig.model_validate(json.loads(row["config_json"] or "{}"))
            slot_cfg = getattr(cfg.backgrounds, slot)
            old_asset_id = slot_cfg.image_asset_id

            conn.execute(
                """
                INSERT INTO media_assets (
                    id, owner_id, entity_scope, media_type, role, filename, label,
                    mime_type, byte_size, is_public, seed_key, parent_image_id, created_at
                )
                VALUES (?, ?, 'theme', 'image', 'theme_bg', ?, ?, ?, ?, 0, NULL, NULL, ?)
                """,
                (asset_id, user_id, filename, f"Theme {slot}", mime_type, byte_size, now),
            )

            slot_cfg.image_asset_id = asset_id
            slot_cfg.image_url = None
            conn.execute(
                "UPDATE user_themes SET config_json = ?, updated_at = ? WHERE id = ? AND owner_id = ?",
                (json.dumps(_strip_runtime_urls_for_storage(cfg)), now, theme_id, user_id),
            )

            if old_asset_id and old_asset_id != asset_id:
                unlinked_assets = self._cleanup_unreferenced_theme_assets_conn(
                    conn, user_id, [old_asset_id]
                )
            conn.commit()
        finally:
            conn.close()

        for asset_row in unlinked_assets:
            self._unlink_asset_file(asset_row)

        return self.get_user_theme(user_id, theme_id)

    def clear_theme_background_asset(
        self,
        user_id: str,
        theme_id: str,
        slot: ThemeBackgroundSlot,
    ) -> ThemeRecord:
        """Clear a custom theme background slot back to fallback color and reclaim unreferenced asset."""
        if get_builtin_theme(theme_id) is not None:
            raise PermissionError("Built-in themes cannot be modified.")

        now = utc_now_iso()
        unlinked_assets: list[dict[str, Any]] = []
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT config_json FROM user_themes WHERE id = ? AND owner_id = ?",
                (theme_id, user_id),
            ).fetchone()
            if not row:
                raise KeyError(f"Theme '{theme_id}' not found")

            cfg = ThemeConfig.model_validate(json.loads(row["config_json"] or "{}"))
            slot_cfg = getattr(cfg.backgrounds, slot)
            old_asset_id = slot_cfg.image_asset_id
            slot_cfg.image_asset_id = None
            slot_cfg.image_url = None

            conn.execute(
                "UPDATE user_themes SET config_json = ?, updated_at = ? WHERE id = ? AND owner_id = ?",
                (json.dumps(_strip_runtime_urls_for_storage(cfg)), now, theme_id, user_id),
            )
            if old_asset_id:
                unlinked_assets = self._cleanup_unreferenced_theme_assets_conn(
                    conn, user_id, [old_asset_id]
                )
            conn.commit()
        finally:
            conn.close()

        for asset_row in unlinked_assets:
            self._unlink_asset_file(asset_row)

        return self.get_user_theme(user_id, theme_id)
