"""Server-global Admin System Prompt sparse overrides persistence."""

from __future__ import annotations

from app.db.repos.base import utc_now_iso
from app.errors import DomainBadRequestError
from app.prompts import FACTORY_DEFAULT_PROMPTS, is_system_prompt_key
from app.schemas.prompt import SystemPromptOverrideRecord


class SystemPromptsMixin:
    """CRUD operations for server-global sparse System Prompt overrides."""

    def list_system_prompt_overrides(self) -> dict[str, SystemPromptOverrideRecord]:
        """Return all persisted server-global system prompt overrides keyed by prompt_key."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT prompt_key, template, updated_at, updated_by
                FROM system_prompt_overrides
                ORDER BY prompt_key ASC
                """
            ).fetchall()
            out: dict[str, SystemPromptOverrideRecord] = {}
            for r in rows:
                key = str(r["prompt_key"])
                if not is_system_prompt_key(key):
                    continue
                out[key] = SystemPromptOverrideRecord(
                    prompt_key=key,
                    template=str(r["template"]),
                    updated_at=str(r["updated_at"]),
                    updated_by=r["updated_by"],
                )
            return out
        finally:
            conn.close()

    def get_system_prompt_override(
        self, prompt_key: str
    ) -> SystemPromptOverrideRecord | None:
        """Fetch a single system prompt override record if present."""
        if not is_system_prompt_key(prompt_key):
            return None
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT prompt_key, template, updated_at, updated_by
                FROM system_prompt_overrides
                WHERE prompt_key = ?
                """,
                (prompt_key,),
            ).fetchone()
            if not row:
                return None
            return SystemPromptOverrideRecord(
                prompt_key=str(row["prompt_key"]),
                template=str(row["template"]),
                updated_at=str(row["updated_at"]),
                updated_by=row["updated_by"],
            )
        finally:
            conn.close()

    def has_system_prompt_override(self, prompt_key: str) -> bool:
        """Return True when a system prompt key has an explicit server-global override."""
        if not is_system_prompt_key(prompt_key):
            return False
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT 1 FROM system_prompt_overrides WHERE prompt_key = ?",
                (prompt_key,),
            ).fetchone()
            return row is not None
        finally:
            conn.close()

    def upsert_system_prompt_override(
        self,
        prompt_key: str,
        template: str,
        *,
        updated_by: str | None = None,
    ) -> SystemPromptOverrideRecord | None:
        """Save a sparse override or delete it when matching the factory default."""
        if not is_system_prompt_key(prompt_key):
            raise KeyError(f"Unknown system prompt key '{prompt_key}'")
        if not template or not template.strip():
            raise DomainBadRequestError("System prompt template must not be blank.")

        if template == FACTORY_DEFAULT_PROMPTS[prompt_key]:
            self.delete_system_prompt_override(prompt_key)
            return None

        now = utc_now_iso()
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO system_prompt_overrides (prompt_key, template, updated_at, updated_by)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(prompt_key) DO UPDATE SET
                    template = excluded.template,
                    updated_at = excluded.updated_at,
                    updated_by = excluded.updated_by
                """,
                (prompt_key, template, now, updated_by),
            )
            conn.commit()
        finally:
            conn.close()

        return SystemPromptOverrideRecord(
            prompt_key=prompt_key,
            template=template,
            updated_at=now,
            updated_by=updated_by,
        )

    def delete_system_prompt_override(self, prompt_key: str) -> bool:
        """Delete a single system prompt override, restoring Factory Default."""
        if not is_system_prompt_key(prompt_key):
            raise KeyError(f"Unknown system prompt key '{prompt_key}'")
        conn = self._connect()
        try:
            cur = conn.execute(
                "DELETE FROM system_prompt_overrides WHERE prompt_key = ?",
                (prompt_key,),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    def reset_all_system_prompt_overrides(self) -> int:
        """Delete all server-global system prompt overrides."""
        conn = self._connect()
        try:
            cur = conn.execute("DELETE FROM system_prompt_overrides")
            conn.commit()
            return int(cur.rowcount or 0)
        finally:
            conn.close()
