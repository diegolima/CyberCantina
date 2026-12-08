"""Prompt preset CRUD (sparse preset overrides) and policy-aware effective prompt resolution."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Callable

from app.config import settings
from app.db.connection import ConnectionManager
from app.db.repos.base import utc_now_iso
from app.errors import DomainBadRequestError, DomainForbiddenError
from app.prompts import (
    FACTORY_DEFAULT_PROMPTS,
    PRESET_FACTORY_DEFAULT_PROMPTS,
    PRESET_PROMPT_KEYS,
    SYSTEM_PROMPT_KEYS,
    get_prompt_category,
    is_preset_prompt_key,
)
from app.schemas.auth import UserModelSettingsPayload
from app.schemas.prompt import PromptPresetRecord, SystemPromptOverrideRecord
from app.schemas.turn import CampaignRecord

_PRESET_KEY_SET: frozenset[str] = frozenset(PRESET_PROMPT_KEYS)
_SYSTEM_KEY_SET: frozenset[str] = frozenset(SYSTEM_PROMPT_KEYS)


def _compact_preset_prompts(
    prompts: dict[str, str] | None,
    *,
    strict: bool = True,
) -> dict[str, str]:
    """Validate preset prompt keys and drop entries equal to factory defaults."""
    if not prompts:
        return {}
    compacted: dict[str, str] = {}
    for key, val in prompts.items():
        if not is_preset_prompt_key(key):
            if strict:
                raise DomainBadRequestError(
                    f"Prompt key '{key}' is not customizable in Prompt Presets."
                )
            continue
        if not isinstance(val, str):
            if strict:
                raise DomainBadRequestError(f"Prompt template for '{key}' must be a string.")
            continue
        if val != PRESET_FACTORY_DEFAULT_PROMPTS[key]:
            compacted[key] = val
    return compacted


def _row_to_preset_record(
    row: sqlite3.Row,
    *,
    disallowed_categories: set[str] | None = None,
) -> PromptPresetRecord:
    raw_dict = json.loads(row["prompts_json"] or "{}")
    if not isinstance(raw_dict, dict):
        raw_dict = {}
    sparse = _compact_preset_prompts(raw_dict, strict=False)
    merged = {**PRESET_FACTORY_DEFAULT_PROMPTS, **sparse}
    overridden_keys = sorted(sparse.keys())
    is_builtin = bool(row["is_builtin"])
    inactive_keys = (
        sorted(
            key
            for key in overridden_keys
            if (get_prompt_category(key) or "") in disallowed_categories
        )
        if (not is_builtin and disallowed_categories)
        else []
    )
    return PromptPresetRecord(
        id=row["id"],
        owner_id=row["owner_id"],
        name=row["name"],
        description=row["description"] or "",
        is_builtin=is_builtin,
        prompts=merged,
        overridden_keys=overridden_keys,
        inactive_keys=inactive_keys,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class PromptPresetsRepo:
    """Composed sub-repository for prompt preset CRUD and effective prompt resolution."""

    def __init__(
        self,
        db: ConnectionManager,
        *,
        get_campaign: Callable[[str], CampaignRecord],
        get_user_model_settings: Callable[[str], UserModelSettingsPayload | None],
        list_system_prompt_overrides: Callable[[], dict[str, SystemPromptOverrideRecord]],
    ) -> None:
        self.db = db
        self._get_campaign = get_campaign
        self._get_user_model_settings = get_user_model_settings
        self._list_system_prompt_overrides = list_system_prompt_overrides

    def list_prompt_presets(
        self,
        user_id: str | None = None,
        *,
        disallowed_categories: set[str] | None = None,
    ) -> list[PromptPresetRecord]:
        """List all available prompt presets (built-in system presets plus user-owned presets)."""
        with self.db.connection() as conn:
            if user_id:
                rows = conn.execute(
                    """
                    SELECT id, owner_id, name, description, is_builtin, prompts_json, created_at, updated_at
                    FROM prompt_presets
                    WHERE owner_id IS NULL OR owner_id = ?
                    ORDER BY is_builtin DESC, name ASC
                    """,
                    (user_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, owner_id, name, description, is_builtin, prompts_json, created_at, updated_at
                    FROM prompt_presets
                    WHERE owner_id IS NULL
                    ORDER BY is_builtin DESC, name ASC
                    """
                ).fetchall()

            return [
                _row_to_preset_record(r, disallowed_categories=disallowed_categories)
                for r in rows
            ]

    def get_prompt_preset(
        self,
        preset_id: str,
        *,
        disallowed_categories: set[str] | None = None,
    ) -> PromptPresetRecord | None:
        """Fetch a single prompt preset by ID, populated with merged preset fallback prompts."""
        with self.db.connection() as conn:
            r = conn.execute(
                """
                SELECT id, owner_id, name, description, is_builtin, prompts_json, created_at, updated_at
                FROM prompt_presets
                WHERE id = ?
                """,
                (preset_id,),
            ).fetchone()
            if not r:
                return None
            return _row_to_preset_record(r, disallowed_categories=disallowed_categories)

    def create_prompt_preset(
        self,
        *,
        owner_id: str | None,
        name: str,
        description: str = "",
        prompts: dict[str, str] | None = None,
        is_builtin: bool = False,
        preset_id: str | None = None,
    ) -> PromptPresetRecord:
        """Create a new custom prompt preset storing sparse preset overrides."""
        pid = preset_id or f"preset_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        sparse = _compact_preset_prompts(prompts, strict=True)
        stored_dict = (
            {**PRESET_FACTORY_DEFAULT_PROMPTS, **sparse} if is_builtin else sparse
        )
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO prompt_presets (id, owner_id, name, description, is_builtin, prompts_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    owner_id,
                    name,
                    description,
                    1 if is_builtin else 0,
                    json.dumps(stored_dict),
                    now,
                    now,
                ),
            )

        return PromptPresetRecord(
            id=pid,
            owner_id=owner_id,
            name=name,
            description=description,
            is_builtin=is_builtin,
            prompts={**PRESET_FACTORY_DEFAULT_PROMPTS, **sparse},
            overridden_keys=sorted(sparse.keys()),
            inactive_keys=[],
            created_at=now,
            updated_at=now,
        )

    def update_prompt_preset(
        self,
        preset_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        prompts: dict[str, str] | None = None,
        user_id: str | None = None,
    ) -> PromptPresetRecord:
        """Update an existing custom prompt preset's metadata or sparse template overrides."""
        existing = self.get_prompt_preset(preset_id)
        if not existing:
            raise KeyError(f"Preset '{preset_id}' not found")
        if existing.is_builtin:
            raise DomainBadRequestError(
                "Built-in presets cannot be edited directly. Clone or create a new custom preset instead."
            )
        if user_id and existing.owner_id and existing.owner_id != user_id:
            raise DomainForbiddenError("Cannot modify a preset owned by another user.")

        new_name = name if name is not None else existing.name
        new_desc = description if description is not None else existing.description
        candidate_prompts = {
            k: existing.prompts[k]
            for k in existing.overridden_keys
            if k in existing.prompts
        }
        if prompts is not None:
            for k, v in prompts.items():
                if not is_preset_prompt_key(k):
                    raise DomainBadRequestError(
                        f"Prompt key '{k}' is not customizable in Prompt Presets."
                    )
                if not isinstance(v, str):
                    raise DomainBadRequestError(f"Prompt template for '{k}' must be a string.")
                candidate_prompts[k] = v

        sparse = _compact_preset_prompts(candidate_prompts, strict=True)
        now = utc_now_iso()

        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE prompt_presets
                SET name = ?, description = ?, prompts_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_name, new_desc, json.dumps(sparse), now, preset_id),
            )

        return PromptPresetRecord(
            id=preset_id,
            owner_id=existing.owner_id,
            name=new_name,
            description=new_desc,
            is_builtin=False,
            prompts={**PRESET_FACTORY_DEFAULT_PROMPTS, **sparse},
            overridden_keys=sorted(sparse.keys()),
            inactive_keys=[],
            created_at=existing.created_at,
            updated_at=now,
        )

    def delete_prompt_preset(self, preset_id: str, user_id: str | None = None) -> bool:
        """Delete a custom prompt preset. Built-in presets are protected."""
        existing = self.get_prompt_preset(preset_id)
        if not existing:
            return False
        if existing.is_builtin:
            raise DomainBadRequestError("Built-in system presets cannot be deleted.")
        if user_id and existing.owner_id and existing.owner_id != user_id:
            raise DomainForbiddenError("Cannot delete a preset owned by another user.")

        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE user_model_settings SET active_prompt_preset_id = NULL WHERE active_prompt_preset_id = ?",
                (preset_id,),
            )
            conn.execute(
                "UPDATE campaigns SET prompt_preset_id = NULL WHERE prompt_preset_id = ?",
                (preset_id,),
            )
            conn.execute("DELETE FROM prompt_presets WHERE id = ?", (preset_id,))
            return True

    def set_user_active_prompt_preset(
        self, user_id: str, preset_id: str | None
    ) -> None:
        """Set or clear the active prompt preset for a user without modifying other settings."""
        with self.db.transaction() as conn:
            now = utc_now_iso()
            conn.execute(
                """
                INSERT INTO user_model_settings (user_id, active_prompt_preset_id, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    active_prompt_preset_id = excluded.active_prompt_preset_id,
                    updated_at = excluded.updated_at
                """,
                (user_id, preset_id, now),
            )

    def reset_prompt_preset(
        self, preset_id: str, user_id: str | None = None
    ) -> PromptPresetRecord:
        """Reset a custom prompt preset's templates back to factory defaults (sparse empty)."""
        existing = self.get_prompt_preset(preset_id)
        if not existing:
            raise KeyError(f"Preset '{preset_id}' not found")
        if existing.is_builtin:
            raise DomainBadRequestError("Built-in presets cannot be reset.")
        if user_id and existing.owner_id and existing.owner_id != user_id:
            raise DomainForbiddenError("Cannot reset a preset owned by another user.")

        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE prompt_presets
                SET prompts_json = ?, updated_at = ?
                WHERE id = ?
                """,
                ("{}", now, preset_id),
            )

        return PromptPresetRecord(
            id=preset_id,
            owner_id=existing.owner_id,
            name=existing.name,
            description=existing.description,
            is_builtin=False,
            prompts=dict(PRESET_FACTORY_DEFAULT_PROMPTS),
            overridden_keys=[],
            inactive_keys=[],
            created_at=existing.created_at,
            updated_at=now,
        )

    def _resolve_is_admin(self, user_id: str | None, is_admin: bool | None) -> bool:
        if is_admin is not None:
            return is_admin
        if not user_id:
            return True
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT role FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if not row:
                return False
            return row["role"] == "admin"

    def resolve_effective_prompts(
        self,
        user_id: str | None = None,
        campaign_id: str | None = None,
        *,
        is_admin: bool | None = None,
    ) -> dict[str, str]:
        """Resolve effective prompt templates combining policy-filtered presets and system overrides."""
        resolved = dict(FACTORY_DEFAULT_PROMPTS)
        preset_id: str | None = None

        # 1. Campaign-level preset override takes precedence
        if campaign_id:
            try:
                camp = self._get_campaign(campaign_id)
                if camp.prompt_preset_id:
                    preset_id = camp.prompt_preset_id
            except Exception:
                pass

        # 2. User active preset
        if not preset_id and user_id:
            try:
                ums = self._get_user_model_settings(user_id)
                if ums and ums.active_prompt_preset_id:
                    preset_id = ums.active_prompt_preset_id
            except Exception:
                pass

        # 3. Fallback to default preset
        if not preset_id:
            preset_id = "builtin-default"

        preset = self.get_prompt_preset(preset_id)
        if preset:
            effective_is_admin = self._resolve_is_admin(user_id, is_admin)
            perms = settings.get_prompt_edit_permissions(is_admin=effective_is_admin)
            for key in _PRESET_KEY_SET:
                if key not in preset.prompts:
                    continue
                if preset.is_builtin or effective_is_admin:
                    resolved[key] = preset.prompts[key]
                else:
                    cat = get_prompt_category(key) or ""
                    if perms.get(cat, False):
                        resolved[key] = preset.prompts[key]

        # 4. Server-global System Prompt overrides apply to all users on top of defaults
        for sys_key, rec in self._list_system_prompt_overrides().items():
            if sys_key in _SYSTEM_KEY_SET:
                resolved[sys_key] = rec.template

        return resolved
