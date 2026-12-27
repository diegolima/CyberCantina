"""Repository mixin for manual prose tweaking, revert, and scoped mass search/replace."""

from __future__ import annotations

from collections.abc import Sequence
import json
import sqlite3
from typing import Any

from app.db.repos.turns.slim_projections import _truncate_preview
from app.db.vector_backfill import reindex_turn_verbatim_entries
import app.db.vector_store as vs_module
from app.errors import (
    DomainBadRequestError,
    DomainConflictError,
    DomainNotFoundError,
    DomainUnprocessableError,
)
from app.schemas.prose_edit import (
    ProseReplaceScope,
    ProseReplaceTurnEditItem,
    ProseReplaceUndoItem,
    TurnProsePatchRecord,
)
from app.schemas.turn import SYNTHETIC_WAYPOINT_ACTORS

_PROSE_PREVIEW_MAX_CHARS = 220
_ERR_ACTIVE_CHAPTER_LOCK = (
    "Cannot edit prose for a turn inside a closed chapter. "
    "Edit the chapter markdown instead."
)
_ERR_OTHER_BRANCH_CHAPTER_LOCK = (
    "This turn is inside a closed chapter on another timeline and cannot be edited."
)
_ERR_PHASE5_PENDING = (
    "Cannot edit prose while State Sync (Phase 5) is pending for this turn."
)
_ERR_SYNTHETIC_TURN = "Cannot edit prose on arrival or fast-travel waypoint turns."
_ERR_EMPTY_PROSE = "Prose cannot be empty."


def _is_row_phase5_pending(telemetry_json: str | None) -> bool:
    if not telemetry_json:
        return False
    try:
        parsed = json.loads(str(telemetry_json))
    except Exception:
        return False
    return isinstance(parsed, dict) and bool(parsed.get("phase5_pending"))


def _collect_closed_chapter_turn_ids_conn(
    conn: sqlite3.Connection,
    campaign_id: str,
    active_branch_set: set[str] | None = None,
) -> tuple[set[str], set[str]]:
    """Return (all_closed_turn_ids, active_branch_closed_turn_ids) across all campaign chapters."""
    chapter_rows = conn.execute(
        """
        SELECT start_turn_id, end_turn_id
        FROM campaign_chapters
        WHERE campaign_id = ?
        """,
        (campaign_id,),
    ).fetchall()
    if not chapter_rows:
        return set(), set()

    parent_rows = conn.execute(
        "SELECT id, parent_turn_id FROM turn_nodes WHERE campaign_id = ?",
        (campaign_id,),
    ).fetchall()
    parent_by_id: dict[str, str | None] = {
        str(r["id"]): (str(r["parent_turn_id"]) if r["parent_turn_id"] else None)
        for r in parent_rows
    }

    all_closed: set[str] = set()
    active_closed: set[str] = set()
    for ch in chapter_rows:
        start_id = str(ch["start_turn_id"] or "")
        end_id = str(ch["end_turn_id"] or "")
        if not start_id or not end_id:
            continue
        is_active_chapter = (
            active_branch_set is not None
            and start_id in active_branch_set
            and end_id in active_branch_set
        )
        cur: str | None = end_id
        visited: set[str] = set()
        span_ids: list[str] = []
        while cur and cur not in visited:
            visited.add(cur)
            span_ids.append(cur)
            if cur == start_id:
                break
            cur = parent_by_id.get(cur)
        all_closed.update(span_ids)
        if is_active_chapter:
            active_closed.update(span_ids)

    return all_closed, active_closed


