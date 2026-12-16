"""Branch-aware SQLite persistence for out-of-character Neuromancer GM Talk messages."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from app.db.connection import ConnectionManager
from app.db.repos.base import utc_now_iso
from app.schemas.gm import (
    GmChapterChangeItem,
    GmChapterProposal,
    GmCharacterProposal,
    GmCharacterProposalDraft,
    GmChatMessage,
    GmCodexProposal,
    GmCodexProposalStatus,
    GmMentionRef,
    GmMovementPlanProposalDraft,
    GmMovementProposal,
    GmSourceRef,
    GmSpatialAccessChangeItem,
    GmSpatialAccessProposal,
    GmSpatialAccessProposalStatus,
)
from app.schemas.world import WorldLoreNodeDraft


def _row_to_gm_message(row: sqlite3.Row) -> GmChatMessage:
    """Convert a SQLite row into a validated GmChatMessage DTO."""
    mentions_raw = json.loads(row["mentions_json"] or "[]")
    sources_raw = json.loads(row["sources_json"] or "[]")
    row_keys = row.keys()
    proposals_raw = json.loads(row["proposals_json"] or "[]") if "proposals_json" in row_keys else []
    movement_proposals_raw = (
        json.loads(row["movement_proposals_json"] or "[]")
        if "movement_proposals_json" in row_keys
        else []
    )
    chapter_proposals_raw = (
        json.loads(row["chapter_proposals_json"] or "[]")
        if "chapter_proposals_json" in row_keys
        else []
    )
    spatial_access_proposals_raw = (
        json.loads(row["spatial_access_proposals_json"] or "[]")
        if "spatial_access_proposals_json" in row_keys
        else []
    )
    character_proposals_raw = (
        json.loads(row["character_proposals_json"] or "[]")
        if "character_proposals_json" in row_keys
        else []
    )
    mentions: list[GmMentionRef] = []
    for item in mentions_raw if isinstance(mentions_raw, list) else []:
        try:
            mentions.append(GmMentionRef.model_validate(item))
        except Exception:
            continue
    sources: list[GmSourceRef] = []
    for item in sources_raw if isinstance(sources_raw, list) else []:
        try:
            sources.append(GmSourceRef.model_validate(item))
        except Exception:
            continue
    proposals: list[GmCodexProposal] = []
    for item in proposals_raw if isinstance(proposals_raw, list) else []:
        try:
            proposals.append(GmCodexProposal.model_validate(item))
        except Exception:
            continue
    movement_proposals: list[GmMovementProposal] = []
    for item in movement_proposals_raw if isinstance(movement_proposals_raw, list) else []:
        try:
            movement_proposals.append(GmMovementProposal.model_validate(item))
        except Exception:
            continue
    chapter_proposals: list[GmChapterProposal] = []
    for item in chapter_proposals_raw if isinstance(chapter_proposals_raw, list) else []:
        try:
            chapter_proposals.append(GmChapterProposal.model_validate(item))
        except Exception:
            continue
    spatial_access_proposals: list[GmSpatialAccessProposal] = []
    for item in (
        spatial_access_proposals_raw if isinstance(spatial_access_proposals_raw, list) else []
    ):
        try:
            spatial_access_proposals.append(GmSpatialAccessProposal.model_validate(item))
        except Exception:
            continue
    character_proposals: list[GmCharacterProposal] = []
    for item in character_proposals_raw if isinstance(character_proposals_raw, list) else []:
        try:
            character_proposals.append(GmCharacterProposal.model_validate(item))
        except Exception:
            continue
    return GmChatMessage(
        id=str(row["id"]),
        campaign_id=str(row["campaign_id"]),
        anchor_turn_id=row["anchor_turn_id"],
        role=row["role"],
        content=str(row["content"]),
        mentions=mentions,
        sources=sources,
        proposals=proposals,
        movement_proposals=movement_proposals,
        chapter_proposals=chapter_proposals,
        spatial_access_proposals=spatial_access_proposals,
        character_proposals=character_proposals,
        created_at=str(row["created_at"]),
    )


def _branch_filter_clause(valid_turn_ids: set[str] | list[str]) -> tuple[str, list[Any]]:
    """Build SQL WHERE clause matching root (NULL) or active-branch anchor_turn_id rows."""
    turn_ids = [str(tid) for tid in valid_turn_ids if tid]
    if not turn_ids:
        return "anchor_turn_id IS NULL", []
    placeholders = ",".join("?" for _ in turn_ids)
    return f"(anchor_turn_id IS NULL OR anchor_turn_id IN ({placeholders}))", turn_ids


class GmChatRepo:
    """Composed sub-repository for branch-safe `gm_chat_messages` persistence."""

    def __init__(self, db: ConnectionManager) -> None:
        self.db = db

    def list_gm_messages_for_branch(
        self,
        campaign_id: str,
        valid_turn_ids: set[str] | list[str],
    ) -> list[GmChatMessage]:
        """List GM Talk messages visible along the active branch in chronological order."""
        clause, params = _branch_filter_clause(valid_turn_ids)
        with self.db.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT id, campaign_id, anchor_turn_id, role, content, mentions_json, sources_json, proposals_json, movement_proposals_json, chapter_proposals_json, spatial_access_proposals_json, character_proposals_json, created_at
                FROM gm_chat_messages
                WHERE campaign_id = ? AND {clause}
                ORDER BY created_at ASC, rowid ASC
                """,
                [campaign_id, *params],
            ).fetchall()
            return [_row_to_gm_message(r) for r in rows]

    def get_gm_message(
        self,
        campaign_id: str,
        message_id: str,
    ) -> GmChatMessage | None:
        """Fetch a single GM Talk message belonging to a campaign."""
        with self.db.connection() as conn:
            row = conn.execute(
                """
                SELECT id, campaign_id, anchor_turn_id, role, content, mentions_json, sources_json, proposals_json, movement_proposals_json, chapter_proposals_json, spatial_access_proposals_json, character_proposals_json, created_at
                FROM gm_chat_messages
                WHERE campaign_id = ? AND id = ?
                """,
                (campaign_id, message_id),
            ).fetchone()
            return _row_to_gm_message(row) if row else None

    def append_gm_message_pair(
        self,
        campaign_id: str,
        anchor_turn_id: str | None,
        user_content: str,
        user_mentions: list[GmMentionRef],
        assistant_content: str,
        sources: list[GmSourceRef],
        assistant_proposals: list[GmCodexProposal] | None = None,
        assistant_movement_proposals: list[GmMovementProposal] | None = None,
        assistant_chapter_proposals: list[GmChapterProposal] | None = None,
        assistant_spatial_access_proposals: list[GmSpatialAccessProposal] | None = None,
        assistant_character_proposals: list[GmCharacterProposal] | None = None,
    ) -> tuple[GmChatMessage, GmChatMessage]:
        """Persist a completed user + Neuromancer message pair atomically on the active branch."""
        user_id = f"gm_{uuid.uuid4().hex[:12]}"
        asst_id = f"gm_{uuid.uuid4().hex[:12]}"
        user_ts = utc_now_iso()
        asst_ts = utc_now_iso()
        if asst_ts < user_ts:
            asst_ts = user_ts
        mentions_json = json.dumps([m.model_dump() for m in user_mentions])
        sources_json = json.dumps([s.model_dump() for s in sources])
        proposals_list = list(assistant_proposals or [])
        proposals_json = json.dumps([p.model_dump() for p in proposals_list])
        movement_proposals_list = list(assistant_movement_proposals or [])
        movement_proposals_json = json.dumps([p.model_dump() for p in movement_proposals_list])
        chapter_proposals_list = list(assistant_chapter_proposals or [])
        chapter_proposals_json = json.dumps([p.model_dump() for p in chapter_proposals_list])
        spatial_access_proposals_list = list(assistant_spatial_access_proposals or [])
        spatial_access_proposals_json = json.dumps(
            [p.model_dump() for p in spatial_access_proposals_list]
        )
        character_proposals_list = list(assistant_character_proposals or [])
        character_proposals_json = json.dumps(
            [p.model_dump() for p in character_proposals_list]
        )

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO gm_chat_messages (
                    id, campaign_id, anchor_turn_id, role, content, mentions_json, sources_json, proposals_json, movement_proposals_json, chapter_proposals_json, spatial_access_proposals_json, character_proposals_json, created_at
                ) VALUES (?, ?, ?, 'user', ?, ?, '[]', '[]', '[]', '[]', '[]', '[]', ?)
                """,
                (user_id, campaign_id, anchor_turn_id, user_content, mentions_json, user_ts),
            )
            conn.execute(
                """
                INSERT INTO gm_chat_messages (
                    id, campaign_id, anchor_turn_id, role, content, mentions_json, sources_json, proposals_json, movement_proposals_json, chapter_proposals_json, spatial_access_proposals_json, character_proposals_json, created_at
                ) VALUES (?, ?, ?, 'assistant', ?, '[]', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    asst_id,
                    campaign_id,
                    anchor_turn_id,
                    assistant_content,
                    sources_json,
                    proposals_json,
                    movement_proposals_json,
                    chapter_proposals_json,
                    spatial_access_proposals_json,
                    character_proposals_json,
                    asst_ts,
                ),
            )

        return (
            GmChatMessage(
                id=user_id,
                campaign_id=campaign_id,
                anchor_turn_id=anchor_turn_id,
                role="user",
                content=user_content,
                mentions=list(user_mentions),
                sources=[],
                proposals=[],
                movement_proposals=[],
                chapter_proposals=[],
                spatial_access_proposals=[],
                character_proposals=[],
                created_at=user_ts,
            ),
            GmChatMessage(
                id=asst_id,
                campaign_id=campaign_id,
                anchor_turn_id=anchor_turn_id,
                role="assistant",
                content=assistant_content,
                mentions=[],
                sources=list(sources),
                proposals=proposals_list,
                movement_proposals=movement_proposals_list,
                chapter_proposals=chapter_proposals_list,
                spatial_access_proposals=spatial_access_proposals_list,
                character_proposals=character_proposals_list,
                created_at=asst_ts,
            ),
        )

    def attach_gm_message_proposal(
        self,
        campaign_id: str,
        message_id: str,
        proposal: GmCodexProposal,
    ) -> GmChatMessage:
        """Attach a new Codex proposal to an existing Neuromancer assistant message."""
        with self.db.transaction() as conn:
            row = conn.execute(
                """
                SELECT id, campaign_id, anchor_turn_id, role, content, mentions_json, sources_json, proposals_json, movement_proposals_json, chapter_proposals_json, spatial_access_proposals_json, character_proposals_json, created_at
                FROM gm_chat_messages
                WHERE campaign_id = ? AND id = ?
                """,
                (campaign_id, message_id),
            ).fetchone()
            if not row:
                raise KeyError(f"GM message '{message_id}' not found in campaign '{campaign_id}'.")
            if row["role"] != "assistant":
                raise ValueError("Codex proposals can only be attached to Neuromancer assistant messages.")
            msg = _row_to_gm_message(row)
            updated_proposals = [*msg.proposals, proposal]
            conn.execute(
                "UPDATE gm_chat_messages SET proposals_json = ? WHERE campaign_id = ? AND id = ?",
                (json.dumps([p.model_dump() for p in updated_proposals]), campaign_id, message_id),
            )
            return msg.model_copy(update={"proposals": updated_proposals})

    def update_gm_proposal_status(
        self,
        campaign_id: str,
        proposal_id: str,
        status: GmCodexProposalStatus,
        *,
        saved_lore_id: str | None = None,
        replace_lore_id: str | None = None,
        final_draft: WorldLoreNodeDraft | None = None,
    ) -> GmCodexProposal | None:
        """Update status (confirmed/cancelled) and saved metadata for a GM Codex proposal."""
        with self.db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT id, proposals_json
                FROM gm_chat_messages
                WHERE campaign_id = ? AND proposals_json != '[]'
                """,
                (campaign_id,),
            ).fetchall()
            for row in rows:
                try:
                    raw_list = json.loads(row["proposals_json"] or "[]")
                except Exception:
                    continue
                if not isinstance(raw_list, list):
                    continue
                parsed: list[GmCodexProposal] = []
                matched_idx = -1
                for item in raw_list:
                    try:
                        prop = GmCodexProposal.model_validate(item)
                    except Exception:
                        continue
                    if prop.id == proposal_id and matched_idx == -1:
                        matched_idx = len(parsed)
                    parsed.append(prop)
                if matched_idx == -1:
                    continue
                target = parsed[matched_idx]
                updates: dict[str, Any] = {"status": status}
                if saved_lore_id is not None:
                    updates["saved_lore_id"] = saved_lore_id
                if replace_lore_id is not None:
                    updates["replace_lore_id"] = replace_lore_id
                if final_draft is not None:
                    updates["draft"] = final_draft
                updated_prop = target.model_copy(update=updates)
                parsed[matched_idx] = updated_prop
                conn.execute(
                    "UPDATE gm_chat_messages SET proposals_json = ? WHERE id = ?",
                    (json.dumps([p.model_dump() for p in parsed]), row["id"]),
                )
                return updated_prop
            return None

    def clear_gm_messages_for_branch(
        self,
        campaign_id: str,
        valid_turn_ids: set[str] | list[str],
    ) -> int:
        """Delete GM Talk messages visible on the active branch without disturbing sibling branches."""
        clause, params = _branch_filter_clause(valid_turn_ids)
        with self.db.transaction() as conn:
            cur = conn.execute(
                f"DELETE FROM gm_chat_messages WHERE campaign_id = ? AND {clause}",
                [campaign_id, *params],
            )
            return int(cur.rowcount or 0)

    def get_gm_movement_proposal(
        self,
        campaign_id: str,
        proposal_id: str,
        *,
        valid_turn_ids: set[str] | list[str] | None = None,
    ) -> tuple[str, GmMovementProposal] | None:
        """Return (message_id, proposal) for a GM movement proposal on the active branch (or any branch if valid_turn_ids is None)."""
        clause, params = (
            _branch_filter_clause(valid_turn_ids)
            if valid_turn_ids is not None
            else ("1=1", [])
        )
        with self.db.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT id, movement_proposals_json
                FROM gm_chat_messages
                WHERE campaign_id = ? AND {clause} AND movement_proposals_json != '[]'
                """,
                [campaign_id, *params],
            ).fetchall()
            for row in rows:
                try:
                    raw_list = json.loads(row["movement_proposals_json"] or "[]")
                except Exception:
                    continue
                if not isinstance(raw_list, list):
                    continue
                for item in raw_list:
                    try:
                        prop = GmMovementProposal.model_validate(item)
                    except Exception:
                        continue
                    if prop.id == proposal_id:
                        return str(row["id"]), prop
            return None

    def update_gm_movement_proposal_status(
        self,
        campaign_id: str,
        proposal_id: str,
        status: GmCodexProposalStatus,
        *,
        valid_turn_ids: set[str] | list[str] | None = None,
        final_draft: GmMovementPlanProposalDraft | None = None,
        expected_status: GmCodexProposalStatus | None = None,
    ) -> GmMovementProposal | None:
        """Update status and optional edited draft for a GM movement proposal."""
        clause, params = (
            _branch_filter_clause(valid_turn_ids)
            if valid_turn_ids is not None
            else ("1=1", [])
        )
        with self.db.transaction() as conn:
            rows = conn.execute(
                f"""
                SELECT id, movement_proposals_json
                FROM gm_chat_messages
                WHERE campaign_id = ? AND {clause} AND movement_proposals_json != '[]'
                """,
                [campaign_id, *params],
            ).fetchall()
            for row in rows:
                try:
                    raw_list = json.loads(row["movement_proposals_json"] or "[]")
                except Exception:
                    continue
                if not isinstance(raw_list, list):
                    continue
                parsed: list[GmMovementProposal] = []
                matched_idx = -1
                for item in raw_list:
                    try:
                        prop = GmMovementProposal.model_validate(item)
                    except Exception:
                        continue
                    if prop.id == proposal_id and matched_idx == -1:
                        matched_idx = len(parsed)
                    parsed.append(prop)
                if matched_idx == -1:
                    continue
                target = parsed[matched_idx]
                if expected_status is not None and target.status != expected_status:
                    return None
                updates: dict[str, Any] = {"status": status}
                if final_draft is not None:
                    updates["draft"] = final_draft
                updated_prop = target.model_copy(update=updates)
                parsed[matched_idx] = updated_prop
                conn.execute(
                    "UPDATE gm_chat_messages SET movement_proposals_json = ? WHERE id = ? AND campaign_id = ?",
                    (json.dumps([p.model_dump() for p in parsed]), row["id"], campaign_id),
                )
                return updated_prop
            return None

    def get_gm_chapter_proposal(
        self,
        campaign_id: str,
        proposal_id: str,
        *,
        valid_turn_ids: set[str] | list[str] | None = None,
    ) -> tuple[str, GmChapterProposal] | None:
        """Return (message_id, proposal) for a GM chapter proposal on the active branch."""
        clause, params = (
            _branch_filter_clause(valid_turn_ids)
            if valid_turn_ids is not None
            else ("1=1", [])
        )
        with self.db.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT id, chapter_proposals_json
                FROM gm_chat_messages
                WHERE campaign_id = ? AND {clause} AND chapter_proposals_json != '[]'
                """,
                [campaign_id, *params],
            ).fetchall()
            for row in rows:
                try:
                    raw_list = json.loads(row["chapter_proposals_json"] or "[]")
                except Exception:
                    continue
                if not isinstance(raw_list, list):
                    continue
                for item in raw_list:
                    try:
                        prop = GmChapterProposal.model_validate(item)
                    except Exception:
                        continue
                    if prop.id == proposal_id:
                        return str(row["id"]), prop
            return None

    def update_gm_chapter_proposal_status(
        self,
        campaign_id: str,
        proposal_id: str,
        status: GmCodexProposalStatus,
        *,
        valid_turn_ids: set[str] | list[str] | None = None,
        final_changes: list[GmChapterChangeItem] | None = None,
        expected_status: GmCodexProposalStatus | None = None,
    ) -> GmChapterProposal | None:
        """Update status and optional applied change items for a GM chapter proposal."""
        clause, params = (
            _branch_filter_clause(valid_turn_ids)
            if valid_turn_ids is not None
            else ("1=1", [])
        )
        with self.db.transaction() as conn:
            rows = conn.execute(
                f"""
                SELECT id, chapter_proposals_json
                FROM gm_chat_messages
                WHERE campaign_id = ? AND {clause} AND chapter_proposals_json != '[]'
                """,
                [campaign_id, *params],
            ).fetchall()
            for row in rows:
                try:
                    raw_list = json.loads(row["chapter_proposals_json"] or "[]")
                except Exception:
                    continue
                if not isinstance(raw_list, list):
                    continue
                parsed: list[GmChapterProposal] = []
                matched_idx = -1
                for item in raw_list:
                    try:
                        prop = GmChapterProposal.model_validate(item)
                    except Exception:
                        continue
                    if prop.id == proposal_id and matched_idx == -1:
                        matched_idx = len(parsed)
                    parsed.append(prop)
                if matched_idx == -1:
                    continue
                target = parsed[matched_idx]
                if expected_status is not None and target.status != expected_status:
                    return None
                updates: dict[str, Any] = {"status": status}
                if final_changes is not None:
                    updates["changes"] = list(final_changes)
                updated_prop = target.model_copy(update=updates)
                parsed[matched_idx] = updated_prop
                conn.execute(
                    "UPDATE gm_chat_messages SET chapter_proposals_json = ? WHERE id = ? AND campaign_id = ?",
                    (json.dumps([p.model_dump() for p in parsed]), row["id"], campaign_id),
                )
                return updated_prop
            return None

    def get_gm_spatial_access_proposal(
        self,
        campaign_id: str,
        proposal_id: str,
        *,
        valid_turn_ids: set[str] | list[str] | None = None,
    ) -> tuple[str, GmSpatialAccessProposal] | None:
        """Return (message_id, proposal) for a GM spatial access proposal on the active branch."""
        clause, params = (
            _branch_filter_clause(valid_turn_ids)
            if valid_turn_ids is not None
            else ("1=1", [])
        )
        with self.db.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT id, spatial_access_proposals_json
                FROM gm_chat_messages
                WHERE campaign_id = ? AND {clause} AND spatial_access_proposals_json != '[]'
                """,
                [campaign_id, *params],
            ).fetchall()
            for row in rows:
                try:
                    raw_list = json.loads(row["spatial_access_proposals_json"] or "[]")
                except Exception:
                    continue
                if not isinstance(raw_list, list):
                    continue
                for item in raw_list:
                    try:
                        prop = GmSpatialAccessProposal.model_validate(item)
                    except Exception:
                        continue
                    if prop.id == proposal_id:
                        return str(row["id"]), prop
            return None

    def update_gm_spatial_access_proposal_status(
        self,
        campaign_id: str,
        proposal_id: str,
        status: GmSpatialAccessProposalStatus,
        *,
        valid_turn_ids: set[str] | list[str] | None = None,
        final_changes: list[GmSpatialAccessChangeItem] | None = None,
        expected_status: GmSpatialAccessProposalStatus | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> GmSpatialAccessProposal | None:
        """Update status and optional edited changes for a GM spatial access proposal."""
        clause, params = (
            _branch_filter_clause(valid_turn_ids)
            if valid_turn_ids is not None
            else ("1=1", [])
        )

        def _apply(active_conn: sqlite3.Connection) -> GmSpatialAccessProposal | None:
            rows = active_conn.execute(
                f"""
                SELECT id, spatial_access_proposals_json
                FROM gm_chat_messages
                WHERE campaign_id = ? AND {clause} AND spatial_access_proposals_json != '[]'
                """,
                [campaign_id, *params],
            ).fetchall()
            for row in rows:
                try:
                    raw_list = json.loads(row["spatial_access_proposals_json"] or "[]")
                except Exception:
                    continue
                if not isinstance(raw_list, list):
                    continue
                parsed: list[GmSpatialAccessProposal] = []
                matched_idx = -1
                for item in raw_list:
                    try:
                        prop = GmSpatialAccessProposal.model_validate(item)
                    except Exception:
                        continue
                    if prop.id == proposal_id and matched_idx == -1:
                        matched_idx = len(parsed)
                    parsed.append(prop)
                if matched_idx == -1:
                    continue
                target = parsed[matched_idx]
                if expected_status is not None and target.status != expected_status:
                    return None
                updates: dict[str, Any] = {"status": status}
                if final_changes is not None:
                    updates["changes"] = list(final_changes)
                updated_prop = target.model_copy(update=updates)
                parsed[matched_idx] = updated_prop
                active_conn.execute(
                    "UPDATE gm_chat_messages SET spatial_access_proposals_json = ? WHERE id = ? AND campaign_id = ?",
                    (json.dumps([p.model_dump() for p in parsed]), row["id"], campaign_id),
                )
                return updated_prop
            return None

        if conn is not None:
            return _apply(conn)
        with self.db.transaction() as own_conn:
            return _apply(own_conn)

    def get_gm_character_proposal(
        self, campaign_id: str, proposal_id: str, *, valid_turn_ids: set[str] | list[str] | None = None
    ) -> tuple[str, GmCharacterProposal] | None:
        """Return (message_id, proposal) for a GM NPC creation proposal on the active branch."""
        clause, params = _branch_filter_clause(valid_turn_ids) if valid_turn_ids is not None else ("1=1", [])
        with self.db.connection() as conn:
            rows = conn.execute(
                f"SELECT id, character_proposals_json FROM gm_chat_messages WHERE campaign_id = ? AND {clause} AND character_proposals_json != '[]'",
                [campaign_id, *params],
            ).fetchall()
            for row in rows:
                try:
                    raw_list = json.loads(row["character_proposals_json"] or "[]")
                except Exception:
                    continue
                for item in raw_list if isinstance(raw_list, list) else []:
                    try:
                        prop = GmCharacterProposal.model_validate(item)
                    except Exception:
                        continue
                    if prop.id == proposal_id:
                        return str(row["id"]), prop
            return None

    def update_gm_character_proposal_status(
        self,
        campaign_id: str,
        proposal_id: str,
        status: GmCodexProposalStatus,
        *,
        valid_turn_ids: set[str] | list[str] | None = None,
        final_draft: GmCharacterProposalDraft | None = None,
        created_character_id: str | None = None,
        duplicate_name_warning: str | None = None,
        resolved_at: str | None = None,
        expected_status: GmCodexProposalStatus | None = None,
    ) -> GmCharacterProposal | None:
        """Update status and optional draft/metadata for a GM NPC creation proposal."""
        clause, params = _branch_filter_clause(valid_turn_ids) if valid_turn_ids is not None else ("1=1", [])
        with self.db.transaction() as conn:
            rows = conn.execute(
                f"SELECT id, character_proposals_json FROM gm_chat_messages WHERE campaign_id = ? AND {clause} AND character_proposals_json != '[]'",
                [campaign_id, *params],
            ).fetchall()
            for row in rows:
                try:
                    raw_list = json.loads(row["character_proposals_json"] or "[]")
                except Exception:
                    continue
                if not isinstance(raw_list, list):
                    continue
                parsed: list[GmCharacterProposal] = []
                matched_idx = -1
                for item in raw_list:
                    try:
                        prop = GmCharacterProposal.model_validate(item)
                    except Exception:
                        continue
                    if prop.id == proposal_id and matched_idx == -1:
                        matched_idx = len(parsed)
                    parsed.append(prop)
                if matched_idx == -1:
                    continue
                target = parsed[matched_idx]
                if expected_status is not None and target.status != expected_status:
                    return None
                updates: dict[str, Any] = {"status": status}
                if final_draft is not None:
                    updates["draft"] = final_draft
                if created_character_id is not None:
                    updates["created_character_id"] = created_character_id
                if duplicate_name_warning is not None or final_draft is not None:
                    updates["duplicate_name_warning"] = duplicate_name_warning
                if resolved_at is not None:
                    updates["resolved_at"] = resolved_at
                updated_prop = target.model_copy(update=updates)
                parsed[matched_idx] = updated_prop
                conn.execute(
                    "UPDATE gm_chat_messages SET character_proposals_json = ? WHERE id = ? AND campaign_id = ?",
                    (json.dumps([p.model_dump() for p in parsed]), row["id"], campaign_id),
                )
                return updated_prop
            return None

    def list_all_gm_messages(self, campaign_id: str) -> list[dict[str, Any]]:
        """Return raw GM Talk rows across all branches of a campaign for `.zcc` v2 export."""
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, campaign_id, anchor_turn_id, role, content, mentions_json, sources_json, proposals_json, movement_proposals_json, chapter_proposals_json, spatial_access_proposals_json, character_proposals_json, created_at
                FROM gm_chat_messages
                WHERE campaign_id = ?
                ORDER BY created_at ASC, rowid ASC
                """,
                (campaign_id,),
            ).fetchall()
            return [dict(r) for r in rows]
