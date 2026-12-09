"""User-scoped SQLite persistence for out-of-campaign Workspace Neuromancer messages."""

from __future__ import annotations

import json
import sqlite3
import uuid

from app.db.connection import ConnectionManager
from app.db.repos.base import utc_now_iso
from app.schemas.workspace_gm import (
    WorkspaceGmActiveContext,
    WorkspaceGmMentionRef,
    WorkspaceGmMessage,
    WorkspaceGmProposal,
    WorkspaceGmSourceRef,
)


def _row_to_workspace_gm_message(row: sqlite3.Row) -> WorkspaceGmMessage:
    """Convert a SQLite row into a validated WorkspaceGmMessage DTO."""
    active_ctx: WorkspaceGmActiveContext | None = None
    raw_ctx = row["active_context_json"]
    if raw_ctx:
        try:
            active_ctx = WorkspaceGmActiveContext.model_validate(json.loads(raw_ctx))
        except Exception:
            active_ctx = None

    mentions: list[WorkspaceGmMentionRef] = []
    try:
        mentions_raw = json.loads(row["mentions_json"] or "[]")
    except Exception:
        mentions_raw = []
    for item in mentions_raw if isinstance(mentions_raw, list) else []:
        try:
            mentions.append(WorkspaceGmMentionRef.model_validate(item))
        except Exception:
            continue

    sources: list[WorkspaceGmSourceRef] = []
    try:
        sources_raw = json.loads(row["sources_json"] or "[]")
    except Exception:
        sources_raw = []
    for item in sources_raw if isinstance(sources_raw, list) else []:
        try:
            sources.append(WorkspaceGmSourceRef.model_validate(item))
        except Exception:
            continue

    proposals: list[WorkspaceGmProposal] = []
    try:
        proposals_raw = json.loads(row["proposals_json"] or "[]")
    except Exception:
        proposals_raw = []
    for item in proposals_raw if isinstance(proposals_raw, list) else []:
        try:
            proposals.append(WorkspaceGmProposal.model_validate(item))
        except Exception:
            continue

    return WorkspaceGmMessage(
        id=str(row["id"]),
        user_id=str(row["user_id"]),
        role=row["role"],
        content=str(row["content"]),
        active_context=active_ctx,
        mentions=mentions,
        sources=sources,
        proposals=proposals,
        created_at=str(row["created_at"]),
    )


class WorkspaceGmRepo:
    """Composed sub-repository for user-scoped `workspace_gm_messages` persistence."""

    def __init__(self, db: ConnectionManager) -> None:
        self.db = db

    def list_workspace_gm_messages(
        self,
        user_id: str,
        *,
        limit: int = 100,
    ) -> list[WorkspaceGmMessage]:
        """List Workspace Neuromancer messages for one user in chronological order."""
        safe_limit = max(1, min(int(limit), 500))
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, user_id, role, content, active_context_json,
                       mentions_json, sources_json, proposals_json, created_at
                FROM (
                    SELECT id, user_id, role, content, active_context_json,
                           mentions_json, sources_json, proposals_json, created_at, rowid AS rid
                    FROM workspace_gm_messages
                    WHERE user_id = ?
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                )
                ORDER BY created_at ASC, rid ASC
                """,
                (user_id, safe_limit),
            ).fetchall()
            return [_row_to_workspace_gm_message(r) for r in rows]

    def get_workspace_gm_message(
        self,
        user_id: str,
        message_id: str,
    ) -> WorkspaceGmMessage | None:
        """Fetch a single persisted Workspace Neuromancer message owned by `user_id`."""
        with self.db.connection() as conn:
            row = conn.execute(
                """
                SELECT id, user_id, role, content, active_context_json,
                       mentions_json, sources_json, proposals_json, created_at
                FROM workspace_gm_messages
                WHERE user_id = ? AND id = ?
                """,
                (user_id, message_id),
            ).fetchone()
            return _row_to_workspace_gm_message(row) if row else None

    def append_workspace_gm_message_pair(
        self,
        user_id: str,
        user_content: str,
        active_context: WorkspaceGmActiveContext | None,
        user_mentions: list[WorkspaceGmMentionRef],
        assistant_content: str,
        sources: list[WorkspaceGmSourceRef],
        assistant_proposals: list[WorkspaceGmProposal] | None = None,
    ) -> tuple[WorkspaceGmMessage, WorkspaceGmMessage]:
        """Persist a completed user + Workspace Neuromancer pair atomically."""
        user_msg_id = f"wgm_{uuid.uuid4().hex[:12]}"
        asst_msg_id = f"wgm_{uuid.uuid4().hex[:12]}"
        user_ts = utc_now_iso()
        asst_ts = utc_now_iso()
        if asst_ts < user_ts:
            asst_ts = user_ts

        ctx_json = json.dumps(active_context.model_dump()) if active_context is not None else None
        mentions_json = json.dumps([m.model_dump() for m in user_mentions])
        sources_json = json.dumps([s.model_dump() for s in sources])
        proposals_list = list(assistant_proposals or [])
        proposals_json = json.dumps([p.model_dump() for p in proposals_list])

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO workspace_gm_messages (
                    id, user_id, role, content, active_context_json,
                    mentions_json, sources_json, proposals_json, created_at
                ) VALUES (?, ?, 'user', ?, ?, ?, '[]', '[]', ?)
                """,
                (user_msg_id, user_id, user_content, ctx_json, mentions_json, user_ts),
            )
            conn.execute(
                """
                INSERT INTO workspace_gm_messages (
                    id, user_id, role, content, active_context_json,
                    mentions_json, sources_json, proposals_json, created_at
                ) VALUES (?, ?, 'assistant', ?, ?, '[]', ?, ?, ?)
                """,
                (asst_msg_id, user_id, assistant_content, ctx_json, sources_json, proposals_json, asst_ts),
            )

        return (
            WorkspaceGmMessage(
                id=user_msg_id,
                user_id=user_id,
                role="user",
                content=user_content,
                active_context=active_context,
                mentions=list(user_mentions),
                sources=[],
                proposals=[],
                created_at=user_ts,
            ),
            WorkspaceGmMessage(
                id=asst_msg_id,
                user_id=user_id,
                role="assistant",
                content=assistant_content,
                active_context=active_context,
                mentions=[],
                sources=list(sources),
                proposals=proposals_list,
                created_at=asst_ts,
            ),
        )

    def update_workspace_gm_message_proposals(
        self,
        user_id: str,
        message_id: str,
        proposals: list[WorkspaceGmProposal],
    ) -> WorkspaceGmMessage | None:
        """Persist updated proposal statuses/selections for one user-owned assistant message."""
        proposals_json = json.dumps([p.model_dump() for p in proposals])
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE workspace_gm_messages
                SET proposals_json = ?
                WHERE user_id = ? AND id = ? AND role = 'assistant'
                """,
                (proposals_json, user_id, message_id),
            )
            if int(cur.rowcount or 0) == 0:
                return None
            row = conn.execute(
                """
                SELECT id, user_id, role, content, active_context_json,
                       mentions_json, sources_json, proposals_json, created_at
                FROM workspace_gm_messages
                WHERE user_id = ? AND id = ?
                """,
                (user_id, message_id),
            ).fetchone()
            return _row_to_workspace_gm_message(row) if row else None

    def clear_workspace_gm_messages(self, user_id: str) -> int:
        """Delete all persisted Workspace Neuromancer messages for one user."""
        with self.db.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM workspace_gm_messages WHERE user_id = ?",
                (user_id,),
            )
            return int(cur.rowcount or 0)