def _load_active_branch_ids_conn(
    conn: sqlite3.Connection,
    campaign_id: str,
    leaf_turn_id: str | None,
) -> list[str]:
    if not leaf_turn_id:
        return []
    rows = conn.execute(
        "SELECT id, parent_turn_id FROM turn_nodes WHERE campaign_id = ?",
        (campaign_id,),
    ).fetchall()
    parent_by_id: dict[str, str | None] = {
        str(r["id"]): (str(r["parent_turn_id"]) if r["parent_turn_id"] else None)
        for r in rows
    }
    if leaf_turn_id not in parent_by_id:
        return []
    chain: list[str] = []
    cur: str | None = leaf_turn_id
    visited: set[str] = set()
    while cur and cur not in visited:
        visited.add(cur)
        chain.append(cur)
        cur = parent_by_id.get(cur)
    chain.reverse()
    return chain


def _compute_descendant_leaf_counts(
    children_by_parent: dict[str, list[str]],
    root_ids: Sequence[str],
) -> dict[str, int]:
    """Compute distinct reachable leaf counts for all nodes bottom-up in O(N)."""
    leaf_counts: dict[str, int] = {}
    visited: set[str] = set()
    for start in root_ids:
        if start in leaf_counts:
            continue
        stack: list[tuple[str, bool]] = [(start, False)]
        while stack:
            node_id, expanded = stack.pop()
            if expanded:
                children = children_by_parent.get(node_id, [])
                if not children:
                    leaf_counts[node_id] = 1
                else:
                    leaf_counts[node_id] = max(1, sum(leaf_counts.get(c, 0) for c in children))
                continue
            if node_id in visited or node_id in leaf_counts:
                continue
            visited.add(node_id)
            stack.append((node_id, True))
            for child in children_by_parent.get(node_id, []):
                if child not in visited and child not in leaf_counts:
                    stack.append((child, False))
    return leaf_counts


