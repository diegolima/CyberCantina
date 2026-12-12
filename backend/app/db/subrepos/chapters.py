"""Branch-aware SQLite persistence for user-defined campaign chapters."""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Sequence
from typing import Literal, Protocol

from app.db.connection import ConnectionManager
from app.db.repos.base import utc_now_iso
from app.errors import DomainConflictError
from app.schemas.chapter import (
    CampaignChapterRecord,
    ChapterLengthPreset,
    ChapterMergeDirection,
    ChapterPovMode,
    ChapterStatus,
)
from app.schemas.turn import CampaignRecord, CampaignStateBundle, TurnNodeRecord


class ChapterBoundaryConflictError(DomainConflictError):
    """Raised when a chapter contiguity, reopen, or turn-deletion boundary rule is violated."""


class _GetCampaignFn(Protocol):
    def __call__(self, campaign_id: str, owner_id: str | None = None) -> CampaignRecord: ...


class _GetBranchTurnChainFn(Protocol):
    def __call__(self, leaf_turn_id: str, campaign_id: str | None = None) -> list[TurnNodeRecord]: ...


class _GetCampaignStateBundleFn(Protocol):
    def __call__(self, campaign_id: str, owner_id: str | None = None) -> CampaignStateBundle: ...


def _row_to_chapter_base(row: sqlite3.Row) -> dict[str, object]:
    return {
        "id": str(row["id"]),
        "campaign_id": str(row["campaign_id"]),
        "start_turn_id": str(row["start_turn_id"]),
        "end_turn_id": str(row["end_turn_id"]),
        "title": str(row["title"] or ""),
        "summary": str(row["summary"] or ""),
        "novel_prose": str(row["novel_prose"] or ""),
        "status": str(row["status"] or "draft"),
        "error_message": row["error_message"],
        "user_edited": bool(row["user_edited"]),
        "pov_mode": str(row["pov_mode"] or "third_person"),
        "length_preset": str(row["length_preset"] or "standard"),
        "steering_note": str(row["steering_note"] or ""),
        "prose_model_name": row["prose_model_name"],
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _project_chapters_for_branch_refs(
    rows: list[sqlite3.Row],
    turn_refs: Sequence[tuple[str, int]],
) -> list[CampaignChapterRecord]:
    """Filter chapter rows to the active branch `(turn_id, depth_index)` sequence."""
    idx_by_id = {tid: idx for idx, (tid, _depth) in enumerate(turn_refs)}
    matched: list[tuple[int, int, dict[str, object]]] = []
    for row in rows:
        base = _row_to_chapter_base(row)
        start_idx = idx_by_id.get(str(base["start_turn_id"]))
        end_idx = idx_by_id.get(str(base["end_turn_id"]))
        if start_idx is None or end_idx is None or start_idx > end_idx:
            continue
        matched.append((start_idx, end_idx, base))

    matched.sort(key=lambda item: (item[0], item[1], str(item[2]["created_at"])))
    total = len(matched)
    records: list[CampaignChapterRecord] = []
    for pos, (start_idx, end_idx, base) in enumerate(matched):
        records.append(
            CampaignChapterRecord.model_validate(
                {
                    **base,
                    "chapter_number": pos + 1,
                    "start_turn_depth": turn_refs[start_idx][1],
                    "end_turn_depth": turn_refs[end_idx][1],
                    "turn_count": end_idx - start_idx + 1,
                    "is_latest_on_branch": pos == total - 1,
                }
            )
        )
    return records


def _project_chapters_for_branch(
    rows: list[sqlite3.Row],
    branch_turns: list[TurnNodeRecord],
) -> list[CampaignChapterRecord]:
    """Filter chapter rows to the active branch and compute dynamic chapter numbers."""
    return _project_chapters_for_branch_refs(
        rows, [(t.id, t.depth_index) for t in branch_turns]
    )


class ChaptersRepo:
    """Composed sub-repository for `campaign_chapters` persistence and contiguous branch invariants."""

    def __init__(
        self,
        db: ConnectionManager,
        *,
        get_campaign: _GetCampaignFn,
        get_branch_turn_chain: _GetBranchTurnChainFn,
        get_campaign_state_bundle: _GetCampaignStateBundleFn,
    ) -> None:
        self.db = db
        self._get_campaign = get_campaign
        self._get_branch_turn_chain = get_branch_turn_chain
        self._get_campaign_state_bundle = get_campaign_state_bundle

    def _fetch_campaign_chapter_rows(
        self, conn: sqlite3.Connection, campaign_id: str
    ) -> list[sqlite3.Row]:
        return conn.execute(
            """
            SELECT id, campaign_id, start_turn_id, end_turn_id, title, summary,
                   novel_prose, status, error_message, user_edited, pov_mode,
                   length_preset, steering_note, prose_model_name, created_at, updated_at
            FROM campaign_chapters
            WHERE campaign_id = ?
            ORDER BY created_at ASC, rowid ASC
            """,
            (campaign_id,),
        ).fetchall()

    def _active_branch_turns_locked(
        self, campaign_id: str, owner_id: str | None = None
    ) -> tuple[CampaignRecord, list[TurnNodeRecord]]:
        campaign = self._get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            return campaign, []
        branch_turns = self._get_branch_turn_chain(
            campaign.active_leaf_turn_id, campaign_id=campaign_id
        )
        return campaign, branch_turns

    def list_campaign_chapters_for_branch_conn(
        self,
        conn: sqlite3.Connection,
        campaign_id: str,
        branch_turns: list[TurnNodeRecord],
    ) -> list[CampaignChapterRecord]:
        """List active-branch chapters on a caller-owned connection without closing it."""
        if not branch_turns:
            return []
        rows = self._fetch_campaign_chapter_rows(conn, campaign_id)
        return _project_chapters_for_branch(rows, branch_turns)

    def list_campaign_chapters_for_branch_refs_conn(
        self,
        conn: sqlite3.Connection,
        campaign_id: str,
        turn_refs: Sequence[tuple[str, int]],
    ) -> list[CampaignChapterRecord]:
        """List active-branch chapters from lightweight `(turn_id, depth_index)` tuples."""
        if not turn_refs:
            return []
        rows = self._fetch_campaign_chapter_rows(conn, campaign_id)
        return _project_chapters_for_branch_refs(rows, turn_refs)

    def list_campaign_chapters_for_branch(
        self,
        campaign_id: str,
        branch_turns: list[TurnNodeRecord],
    ) -> list[CampaignChapterRecord]:
        """List active-branch chapters in chronological order with dynamic 1..N numbering."""
        if not branch_turns:
            return []
        with self.db.connection() as conn:
            return self.list_campaign_chapters_for_branch_conn(conn, campaign_id, branch_turns)

    def get_campaign_chapter_on_branch(
        self,
        campaign_id: str,
        chapter_id: str,
        branch_turns: list[TurnNodeRecord],
    ) -> CampaignChapterRecord | None:
        """Return a specific chapter if it belongs to the provided active branch turns."""
        for ch in self.list_campaign_chapters_for_branch(campaign_id, branch_turns):
            if ch.id == chapter_id:
                return ch
        return None

    def validate_next_chapter_span(
        self,
        campaign_id: str,
        end_turn_id: str,
        *,
        owner_id: str | None = None,
    ) -> tuple[TurnNodeRecord, TurnNodeRecord, list[TurnNodeRecord]]:
        """Validate contiguous next chapter span on the active branch and return (start_turn, end_turn, slice)."""
        _campaign, branch_turns = self._active_branch_turns_locked(campaign_id, owner_id=owner_id)
        if len(branch_turns) < 2:
            raise ChapterBoundaryConflictError(
                "At least one completed turn after Turn #0 is required to close a chapter."
            )
        idx_by_id = {t.id: idx for idx, t in enumerate(branch_turns)}
        end_idx = idx_by_id.get(end_turn_id)
        if end_idx is None:
            raise ValueError(f"Turn '{end_turn_id}' does not belong to the active branch.")

        existing = self.list_campaign_chapters_for_branch(campaign_id, branch_turns)
        if not existing:
            start_idx = 0
        else:
            last_end_idx = idx_by_id[existing[-1].end_turn_id]
            start_idx = last_end_idx + 1

        if start_idx >= len(branch_turns):
            raise ChapterBoundaryConflictError(
                "All turns on the active branch are already covered by closed chapters."
            )
        if end_idx < start_idx:
            raise ChapterBoundaryConflictError(
                "Selected closing turn is already inside an existing closed chapter."
            )
        if branch_turns[end_idx].depth_index < 1:
            raise ChapterBoundaryConflictError(
                "A chapter must include at least one turn beyond Turn #0."
            )
        return branch_turns[start_idx], branch_turns[end_idx], branch_turns[start_idx : end_idx + 1]

    def create_campaign_chapter(
        self,
        campaign_id: str,
        end_turn_id: str,
        *,
        owner_id: str | None = None,
        title: str | None = None,
        summary: str | None = None,
        novel_prose: str | None = None,
        pov_mode: ChapterPovMode = "third_person",
        length_preset: ChapterLengthPreset = "standard",
        steering_note: str = "",
        generate: bool = True,
    ) -> tuple[CampaignChapterRecord, CampaignStateBundle]:
        """Persist the next contiguous chapter on the active branch."""
        self._get_campaign(campaign_id, owner_id=owner_id)
        now = utc_now_iso()
        chap_id = f"chap_{uuid.uuid4().hex[:12]}"
        clean_title = (title or "").strip()
        clean_summary = (summary or "").strip()
        clean_prose = novel_prose or ""
        clean_steering = (steering_note or "").strip()
        initial_status: ChapterStatus = "generating" if generate else ("ready" if clean_prose.strip() else "draft")
        user_edited = 1 if (not generate and (clean_title or clean_summary or clean_prose.strip())) else 0

        with self.db.transaction(immediate=True) as conn:
            _campaign, branch_turns = self._active_branch_turns_locked(campaign_id, owner_id=owner_id)
            if len(branch_turns) < 2:
                raise ChapterBoundaryConflictError(
                    "At least one completed turn after Turn #0 is required to close a chapter."
                )
            idx_by_id = {t.id: idx for idx, t in enumerate(branch_turns)}
            end_idx = idx_by_id.get(end_turn_id)
            if end_idx is None:
                raise ValueError(f"Turn '{end_turn_id}' does not belong to the active branch.")
            rows = self._fetch_campaign_chapter_rows(conn, campaign_id)
            existing = _project_chapters_for_branch(rows, branch_turns)
            start_idx = 0 if not existing else idx_by_id[existing[-1].end_turn_id] + 1
            if start_idx >= len(branch_turns):
                raise ChapterBoundaryConflictError(
                    "All turns on the active branch are already covered by closed chapters."
                )
            if end_idx < start_idx:
                raise ChapterBoundaryConflictError(
                    "Selected closing turn is already inside an existing closed chapter."
                )
            if branch_turns[end_idx].depth_index < 1:
                raise ChapterBoundaryConflictError(
                    "A chapter must include at least one turn beyond Turn #0."
                )

            start_turn_id = branch_turns[start_idx].id
            conn.execute(
                """
                INSERT INTO campaign_chapters (
                    id, campaign_id, start_turn_id, end_turn_id, title, summary,
                    novel_prose, status, error_message, user_edited, pov_mode,
                    length_preset, steering_note, prose_model_name, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    chap_id,
                    campaign_id,
                    start_turn_id,
                    end_turn_id,
                    clean_title,
                    clean_summary,
                    clean_prose,
                    initial_status,
                    user_edited,
                    pov_mode,
                    length_preset,
                    clean_steering,
                    now,
                    now,
                ),
            )

        bundle = self._get_campaign_state_bundle(campaign_id, owner_id=owner_id)
        created = next((c for c in bundle.chapters if c.id == chap_id), None)
        if created is None:
            raise KeyError(f"Created chapter '{chap_id}' missing from active branch.")
        return created, bundle

    def update_campaign_chapter_content(
        self,
        campaign_id: str,
        chapter_id: str,
        *,
        owner_id: str | None = None,
        title: str | None = None,
        summary: str | None = None,
        novel_prose: str | None = None,
    ) -> CampaignStateBundle:
        """Manually edit a chapter's title, one-line summary, or Markdown novel prose."""
        _campaign, branch_turns = self._active_branch_turns_locked(campaign_id, owner_id=owner_id)
        existing = self.get_campaign_chapter_on_branch(campaign_id, chapter_id, branch_turns)
        if existing is None:
            raise KeyError(f"Chapter '{chapter_id}' not found on the active branch.")
        if existing.status == "generating":
            raise ChapterBoundaryConflictError("Cannot edit a chapter while generation is in progress.")

        new_title = existing.title if title is None else title.strip()
        new_summary = existing.summary if summary is None else summary.strip()
        new_prose = existing.novel_prose if novel_prose is None else novel_prose
        new_status: ChapterStatus = "ready" if new_prose.strip() else "draft"

        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE campaign_chapters
                SET title = ?, summary = ?, novel_prose = ?, status = ?,
                    error_message = NULL, user_edited = 1, updated_at = ?
                WHERE campaign_id = ? AND id = ?
                """,
                (new_title, new_summary, new_prose, new_status, utc_now_iso(), campaign_id, chapter_id),
            )

        return self._get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def update_campaign_chapter_generation(
        self,
        campaign_id: str,
        chapter_id: str,
        *,
        status: ChapterStatus,
        title: str | None = None,
        summary: str | None = None,
        novel_prose: str | None = None,
        error_message: str | None = None,
        clear_error: bool = False,
        user_edited: bool | None = None,
        pov_mode: ChapterPovMode | None = None,
        length_preset: ChapterLengthPreset | None = None,
        steering_note: str | None = None,
        prose_model_name: str | None = None,
    ) -> None:
        """Update generation state, streamed prose, or metadata for a chapter row."""
        sets: list[str] = ["status = ?", "updated_at = ?"]
        params: list[object] = [status, utc_now_iso()]
        if title is not None:
            sets.append("title = ?")
            params.append(title)
        if summary is not None:
            sets.append("summary = ?")
            params.append(summary)
        if novel_prose is not None:
            sets.append("novel_prose = ?")
            params.append(novel_prose)
        if clear_error:
            sets.append("error_message = NULL")
        elif error_message is not None:
            sets.append("error_message = ?")
            params.append(error_message)
        if user_edited is not None:
            sets.append("user_edited = ?")
            params.append(1 if user_edited else 0)
        if pov_mode is not None:
            sets.append("pov_mode = ?")
            params.append(pov_mode)
        if length_preset is not None:
            sets.append("length_preset = ?")
            params.append(length_preset)
        if steering_note is not None:
            sets.append("steering_note = ?")
            params.append(steering_note)
        if prose_model_name is not None:
            sets.append("prose_model_name = ?")
            params.append(prose_model_name)

        params.extend([campaign_id, chapter_id])
        with self.db.transaction() as conn:
            conn.execute(
                f"UPDATE campaign_chapters SET {', '.join(sets)} WHERE campaign_id = ? AND id = ?",
                params,
            )

    def update_campaign_chapter_boundary(
        self,
        campaign_id: str,
        chapter_id: str,
        new_end_turn_id: str,
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Move a chapter's closing boundary while keeping all active-branch chapters contiguous."""
        self._get_campaign(campaign_id, owner_id=owner_id)
        now = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            _campaign, branch_turns = self._active_branch_turns_locked(campaign_id, owner_id=owner_id)
            idx_by_id = {t.id: idx for idx, t in enumerate(branch_turns)}
            new_end_idx = idx_by_id.get(new_end_turn_id)
            if new_end_idx is None:
                raise ValueError(f"Turn '{new_end_turn_id}' does not belong to the active branch.")

            rows = self._fetch_campaign_chapter_rows(conn, campaign_id)
            visible = _project_chapters_for_branch(rows, branch_turns)
            chap_pos = next((i for i, c in enumerate(visible) if c.id == chapter_id), None)
            if chap_pos is None:
                raise KeyError(f"Chapter '{chapter_id}' not found on the active branch.")

            chap = visible[chap_pos]
            if chap.status == "generating":
                raise ChapterBoundaryConflictError("Cannot move boundary while generation is in progress.")

            start_idx = idx_by_id[chap.start_turn_id]
            if new_end_idx < start_idx or branch_turns[new_end_idx].depth_index < 1:
                raise ChapterBoundaryConflictError(
                    "Chapter closing turn must remain at or after its opening turn (and at least Turn #1)."
                )

            if chap_pos < len(visible) - 1:
                next_chap = visible[chap_pos + 1]
                if next_chap.status == "generating":
                    raise ChapterBoundaryConflictError("Cannot shift boundary into a generating chapter.")
                next_end_idx = idx_by_id[next_chap.end_turn_id]
                if new_end_idx >= next_end_idx:
                    raise ChapterBoundaryConflictError(
                        "Cannot expand past the next chapter's closing turn; merge chapters instead."
                    )
                new_next_start_id = branch_turns[new_end_idx + 1].id
                conn.execute(
                    "UPDATE campaign_chapters SET start_turn_id = ?, updated_at = ? WHERE campaign_id = ? AND id = ?",
                    (new_next_start_id, now, campaign_id, next_chap.id),
                )

            conn.execute(
                "UPDATE campaign_chapters SET end_turn_id = ?, updated_at = ? WHERE campaign_id = ? AND id = ?",
                (new_end_turn_id, now, campaign_id, chapter_id),
            )

        return self._get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def split_campaign_chapter(
        self,
        campaign_id: str,
        chapter_id: str,
        split_after_turn_id: str,
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Split a chapter into two contiguous chapters after an interior turn."""
        self._get_campaign(campaign_id, owner_id=owner_id)
        now = utc_now_iso()
        new_chap_id = f"chap_{uuid.uuid4().hex[:12]}"
        with self.db.transaction(immediate=True) as conn:
            _campaign, branch_turns = self._active_branch_turns_locked(campaign_id, owner_id=owner_id)
            idx_by_id = {t.id: idx for idx, t in enumerate(branch_turns)}
            rows = self._fetch_campaign_chapter_rows(conn, campaign_id)
            visible = _project_chapters_for_branch(rows, branch_turns)
            chap = next((c for c in visible if c.id == chapter_id), None)
            if chap is None:
                raise KeyError(f"Chapter '{chapter_id}' not found on the active branch.")
            if chap.status == "generating":
                raise ChapterBoundaryConflictError("Cannot split a chapter while generation is in progress.")

            start_idx = idx_by_id[chap.start_turn_id]
            end_idx = idx_by_id[chap.end_turn_id]
            split_idx = idx_by_id.get(split_after_turn_id)
            if split_idx is None:
                raise ValueError(f"Turn '{split_after_turn_id}' does not belong to the active branch.")
            if split_idx < start_idx or split_idx >= end_idx or branch_turns[split_idx].depth_index < 1:
                raise ChapterBoundaryConflictError(
                    "Split turn must be inside the chapter (at least Turn #1) and before its final turn."
                )

            second_start_id = branch_turns[split_idx + 1].id
            conn.execute(
                "UPDATE campaign_chapters SET end_turn_id = ?, updated_at = ? WHERE campaign_id = ? AND id = ?",
                (split_after_turn_id, now, campaign_id, chapter_id),
            )
            conn.execute(
                """
                INSERT INTO campaign_chapters (
                    id, campaign_id, start_turn_id, end_turn_id, title, summary,
                    novel_prose, status, error_message, user_edited, pov_mode,
                    length_preset, steering_note, prose_model_name, created_at, updated_at
                ) VALUES (?, ?, ?, ?, '', '', '', 'draft', NULL, 0, ?, ?, '', NULL, ?, ?)
                """,
                (
                    new_chap_id,
                    campaign_id,
                    second_start_id,
                    chap.end_turn_id,
                    chap.pov_mode,
                    chap.length_preset,
                    now,
                    now,
                ),
            )

        return self._get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def merge_campaign_chapters(
        self,
        campaign_id: str,
        chapter_id: str,
        merge_with: ChapterMergeDirection,
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Merge a chapter into its immediate previous or next neighbor on the active branch."""
        self._get_campaign(campaign_id, owner_id=owner_id)
        now = utc_now_iso()
        with self.db.transaction(immediate=True) as conn:
            _campaign, branch_turns = self._active_branch_turns_locked(campaign_id, owner_id=owner_id)
            rows = self._fetch_campaign_chapter_rows(conn, campaign_id)
            visible = _project_chapters_for_branch(rows, branch_turns)
            pos = next((i for i, c in enumerate(visible) if c.id == chapter_id), None)
            if pos is None:
                raise KeyError(f"Chapter '{chapter_id}' not found on the active branch.")

            if merge_with == "prev":
                if pos == 0:
                    raise ChapterBoundaryConflictError("Chapter 1 has no previous chapter to merge with.")
                first, second = visible[pos - 1], visible[pos]
            else:
                if pos >= len(visible) - 1:
                    raise ChapterBoundaryConflictError("The latest chapter has no next chapter to merge with.")
                first, second = visible[pos], visible[pos + 1]

            if first.status == "generating" or second.status == "generating":
                raise ChapterBoundaryConflictError("Cannot merge while generation is in progress.")

            prose_parts = [p.strip() for p in (first.novel_prose, second.novel_prose) if p.strip()]
            merged_prose = "\n\n---\n\n".join(prose_parts)
            merged_title = first.title or second.title
            merged_summary = first.summary or second.summary
            merged_edited = 1 if (first.user_edited or second.user_edited) else 0
            merged_status: Literal["draft", "ready"] = "ready" if merged_prose else "draft"

            conn.execute(
                """
                UPDATE campaign_chapters
                SET end_turn_id = ?, title = ?, summary = ?, novel_prose = ?,
                    status = ?, error_message = NULL, user_edited = ?, updated_at = ?
                WHERE campaign_id = ? AND id = ?
                """,
                (
                    second.end_turn_id,
                    merged_title,
                    merged_summary,
                    merged_prose,
                    merged_status,
                    merged_edited,
                    now,
                    campaign_id,
                    first.id,
                ),
            )
            conn.execute(
                "DELETE FROM campaign_chapters WHERE campaign_id = ? AND id = ?",
                (campaign_id, second.id),
            )

        return self._get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def delete_latest_campaign_chapter(
        self,
        campaign_id: str,
        chapter_id: str,
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Reopen/delete the latest closed chapter on the active branch without deleting turns."""
        _campaign, branch_turns = self._active_branch_turns_locked(campaign_id, owner_id=owner_id)
        visible = self.list_campaign_chapters_for_branch(campaign_id, branch_turns)
        target = next((c for c in visible if c.id == chapter_id), None)
        if target is None:
            raise KeyError(f"Chapter '{chapter_id}' not found on the active branch.")
        if not target.is_latest_on_branch:
            raise ChapterBoundaryConflictError(
                "Only the latest closed chapter on this branch can be reopened directly. Merge or adjust boundaries for earlier chapters."
            )
        if target.status == "generating":
            raise ChapterBoundaryConflictError("Stop chapter generation before reopening this chapter.")

        with self.db.transaction() as conn:
            conn.execute(
                "DELETE FROM campaign_chapters WHERE campaign_id = ? AND id = ?",
                (campaign_id, chapter_id),
            )

        return self._get_campaign_state_bundle(campaign_id, owner_id=owner_id)
