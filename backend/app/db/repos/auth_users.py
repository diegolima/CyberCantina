"""Users, passkeys, sessions, and per-user model settings persistence."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, UTC
from typing import Any
from app.schemas.auth import PasskeyInfo, UserProfile, UserRole, validate_display_name_value, validate_username_value
from app.db.repos.base import _delete_campaign_rows, utc_now_iso, WEBAUTHN_CHALLENGE_TTL_SECONDS
from app.errors import DomainBadRequestError


def _check_username(raw: str) -> str:
    try:
        return validate_username_value(raw)
    except ValueError as exc:
        msg = "Username cannot be empty." if not raw.strip() else "Username must be 2-32 characters using letters, numbers, '.', '_', or '-' (starting with a letter or digit)."
        raise DomainBadRequestError(msg, internal_detail=str(exc)) from exc


def _check_display_name(raw: str) -> str:
    try:
        return validate_display_name_value(raw)
    except ValueError as exc:
        msg = "Display name cannot be empty." if not raw.strip() else "Display name must be 1-64 characters and cannot contain control characters."
        raise DomainBadRequestError(msg, internal_detail=str(exc)) from exc


class AuthUsersMixin:
    """Users, passkeys, sessions, and per-user model settings persistence."""

    def count_users(self) -> int:
        conn = self._connect()
        try:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
            return int(row["cnt"]) if row else 0
        finally:
            conn.close()

    def count_admin_users(self) -> int:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin'"
            ).fetchone()
            return int(row["cnt"]) if row else 0
        finally:
            conn.close()

    def is_single_user_passwordless_mode(self) -> bool:
        """Return True if exactly 1 user exists, is an admin, and has no password set."""
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT id, role, password_hash FROM users"
            ).fetchall()
            if len(rows) != 1:
                return False
            only_user = rows[0]
            return only_user["role"] == "admin" and not only_user["password_hash"]
        finally:
            conn.close()

    def get_passwordless_admin(self) -> UserProfile | None:
        """Return the single passwordless admin UserProfile if single-user mode is active."""
        conn = self._connect()
        try:
            rows = conn.execute("SELECT id, role, password_hash FROM users").fetchall()
            if len(rows) != 1:
                return None
            only_user = rows[0]
            if only_user["role"] == "admin" and not only_user["password_hash"]:
                return self.get_user_by_id(only_user["id"])
            return None
        finally:
            conn.close()

    def create_user(
        self,
        *,
        username: str,
        display_name: str | None = None,
        password_hash: str | None = None,
        role: UserRole = "user",
        user_id: str | None = None,
    ) -> UserProfile:
        clean_username = _check_username(username)
        clean_display = _check_display_name(display_name) if (display_name and display_name.strip()) else clean_username
        u_id = user_id or f"user_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()

        conn = self._connect()
        try:
            existing = conn.execute(
                "SELECT id FROM users WHERE username = ? COLLATE NOCASE",
                (clean_username,),
            ).fetchone()
            if existing:
                raise DomainBadRequestError(f"Username '{clean_username}' is already taken")

            conn.execute(
                """
                INSERT INTO users (
                    id, username, display_name, password_hash, role,
                    created_at, updated_at, last_login_at, last_active_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (u_id, clean_username, clean_display, password_hash, role, now, now, None, now),
            )
            self._ensure_default_persona_for_user_conn(conn, u_id)
            conn.commit()
        finally:
            conn.close()

        return self.get_user_by_id(u_id)

    def get_user_by_id(self, user_id: str) -> UserProfile:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                raise KeyError(f"User '{user_id}' not found")
            pk_rows = conn.execute(
                "SELECT * FROM user_passkeys WHERE user_id = ? ORDER BY created_at ASC",
                (user_id,),
            ).fetchall()
        finally:
            conn.close()

        passkeys = [
            PasskeyInfo(
                id=pk["id"],
                friendly_name=pk["friendly_name"],
                transports=json.loads(pk["transports_json"] or "[]"),
                aaguid=pk["aaguid"] or "",
                created_at=pk["created_at"],
                last_used_at=pk["last_used_at"],
            )
            for pk in pk_rows
        ]
        role_val: UserRole = "admin" if row["role"] == "admin" else "user"
        return UserProfile(
            id=row["id"],
            username=row["username"],
            display_name=row["display_name"],
            role=role_val,
            has_password=bool(row["password_hash"]),
            passkeys=passkeys,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_login_at=row["last_login_at"] if "last_login_at" in row.keys() else None,
            last_active_at=row["last_active_at"] if "last_active_at" in row.keys() else None,
            active_theme_id=(
                str(row["active_theme_id"] or "builtin_scifi")
                if "active_theme_id" in row.keys()
                else "builtin_scifi"
            ),
        )

    def get_user_by_username(self, username: str) -> UserProfile:
        clean = username.strip()
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT id FROM users WHERE username = ? COLLATE NOCASE",
                (clean,),
            ).fetchone()
            if not row:
                raise KeyError(f"User '{clean}' not found")
            user_id = row["id"]
        finally:
            conn.close()
        return self.get_user_by_id(user_id)

    def get_user_password_hash(self, user_id: str) -> str | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT password_hash FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if not row:
                raise KeyError(f"User '{user_id}' not found")
            return row["password_hash"]
        finally:
            conn.close()

    def list_users(self, search_query: str | None = None) -> list[UserProfile]:
        conn = self._connect()
        try:
            if search_query and search_query.strip():
                q = f"%{search_query.strip()}%"
                rows = conn.execute(
                    """
                    SELECT id FROM users
                    WHERE username LIKE ? OR display_name LIKE ?
                    ORDER BY created_at ASC
                    """,
                    (q, q),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id FROM users ORDER BY created_at ASC"
                ).fetchall()
        finally:
            conn.close()
        return [self.get_user_by_id(r["id"]) for r in rows]

    def update_user_display_name(self, user_id: str, display_name: str) -> UserProfile:
        clean_name = _check_display_name(display_name)
        now = utc_now_iso()
        conn = self._connect()
        try:
            cur = conn.execute(
                "UPDATE users SET display_name = ?, updated_at = ? WHERE id = ?",
                (clean_name, now, user_id),
            )
            if cur.rowcount == 0:
                raise KeyError(f"User '{user_id}' not found")
            conn.commit()
        finally:
            conn.close()
        return self.get_user_by_id(user_id)

    def update_user_username(self, user_id: str, new_username: str) -> UserProfile:
        clean_username = _check_username(new_username)
        now = utc_now_iso()
        conn = self._connect()
        try:
            existing = conn.execute(
                "SELECT id FROM users WHERE username = ? COLLATE NOCASE AND id != ?",
                (clean_username, user_id),
            ).fetchone()
            if existing:
                raise DomainBadRequestError(f"Username '{clean_username}' is already taken")

            cur = conn.execute(
                "UPDATE users SET username = ?, updated_at = ? WHERE id = ?",
                (clean_username, now, user_id),
            )
            if cur.rowcount == 0:
                raise KeyError(f"User '{user_id}' not found")
            conn.commit()
        finally:
            conn.close()
        return self.get_user_by_id(user_id)

    def update_user_password_hash(
        self, user_id: str, password_hash: str | None
    ) -> UserProfile:
        now = utc_now_iso()
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT role FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if not row:
                raise KeyError(f"User '{user_id}' not found")

            if password_hash is None:
                if row["role"] != "admin":
                    raise DomainBadRequestError("Standard user accounts cannot have a blank password")
                cnt_row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
                total_users = int(cnt_row["cnt"]) if cnt_row else 0
                if total_users > 1:
                    raise DomainBadRequestError(
                        "Admin accounts cannot have a blank password while other users exist in the system"
                    )

            conn.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                (password_hash, now, user_id),
            )
            conn.commit()
        finally:
            conn.close()
        return self.get_user_by_id(user_id)

    def claim_unowned_entities(self, user_id: str) -> None:
        """Assign any pre-existing worlds, characters, and campaigns with owner_id IS NULL to user_id."""
        conn = self._connect()
        try:
            def_persona = self._ensure_default_persona_for_user_conn(conn, user_id)
            conn.execute(
                "UPDATE worlds SET owner_id = ? WHERE owner_id IS NULL",
                (user_id,),
            )
            conn.execute(
                "UPDATE characters SET owner_id = ? WHERE owner_id IS NULL",
                (user_id,),
            )
            conn.execute(
                "UPDATE campaigns SET owner_id = ? WHERE owner_id IS NULL",
                (user_id,),
            )
            conn.execute(
                "UPDATE personas SET owner_id = ? WHERE owner_id IS NULL",
                (user_id,),
            )
            conn.execute(
                """
                UPDATE campaigns
                SET persona_id = ?,
                    persona_snapshot_json = ?
                WHERE owner_id = ? AND (persona_id IS NULL OR persona_snapshot_json IS NULL)
                """,
                (def_persona.id, def_persona.model_dump_json(), user_id),
            )
            conn.commit()
        finally:
            conn.close()

    def reset_user_data(self, user_id: str) -> None:
        """Permanently delete all user-owned data: campaigns, characters, and worlds (plus vector store entries and spatial graph)."""
        conn = self._connect()
        try:
            # 1. Delete user campaigns and their turn-improvised nodes/edges/vectors
            camp_rows = conn.execute(
                "SELECT id FROM campaigns WHERE owner_id = ?", (user_id,)
            ).fetchall()
            deleted_origin_char_ids: list[str] = []
            for r in camp_rows:
                deleted_origin_char_ids.extend(_delete_campaign_rows(conn, r["id"]))

            # 2. Delete user characters, associated shard vectors, and disk media
            for oc_id in deleted_origin_char_ids:
                self._delete_character_media(oc_id)
            char_rows = conn.execute(
                "SELECT id FROM characters WHERE owner_id = ?", (user_id,)
            ).fetchall()
            for cr in char_rows:
                self._delete_character_media(cr["id"])

            conn.execute(
                """
                DELETE FROM vector_entries
                WHERE character_id IN (SELECT id FROM characters WHERE owner_id = ?)
                """,
                (user_id,),
            )
            conn.execute(
                """
                DELETE FROM campaign_characters
                WHERE character_id IN (SELECT id FROM characters WHERE owner_id = ?)
                """,
                (user_id,),
            )
            conn.execute(
                """
                DELETE FROM character_states
                WHERE character_id IN (SELECT id FROM characters WHERE owner_id = ?)
                """,
                (user_id,),
            )
            conn.execute("DELETE FROM characters WHERE owner_id = ?", (user_id,))

            # 3. Delete user worlds and associated lore vectors, nodes, and edges
            conn.execute(
                """
                DELETE FROM vector_entries
                WHERE world_id IN (SELECT id FROM worlds WHERE owner_id = ?)
                """,
                (user_id,),
            )
            world_rows = conn.execute(
                "SELECT id FROM worlds WHERE owner_id = ?", (user_id,)
            ).fetchall()
            for w in world_rows:
                w_id = w["id"]
                conn.execute("DELETE FROM location_edges WHERE world_id = ?", (w_id,))
                conn.execute("DELETE FROM location_nodes WHERE world_id = ?", (w_id,))
                conn.execute("DELETE FROM lore_nodes WHERE world_id = ?", (w_id,))
                conn.execute("DELETE FROM worlds WHERE id = ?", (w_id,))

            private_media_rows = conn.execute(
                "SELECT * FROM media_assets WHERE owner_id = ? AND is_public = 0",
                (user_id,),
            ).fetchall()
            private_assets = [dict(r) for r in private_media_rows]
            conn.execute("DELETE FROM media_assets WHERE owner_id = ? AND is_public = 0", (user_id,))

            # 4. Delete user private notes, workspace GM chat history, personas, and custom UI themes (resetting active theme)
            persona_media_refs = self.list_user_persona_media_files(user_id)
            conn.execute("DELETE FROM user_notes WHERE owner_id = ?", (user_id,))
            conn.execute("DELETE FROM workspace_gm_messages WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM personas WHERE owner_id = ?", (user_id,))
            conn.execute("DELETE FROM user_themes WHERE owner_id = ?", (user_id,))
            conn.execute(
                "UPDATE users SET active_theme_id = 'builtin_scifi' WHERE id = ?",
                (user_id,),
            )

            conn.commit()
        finally:
            conn.close()

        for pa in private_assets:
            self._unlink_asset_file(pa)
        if persona_media_refs:
            self.prune_orphaned_persona_media()

    def delete_user(self, user_id: str) -> None:
        """Permanently delete a user account, credentials, passkeys, sessions, and all their user data."""
        # Ensure user exists (raises KeyError if not found)
        self.get_user_by_id(user_id)
        # 1. Wipe all user characters, worlds, campaigns, notes, and media
        self.reset_user_data(user_id)
        # 2. Remove staged draft media, prompt presets, sessions, passkeys, model overrides, and user record
        conn = self._connect()
        try:
            staged_rows = conn.execute(
                "SELECT character_id FROM staged_character_ownership WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            for sr in staged_rows:
                self._delete_character_media(sr["character_id"])
            conn.execute("DELETE FROM staged_character_ownership WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM prompt_presets WHERE owner_id = ?", (user_id,))
            conn.execute("DELETE FROM providers WHERE scope = 'user' AND owner_id = ?", (user_id,))
            conn.execute("DELETE FROM user_model_settings WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM user_sessions WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM user_passkeys WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
        finally:
            conn.close()

    def touch_user_login(self, user_id: str) -> None:
        """Record an explicit authentication event on both last_login_at and last_active_at."""
        now = utc_now_iso()
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE users SET last_login_at = ?, last_active_at = ? WHERE id = ?",
                (now, now, user_id),
            )
            conn.commit()
        finally:
            conn.close()

    def list_inactive_purge_candidates(
        self, cutoff_iso: str, *, exclude_user_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Return standard ('user') accounts whose effective last activity predates ``cutoff_iso``."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT
                    u.id,
                    u.username,
                    u.display_name,
                    u.created_at,
                    u.last_login_at,
                    u.last_active_at,
                    COALESCE(u.last_active_at, u.created_at) AS effective_last_active_at,
                    (SELECT COUNT(*) FROM characters c WHERE c.owner_id = u.id) AS character_count,
                    (SELECT COUNT(*) FROM worlds w WHERE w.owner_id = u.id) AS world_count,
                    (SELECT COUNT(*) FROM campaigns camp WHERE camp.owner_id = u.id) AS campaign_count
                FROM users u
                WHERE u.role = 'user'
                  AND COALESCE(u.last_active_at, u.created_at) < ?
                ORDER BY effective_last_active_at ASC
                """,
                (cutoff_iso,),
            ).fetchall()
            candidates: list[dict[str, Any]] = []
            for r in rows:
                uid = r["id"]
                if exclude_user_id and uid == exclude_user_id:
                    continue
                char_rows = conn.execute(
                    """
                    SELECT id AS character_id FROM characters WHERE owner_id = ?
                    UNION
                    SELECT character_id FROM staged_character_ownership WHERE user_id = ?
                    """,
                    (uid, uid),
                ).fetchall()
                candidates.append(
                    {
                        "user_id": uid,
                        "username": r["username"],
                        "display_name": r["display_name"],
                        "created_at": r["created_at"],
                        "last_login_at": r["last_login_at"],
                        "last_active_at": r["last_active_at"],
                        "effective_last_active_at": r["effective_last_active_at"],
                        "character_count": int(r["character_count"]),
                        "world_count": int(r["world_count"]),
                        "campaign_count": int(r["campaign_count"]),
                        "character_ids": [cr["character_id"] for cr in char_rows],
                    }
                )
            return candidates
        finally:
            conn.close()

    def add_passkey(
        self,
        *,
        credential_id: str,
        user_id: str,
        friendly_name: str,
        public_key: bytes,
        sign_count: int = 0,
        transports: list[str] | None = None,
        aaguid: str = "",
        replace_credential_id: str | None = None,
    ) -> PasskeyInfo:
        now = utc_now_iso()
        clean_name = friendly_name.strip() or "Passkey"
        transports_json = json.dumps(transports or [])
        conn = self._connect()
        try:
            if replace_credential_id:
                conn.execute(
                    "DELETE FROM user_passkeys WHERE id = ? AND user_id = ?",
                    (replace_credential_id, user_id),
                )
            conn.execute(
                """
                INSERT OR REPLACE INTO user_passkeys (
                    id, user_id, friendly_name, public_key, sign_count,
                    transports_json, aaguid, created_at, last_used_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    credential_id,
                    user_id,
                    clean_name,
                    public_key,
                    sign_count,
                    transports_json,
                    aaguid,
                    now,
                    now,
                ),
            )
            conn.execute(
                "UPDATE users SET updated_at = ? WHERE id = ?",
                (now, user_id),
            )
            conn.commit()
        finally:
            conn.close()

        return PasskeyInfo(
            id=credential_id,
            friendly_name=clean_name,
            transports=transports or [],
            aaguid=aaguid,
            created_at=now,
            last_used_at=now,
        )

    def get_passkey_record(
        self, credential_id: str
    ) -> tuple[PasskeyInfo, str, bytes, int]:
        """Return (PasskeyInfo, user_id, public_key_bytes, sign_count) for credential_id."""
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM user_passkeys WHERE id = ?",
                (credential_id,),
            ).fetchone()
            if not row:
                raise KeyError(f"Passkey '{credential_id}' not found")
        finally:
            conn.close()

        info = PasskeyInfo(
            id=row["id"],
            friendly_name=row["friendly_name"],
            transports=json.loads(row["transports_json"] or "[]"),
            aaguid=row["aaguid"] or "",
            created_at=row["created_at"],
            last_used_at=row["last_used_at"],
        )
        return info, row["user_id"], bytes(row["public_key"]), int(row["sign_count"])

    def update_passkey_sign_count(
        self, credential_id: str, new_sign_count: int
    ) -> None:
        now = utc_now_iso()
        conn = self._connect()
        try:
            conn.execute(
                "UPDATE user_passkeys SET sign_count = ?, last_used_at = ? WHERE id = ?",
                (new_sign_count, now, credential_id),
            )
            conn.commit()
        finally:
            conn.close()

    def delete_passkey(self, user_id: str, credential_id: str) -> None:
        conn = self._connect()
        try:
            cur = conn.execute(
                "DELETE FROM user_passkeys WHERE id = ? AND user_id = ?",
                (credential_id, user_id),
            )
            if cur.rowcount == 0:
                raise KeyError(f"Passkey '{credential_id}' not found")
            conn.commit()
        finally:
            conn.close()

    def save_webauthn_challenge(
        self,
        *,
        challenge_id: str,
        challenge_bytes: bytes,
        rp_id: str,
        origin: str,
        user_id: str | None = None,
        friendly_name: str = "",
        replace_credential_id: str | None = None,
        created_at_epoch: float | None = None,
        ttl_seconds: int = WEBAUTHN_CHALLENGE_TTL_SECONDS,
    ) -> None:
        """Persist a WebAuthn challenge into SQLite so any worker can verify it."""
        now_epoch = created_at_epoch if created_at_epoch is not None else datetime.now(UTC).timestamp()
        conn = self._connect()
        try:
            conn.execute(
                "DELETE FROM webauthn_challenges WHERE created_at_epoch < ?",
                (now_epoch - ttl_seconds,),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO webauthn_challenges
                (challenge_id, challenge_bytes, rp_id, origin, user_id, friendly_name, replace_credential_id, created_at_epoch)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    challenge_id,
                    challenge_bytes,
                    rp_id,
                    origin,
                    user_id,
                    friendly_name,
                    replace_credential_id,
                    now_epoch,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def pop_webauthn_challenge(
        self, challenge_id: str, ttl_seconds: int = WEBAUTHN_CHALLENGE_TTL_SECONDS
    ) -> dict[str, Any] | None:
        """Atomically pop (single-use) a non-expired WebAuthn challenge from SQLite."""
        now_epoch = datetime.now(UTC).timestamp()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "DELETE FROM webauthn_challenges WHERE created_at_epoch < ?",
                (now_epoch - ttl_seconds,),
            )
            row = conn.execute(
                "SELECT * FROM webauthn_challenges WHERE challenge_id = ?",
                (challenge_id,),
            ).fetchone()
            if row:
                conn.execute(
                    "DELETE FROM webauthn_challenges WHERE challenge_id = ?",
                    (challenge_id,),
                )
            conn.commit()
            return dict(row) if row else None
        finally:
            conn.close()

    def create_session(
        self,
        *,
        session_id_hash: str,
        user_id: str,
        user_agent: str = "",
        ip_address: str = "",
    ) -> None:
        now_dt = datetime.now(UTC)
        now_iso = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        expires_iso = (now_dt + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO user_sessions (
                    id, user_id, user_agent, ip_address, created_at, last_active_at, expires_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id_hash,
                    user_id,
                    user_agent[:255],
                    ip_address[:64],
                    now_iso,
                    now_iso,
                    expires_iso,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    SESSION_TOUCH_THROTTLE_SECONDS = 300

    def get_and_touch_session(
        self,
        session_id_hash: str,
        idle_timeout_seconds: int = 86400,
    ) -> UserProfile | None:
        """Validate session against 24h sliding inactivity window and update last_active_at (throttled)."""
        now_dt = datetime.now(UTC)
        now_iso = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM user_sessions WHERE id = ?",
                (session_id_hash,),
            ).fetchone()
            if not row:
                return None

            last_active_str = row["last_active_at"]
            session_ts_invalid = False
            try:
                last_active_dt = datetime.strptime(
                    last_active_str, "%Y-%m-%dT%H:%M:%SZ"
                ).replace(tzinfo=UTC)
            except ValueError:
                last_active_dt = now_dt
                session_ts_invalid = True

            idle_seconds = (now_dt - last_active_dt).total_seconds()
            if idle_seconds > idle_timeout_seconds:
                conn.execute(
                    "DELETE FROM user_sessions WHERE id = ?", (session_id_hash,)
                )
                conn.commit()
                return None

            should_touch_session = (
                session_ts_invalid
                or idle_seconds >= self.SESSION_TOUCH_THROTTLE_SECONDS
            )
            if should_touch_session:
                conn.execute(
                    "UPDATE user_sessions SET last_active_at = ? WHERE id = ?",
                    (now_iso, session_id_hash),
                )
            user_id = row["user_id"]
            user_row = conn.execute(
                "SELECT last_active_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            should_touch_user = True
            if user_row and user_row["last_active_at"]:
                try:
                    prev_user_dt = datetime.strptime(
                        user_row["last_active_at"], "%Y-%m-%dT%H:%M:%SZ"
                    ).replace(tzinfo=UTC)
                    if (now_dt - prev_user_dt).total_seconds() < 1800:
                        should_touch_user = False
                except ValueError:
                    should_touch_user = True
            if should_touch_user:
                conn.execute("UPDATE users SET last_active_at = ? WHERE id = ?", (now_iso, user_id))
            if should_touch_session or should_touch_user:
                conn.commit()
        finally:
            conn.close()

        try:
            return self.get_user_by_id(user_id)
        except KeyError:
            return None

    def delete_session(self, session_id_hash: str) -> None:
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM user_sessions WHERE id = ?", (session_id_hash,))

    def delete_all_user_sessions(
        self, user_id: str, except_session_hash: str | None = None
    ) -> None:
        with self.db.transaction() as conn:
            if except_session_hash:
                conn.execute("DELETE FROM user_sessions WHERE user_id = ? AND id != ?", (user_id, except_session_hash))
            else:
                conn.execute("DELETE FROM user_sessions WHERE user_id = ?", (user_id,))