def _count_descendant_branches_conn(
    conn: sqlite3.Connection,
    campaign_id: str,
    turn_id: str,
    *,
    children_by_parent: dict[str, list[str]] | None = None,
) -> int:
    """Count distinct timeline leaves reachable from turn_id (>= 2 means shared ancestor)."""
    if children_by_parent is None:
        rows = conn.execute(
            "SELECT id, parent_turn_id FROM turn_nodes WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchall()
        children_by_parent = {}
        for r in rows:
            pid = str(r["parent_turn_id"]) if r["parent_turn_id"] else ""
            if pid:
                children_by_parent.setdefault(pid, []).append(str(r["id"]))

    leaf_count = 0
    stack = [turn_id]
    visited: set[str] = set()
    while stack:
        node_id = stack.pop()
        if node_id in visited:
            continue
        visited.add(node_id)
        children = children_by_parent.get(node_id, [])
        if not children:
            leaf_count += 1
        else:
            stack.extend(children)
    return max(1, leaf_count)


def _format_shared_branch_warning(branch_count: int) -> str | None:
    if branch_count > 1:
        return f"Shared with {branch_count} branches — this edit updates all of them."
    return None


def _make_patch_record(
    campaign_id: str,
    turn_id: str,
    depth_index: int,
    raw_prose: str,
    original_raw_prose: str | None,
) -> TurnProsePatchRecord:
    return TurnProsePatchRecord(
        turn_id=turn_id,
        campaign_id=campaign_id,
        depth_index=depth_index,
        raw_prose=raw_prose,
        original_raw_prose=original_raw_prose,
        raw_prose_preview=_truncate_preview(raw_prose, _PROSE_PREVIEW_MAX_CHARS),
    )


def _compute_next_original_raw_prose(
    *,
    current_raw_prose: str,
    current_original_raw_prose: str | None,
    new_prose: str,
) -> str | None:
    if new_prose == current_raw_prose:
        return current_original_raw_prose
    if current_original_raw_prose is None:
        return current_raw_prose
    if new_prose == current_original_raw_prose:
        return None
    return current_original_raw_prose


def _require_campaign_row_conn(
    conn: sqlite3.Connection,
    campaign_id: str,
    owner_id: str | None,
) -> sqlite3.Row:
    if owner_id is not None:
        row = conn.execute(
            "SELECT id, character_id, active_leaf_turn_id FROM campaigns WHERE id = ? AND owner_id = ?",
            (campaign_id, owner_id),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT id, character_id, active_leaf_turn_id FROM campaigns WHERE id = ?",
            (campaign_id,),
        ).fetchone()
    if not row:
        raise DomainNotFoundError("Campaign not found.")
    return row


def _validate_turn_editable(
    row: sqlite3.Row,
    *,
    all_closed: set[str],
    active_closed: set[str],
) -> None:
    tid = str(row["id"])
    actor_id = str(row["actor_id"] or "")
    if actor_id in SYNTHETIC_WAYPOINT_ACTORS:
        raise DomainBadRequestError(_ERR_SYNTHETIC_TURN)
    if _is_row_phase5_pending(row["telemetry_json"]):
        raise DomainConflictError(_ERR_PHASE5_PENDING)
    if tid in all_closed:
        if tid in active_closed:
            raise DomainConflictError(_ERR_ACTIVE_CHAPTER_LOCK)
        raise DomainConflictError(_ERR_OTHER_BRANCH_CHAPTER_LOCK)


class TurnsProseEditMixin:
    """In-place canonical raw_prose tweaking, revert, and atomic batch replace operations."""

    _connect: Any

    def update_turn_prose(
        self,
        campaign_id: str,
        turn_id: str,
        *,
        new_prose: str,
        owner_id: str | None = None,
    ) -> tuple[TurnProsePatchRecord, str | None]:
        """Edit a single unchaptered turn's canonical raw_prose and maintain original_raw_prose."""
        if not new_prose or not new_prose.strip():
            raise DomainUnprocessableError(_ERR_EMPTY_PROSE)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            camp_row = _require_campaign_row_conn(conn, campaign_id, owner_id)
            row = conn.execute(
                """
                SELECT id, depth_index, actor_id, raw_prose, original_raw_prose, telemetry_json
                FROM turn_nodes
                WHERE id = ? AND campaign_id = ?
                """,
                (turn_id, campaign_id),
            ).fetchone()
            if not row:
                raise DomainNotFoundError("Turn not found in campaign.")

            active_branch_ids = _load_active_branch_ids_conn(
                conn, campaign_id, str(camp_row["active_leaf_turn_id"] or "") or None
            )
            all_closed, active_closed = _collect_closed_chapter_turn_ids_conn(
                conn, campaign_id, set(active_branch_ids)
            )
            _validate_turn_editable(row, all_closed=all_closed, active_closed=active_closed)

            cur_prose = str(row["raw_prose"] or "")
            cur_orig = str(row["original_raw_prose"]) if row["original_raw_prose"] is not None else None
            next_orig = _compute_next_original_raw_prose(
                current_raw_prose=cur_prose,
                current_original_raw_prose=cur_orig,
                new_prose=new_prose,
            )

            conn.execute(
                """
                UPDATE turn_nodes
                SET raw_prose = ?, original_raw_prose = ?
                WHERE id = ? AND campaign_id = ?
                """,
                (new_prose, next_orig, turn_id, campaign_id),
            )
            conn.commit()
            branch_count = _count_descendant_branches_conn(conn, campaign_id, turn_id)
            return (
                _make_patch_record(
                    campaign_id,
                    turn_id,
                    int(row["depth_index"] or 0),
                    new_prose,
                    next_orig,
                ),
                _format_shared_branch_warning(branch_count),
            )
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def revert_turn_prose(
        self,
        campaign_id: str,
        turn_id: str,
        *,
        owner_id: str | None = None,
    ) -> tuple[TurnProsePatchRecord, str | None]:
        """Restore a tweaked turn's raw_prose back to its original_raw_prose."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            camp_row = _require_campaign_row_conn(conn, campaign_id, owner_id)
            row = conn.execute(
                """
                SELECT id, depth_index, actor_id, raw_prose, original_raw_prose, telemetry_json
                FROM turn_nodes
                WHERE id = ? AND campaign_id = ?
                """,
                (turn_id, campaign_id),
            ).fetchone()
            if not row:
                raise DomainNotFoundError("Turn not found in campaign.")

            active_branch_ids = _load_active_branch_ids_conn(
                conn, campaign_id, str(camp_row["active_leaf_turn_id"] or "") or None
            )
            all_closed, active_closed = _collect_closed_chapter_turn_ids_conn(
                conn, campaign_id, set(active_branch_ids)
            )
            _validate_turn_editable(row, all_closed=all_closed, active_closed=active_closed)

            if row["original_raw_prose"] is None:
                raise DomainBadRequestError("This turn has no manual prose edits to revert.")

            restored_prose = str(row["original_raw_prose"])
            conn.execute(
                """
                UPDATE turn_nodes
                SET raw_prose = ?, original_raw_prose = NULL
                WHERE id = ? AND campaign_id = ?
                """,
                (restored_prose, turn_id, campaign_id),
            )
            conn.commit()
            branch_count = _count_descendant_branches_conn(conn, campaign_id, turn_id)
            return (
                _make_patch_record(
                    campaign_id,
                    turn_id,
                    int(row["depth_index"] or 0),
                    restored_prose,
                    None,
                ),
                _format_shared_branch_warning(branch_count),
            )
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def get_prose_replace_candidates(
        self,
        campaign_id: str,
        *,
        owner_id: str | None = None,
        scope: ProseReplaceScope,
        working_memory_turns: int,
        leaf_turn_id: str | None = None,
    ) -> dict[str, Any]:
        """Load eligible unchaptered turns for dry-run literal search/replace on a branch."""
        conn = self._connect()
        try:
            camp_row = _require_campaign_row_conn(conn, campaign_id, owner_id)
            eff_leaf = (leaf_turn_id or "").strip() or (
                str(camp_row["active_leaf_turn_id"] or "").strip() or None
            )
            if not eff_leaf:
                return {
                    "candidates": [],
                    "scanned_turn_count": 0,
                    "skipped_closed_chapter_count": 0,
                    "skipped_synthetic_count": 0,
                    "skipped_pending_count": 0,
                }

            all_tree_rows = conn.execute(
                "SELECT id, parent_turn_id FROM turn_nodes WHERE campaign_id = ?",
                (campaign_id,),
            ).fetchall()
            parent_by_id: dict[str, str | None] = {}
            children_by_parent: dict[str, list[str]] = {}
            for r in all_tree_rows:
                rid = str(r["id"])
                pid = str(r["parent_turn_id"]) if r["parent_turn_id"] else None
                parent_by_id[rid] = pid
                if pid:
                    children_by_parent.setdefault(pid, []).append(rid)

            if eff_leaf not in parent_by_id:
                raise DomainNotFoundError("Turn not found in campaign.")

            branch_ids: list[str] = []
            cur: str | None = eff_leaf
            visited: set[str] = set()
            while cur and cur not in visited:
                visited.add(cur)
                branch_ids.append(cur)
                cur = parent_by_id.get(cur)
            branch_ids.reverse()

            all_closed, _active_closed = _collect_closed_chapter_turn_ids_conn(
                conn, campaign_id, set(branch_ids)
            )
            target_ids = (
                branch_ids[-max(1, int(working_memory_turns)) :]
                if scope == "working_memory"
                else branch_ids
            )
            if not target_ids:
                return {
                    "candidates": [],
                    "scanned_turn_count": 0,
                    "skipped_closed_chapter_count": 0,
                    "skipped_synthetic_count": 0,
                    "skipped_pending_count": 0,
                }

            row_by_id: dict[str, sqlite3.Row] = {}
            for start in range(0, len(target_ids), 500):
                chunk = target_ids[start : start + 500]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"""
                    SELECT id, depth_index, actor_id, raw_prose, original_raw_prose, telemetry_json
                    FROM turn_nodes
                    WHERE campaign_id = ? AND id IN ({placeholders})
                    """,
                    (campaign_id, *chunk),
                ).fetchall()
                for r in rows:
                    row_by_id[str(r["id"])] = r

            char_rows = conn.execute(
                """
                SELECT ch.id, ch.name
                FROM characters ch
                LEFT JOIN campaign_characters cc
                  ON cc.character_id = ch.id AND cc.campaign_id = ?
                WHERE cc.campaign_id = ? OR ch.id = ?
                """,
                (campaign_id, campaign_id, str(camp_row["character_id"] or "")),
            ).fetchall()
            char_names = {str(r["id"]): str(r["name"]) for r in char_rows}

            leaf_counts = _compute_descendant_leaf_counts(
                children_by_parent, list(parent_by_id.keys())
            )
            candidates: list[dict[str, Any]] = []
            skipped_closed = 0
            skipped_synthetic = 0
            skipped_pending = 0

            for tid in target_ids:
                row = row_by_id.get(tid)
                if not row:
                    continue
                actor_id = str(row["actor_id"] or "")
                if actor_id in SYNTHETIC_WAYPOINT_ACTORS:
                    skipped_synthetic += 1
                    continue
                if tid in all_closed:
                    skipped_closed += 1
                    continue
                if _is_row_phase5_pending(row["telemetry_json"]):
                    skipped_pending += 1
                    continue

                actor_name = (
                    "Narrator"
                    if actor_id in ("__narrator__", "__solo__")
                    else char_names.get(actor_id, "Character")
                )
                branch_count = max(1, leaf_counts.get(tid, 1))
                candidates.append(
                    {
                        "turn_id": tid,
                        "depth_index": int(row["depth_index"] or 0),
                        "actor_name": actor_name,
                        "raw_prose": str(row["raw_prose"] or ""),
                        "already_edited": row["original_raw_prose"] is not None,
                        "shared_branch_warning": _format_shared_branch_warning(branch_count),
                    }
                )

            return {
                "candidates": candidates,
                "scanned_turn_count": len(candidates),
                "skipped_closed_chapter_count": skipped_closed,
                "skipped_synthetic_count": skipped_synthetic,
                "skipped_pending_count": skipped_pending,
            }
        finally:
            conn.close()

    def apply_prose_replace_batch(
        self,
        campaign_id: str,
        *,
        edits: Sequence[ProseReplaceTurnEditItem],
        owner_id: str | None = None,
    ) -> tuple[list[TurnProsePatchRecord], list[ProseReplaceUndoItem]]:
        """Atomically apply explicit per-turn prose replacements with optimistic concurrency."""
        if not edits:
            raise DomainBadRequestError("No prose edits were provided.")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            camp_row = _require_campaign_row_conn(conn, campaign_id, owner_id)
            active_branch_ids = _load_active_branch_ids_conn(
                conn, campaign_id, str(camp_row["active_leaf_turn_id"] or "") or None
            )
            all_closed, active_closed = _collect_closed_chapter_turn_ids_conn(
                conn, campaign_id, set(active_branch_ids)
            )

            seen_ids: set[str] = set()
            updated: list[TurnProsePatchRecord] = []
            undo_items: list[ProseReplaceUndoItem] = []

            for edit in edits:
                tid = edit.turn_id
                if tid in seen_ids:
                    raise DomainBadRequestError("Duplicate turn ID in replace batch.")
                seen_ids.add(tid)
                if not edit.new_prose or not edit.new_prose.strip():
                    raise DomainUnprocessableError(_ERR_EMPTY_PROSE)

                row = conn.execute(
                    """
                    SELECT id, depth_index, actor_id, raw_prose, original_raw_prose, telemetry_json
                    FROM turn_nodes
                    WHERE id = ? AND campaign_id = ?
                    """,
                    (tid, campaign_id),
                ).fetchone()
                if not row:
                    raise DomainNotFoundError("Turn not found in campaign.")
                _validate_turn_editable(row, all_closed=all_closed, active_closed=active_closed)

                cur_prose = str(row["raw_prose"] or "")
                if cur_prose != edit.expected_current_prose:
                    raise DomainConflictError(
                        "One or more turns changed since the preview was generated. "
                        "Refresh preview and try again."
                    )

                cur_orig = (
                    str(row["original_raw_prose"])
                    if row["original_raw_prose"] is not None
                    else None
                )
                next_orig = _compute_next_original_raw_prose(
                    current_raw_prose=cur_prose,
                    current_original_raw_prose=cur_orig,
                    new_prose=edit.new_prose,
                )
                conn.execute(
                    """
                    UPDATE turn_nodes
                    SET raw_prose = ?, original_raw_prose = ?
                    WHERE id = ? AND campaign_id = ?
                    """,
                    (edit.new_prose, next_orig, tid, campaign_id),
                )
                undo_items.append(
                    ProseReplaceUndoItem(
                        turn_id=tid,
                        previous_raw_prose=cur_prose,
                        previous_original_raw_prose=cur_orig,
                    )
                )
                updated.append(
                    _make_patch_record(
                        campaign_id,
                        tid,
                        int(row["depth_index"] or 0),
                        edit.new_prose,
                        next_orig,
                    )
                )

            conn.commit()
            return updated, undo_items
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def undo_prose_replace_batch(
        self,
        campaign_id: str,
        *,
        items: Sequence[ProseReplaceUndoItem],
        owner_id: str | None = None,
    ) -> list[TurnProsePatchRecord]:
        """Atomically restore pre-batch (raw_prose, original_raw_prose) snapshots."""
        if not items:
            raise DomainBadRequestError("No undo items were provided.")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            camp_row = _require_campaign_row_conn(conn, campaign_id, owner_id)
            active_branch_ids = _load_active_branch_ids_conn(
                conn, campaign_id, str(camp_row["active_leaf_turn_id"] or "") or None
            )
            all_closed, active_closed = _collect_closed_chapter_turn_ids_conn(
                conn, campaign_id, set(active_branch_ids)
            )

            seen_ids: set[str] = set()
            restored: list[TurnProsePatchRecord] = []
            for item in items:
                if item.turn_id in seen_ids:
                    raise DomainBadRequestError("Duplicate turn ID in undo batch.")
                seen_ids.add(item.turn_id)
                if not item.previous_raw_prose or not item.previous_raw_prose.strip():
                    raise DomainUnprocessableError(_ERR_EMPTY_PROSE)
                row = conn.execute(
                    """
                    SELECT id, depth_index, actor_id, raw_prose, original_raw_prose, telemetry_json
                    FROM turn_nodes
                    WHERE id = ? AND campaign_id = ?
                    """,
                    (item.turn_id, campaign_id),
                ).fetchone()
                if not row:
                    raise DomainNotFoundError("Turn not found in campaign.")
                _validate_turn_editable(row, all_closed=all_closed, active_closed=active_closed)

                conn.execute(
                    """
                    UPDATE turn_nodes
                    SET raw_prose = ?, original_raw_prose = ?
                    WHERE id = ? AND campaign_id = ?
                    """,
                    (
                        item.previous_raw_prose,
                        item.previous_original_raw_prose,
                        item.turn_id,
                        campaign_id,
                    ),
                )
                restored.append(
                    _make_patch_record(
                        campaign_id,
                        item.turn_id,
                        int(row["depth_index"] or 0),
                        item.previous_raw_prose,
                        item.previous_original_raw_prose,
                    )
                )

            conn.commit()
            return restored
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    async def reindex_modified_turn_verbatim_entries(
        self,
        campaign_id: str,
        turn_ids: Sequence[str],
    ) -> bool:
        """Rebuild and re-embed turn_verbatim vector rows for modified turn IDs."""
        return await reindex_turn_verbatim_entries(
            self._connect,
            vs_module._resolve_batch_embeddings,
            campaign_id=campaign_id,
            turn_ids=turn_ids,
        )
