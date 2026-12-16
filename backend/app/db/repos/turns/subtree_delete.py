"""Branch Graph subtree preview and atomic subtree/branch deletion repository mixin."""

from __future__ import annotations

from dataclasses import dataclass
import json
import sqlite3
from typing import Any

from app.db.repos.base import _chunked
from app.db.repos.chapters import ChapterBoundaryConflictError
from app.schemas.turn import (
    CampaignRecord,
    CampaignStateBundle,
    SYNTHETIC_WAYPOINT_ACTORS,
    TurnDeleteBlockingChapter,
    TurnDeleteBookmarkSummary,
    TurnDeletePreviewResponse,
    TurnDeleteScope,
)


@dataclass(frozen=True)
class _ResolvedSubtreePlan:
    """Internal resolved deletion plan shared between preview and atomic execution."""

    target: sqlite3.Row
    effective_root: sqlite3.Row
    surviving_parent: sqlite3.Row
    effective_scope: TurnDeleteScope
    can_prune_whole_branch: bool
    prune_branch_root: sqlite3.Row | None
    turn_by_id: dict[str, sqlite3.Row]
    active_branch_set: set[str]
    visible_children_by_parent: dict[str | None, list[sqlite3.Row]]
    hidden_swipe_ids: set[str]
    deleted_ids: list[str]
    deleted_set: set[str]
    blocking_chapters: list[TurnDeleteBlockingChapter]


def _is_bookmark_eligible_row(row: sqlite3.Row) -> bool:
    return (
        bool(row["is_bookmarked"])
        and int(row["depth_index"] or 0) > 0
        and str(row["actor_id"] or "") not in SYNTHETIC_WAYPOINT_ACTORS
    )


def _parse_post_turn_dict(raw_json: str | None) -> dict[str, Any]:
    if not raw_json:
        return {}
    try:
        parsed = json.loads(raw_json)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _build_visible_tree_index(
    turns: list[sqlite3.Row],
    active_branch_set: set[str],
) -> tuple[dict[str | None, list[sqlite3.Row]], set[str]]:
    """Mirror branchGraphLayout.ts primary-vs-unfollowed-swipe grouping."""
    raw_children_by_parent: dict[str | None, list[sqlite3.Row]] = {}
    for row in turns:
        parent_id = row["parent_turn_id"]
        raw_children_by_parent.setdefault(parent_id, []).append(row)

    visible_children_by_parent: dict[str | None, list[sqlite3.Row]] = {}
    hidden_swipe_ids: set[str] = set()

    for parent_id, raw_children in raw_children_by_parent.items():
        primary: list[sqlite3.Row] = []
        childless_inactive: list[sqlite3.Row] = []
        for child in raw_children:
            has_kids = len(raw_children_by_parent.get(child["id"], [])) > 0
            if (
                child["id"] in active_branch_set
                or has_kids
                or _is_bookmark_eligible_row(child)
            ):
                primary.append(child)
            else:
                childless_inactive.append(child)

        prompt_groups: dict[str, list[sqlite3.Row]] = {}
        for child in childless_inactive:
            prompt_groups.setdefault(str(child["user_message"] or ""), []).append(child)

        visible_for_parent = list(primary)
        primary_prompts = {str(p["user_message"] or "") for p in primary}
        for prompt_key, group in prompt_groups.items():
            if prompt_key in primary_prompts:
                for sw in group:
                    hidden_swipe_ids.add(sw["id"])
            else:
                visible_for_parent.append(group[-1])
                for sw in group[:-1]:
                    hidden_swipe_ids.add(sw["id"])

        visible_children_by_parent[parent_id] = visible_for_parent

    return visible_children_by_parent, hidden_swipe_ids


def _resolve_prune_branch_root(
    target: sqlite3.Row,
    *,
    turn_by_id: dict[str, sqlite3.Row],
    active_branch_set: set[str],
    visible_children_by_parent: dict[str | None, list[sqlite3.Row]],
    hidden_swipe_ids: set[str],
    include_anchored_swipes: bool,
) -> tuple[bool, sqlite3.Row | None]:
    """Walk upward from an alternate-branch turn to the first divergent node below its fork."""
    if (
        not include_anchored_swipes
        or target["id"] in active_branch_set
        or target["id"] in hidden_swipe_ids
    ):
        return False, None

    curr = target
    seen: set[str] = {curr["id"]}
    while curr["parent_turn_id"] and curr["parent_turn_id"] in turn_by_id:
        parent = turn_by_id[curr["parent_turn_id"]]
        if parent["id"] in seen:
            break
        seen.add(parent["id"])
        if int(parent["depth_index"] or 0) <= 0 or parent["id"] in active_branch_set:
            break
        if len(visible_children_by_parent.get(parent["id"], [])) != 1:
            break
        curr = parent

    if curr["id"] == target["id"]:
        return False, None
    return True, curr


def _collect_blocking_chapters_conn(
    conn: sqlite3.Connection,
    *,
    campaign_id: str,
    deleted_ids: list[str],
    turn_by_id: dict[str, sqlite3.Row],
    active_branch_set: set[str],
) -> list[TurnDeleteBlockingChapter]:
    """Find any closed campaign_chapters across all timelines intersecting deleted_ids."""
    seen_ids: set[str] = set()
    chapters: list[TurnDeleteBlockingChapter] = []
    for batch in _chunked(deleted_ids):
        placeholders = ",".join("?" for _ in batch)
        rows = conn.execute(
            f"""
            SELECT id, title, start_turn_id, end_turn_id, user_edited
            FROM campaign_chapters
            WHERE campaign_id = ?
              AND (start_turn_id IN ({placeholders}) OR end_turn_id IN ({placeholders}))
            ORDER BY created_at ASC, rowid ASC
            """,
            [campaign_id, *batch, *batch],
        ).fetchall()
        for row in rows:
            cid = str(row["id"])
            if cid in seen_ids:
                continue
            seen_ids.add(cid)
            start_id = str(row["start_turn_id"])
            end_id = str(row["end_turn_id"])
            start_row = turn_by_id.get(start_id)
            end_row = turn_by_id.get(end_id)
            chapters.append(
                TurnDeleteBlockingChapter(
                    chapter_id=cid,
                    title=str(row["title"] or "") or "Untitled Chapter",
                    start_turn_depth=int(start_row["depth_index"] or 0) if start_row else 0,
                    end_turn_depth=int(end_row["depth_index"] or 0) if end_row else 0,
                    end_turn_id=end_id,
                    user_edited=bool(row["user_edited"]),
                    is_on_active_timeline=(
                        start_id in active_branch_set and end_id in active_branch_set
                    ),
                )
            )
    chapters.sort(key=lambda ch: (ch.start_turn_depth, ch.end_turn_depth, ch.title))
    return chapters


class TurnsSubtreeDeleteMixin:
    """Branch Graph subtree preview and atomic subtree/branch deletion."""

    @staticmethod
    def _resolve_subtree_plan_conn(
        conn: sqlite3.Connection,
        *,
        campaign: CampaignRecord,
        turn_id: str,
        scope: TurnDeleteScope,
        include_anchored_swipes: bool,
    ) -> _ResolvedSubtreePlan:
        turns = conn.execute(
            """
            SELECT id, parent_turn_id, depth_index, user_message, actor_id,
                   is_bookmarked, user_note, post_turn_json, created_at
            FROM turn_nodes
            WHERE campaign_id = ?
            ORDER BY depth_index ASC, created_at ASC, rowid ASC
            """,
            (campaign.id,),
        ).fetchall()
        turn_by_id = {str(r["id"]): r for r in turns}
        target = turn_by_id.get(turn_id)
        if target is None:
            raise KeyError(f"Turn '{turn_id}' does not belong to campaign '{campaign.id}'")
        if target["parent_turn_id"] is None or int(target["depth_index"] or 0) == 0:
            raise ValueError("Cannot delete the root opening scene turn")

        active_branch_set: set[str] = set()
        cursor_id = campaign.active_leaf_turn_id
        while cursor_id and cursor_id in turn_by_id and cursor_id not in active_branch_set:
            active_branch_set.add(cursor_id)
            parent_id = turn_by_id[cursor_id]["parent_turn_id"]
            cursor_id = str(parent_id) if parent_id else None

        visible_children_by_parent, hidden_swipe_ids = _build_visible_tree_index(
            turns, active_branch_set
        )
        can_prune_whole_branch, prune_branch_root = _resolve_prune_branch_root(
            target,
            turn_by_id=turn_by_id,
            active_branch_set=active_branch_set,
            visible_children_by_parent=visible_children_by_parent,
            hidden_swipe_ids=hidden_swipe_ids,
            include_anchored_swipes=include_anchored_swipes,
        )
        effective_scope: TurnDeleteScope = (
            "branch" if scope == "branch" and can_prune_whole_branch else "subtree"
        )
        effective_root = (
            prune_branch_root
            if effective_scope == "branch" and prune_branch_root is not None
            else target
        )
        surviving_parent = turn_by_id[str(effective_root["parent_turn_id"])]

        cte_rows = conn.execute(
            """
            WITH RECURSIVE sub(id) AS (
                SELECT ?
                UNION ALL
                SELECT t.id
                FROM turn_nodes t
                JOIN sub s ON t.parent_turn_id = s.id
                WHERE t.campaign_id = ?
            )
            SELECT id FROM sub
            """,
            (effective_root["id"], campaign.id),
        ).fetchall()
        subtree_ids = [str(r["id"]) for r in cte_rows]
        subtree_set = set(subtree_ids)

        swept_swipe_ids: list[str] = []
        if include_anchored_swipes and str(target["id"]) not in hidden_swipe_ids:
            root_parent_id = effective_root["parent_turn_id"]
            root_prompt = str(effective_root["user_message"] or "")
            same_prompt_outside = [
                r
                for r in turns
                if r["parent_turn_id"] == root_parent_id
                and str(r["user_message"] or "") == root_prompt
                and str(r["id"]) not in subtree_set
            ]
            children_outside: dict[str, int] = {}
            for r in turns:
                pid = r["parent_turn_id"]
                if pid and str(r["id"]) not in subtree_set:
                    children_outside[str(pid)] = children_outside.get(str(pid), 0) + 1

            has_surviving_primary = any(
                str(sib["id"]) in active_branch_set
                or children_outside.get(str(sib["id"]), 0) > 0
                or _is_bookmark_eligible_row(sib)
                for sib in same_prompt_outside
            )
            if not has_surviving_primary:
                swept_swipe_ids = [
                    str(sib["id"])
                    for sib in same_prompt_outside
                    if children_outside.get(str(sib["id"]), 0) == 0
                    and not _is_bookmark_eligible_row(sib)
                ]

        deleted_ids = list(dict.fromkeys([*subtree_ids, *swept_swipe_ids]))
        deleted_set = set(deleted_ids)
        blocking_chapters = _collect_blocking_chapters_conn(
            conn,
            campaign_id=campaign.id,
            deleted_ids=deleted_ids,
            turn_by_id=turn_by_id,
            active_branch_set=active_branch_set,
        )
        return _ResolvedSubtreePlan(
            target=target,
            effective_root=effective_root,
            surviving_parent=surviving_parent,
            effective_scope=effective_scope,
            can_prune_whole_branch=can_prune_whole_branch,
            prune_branch_root=prune_branch_root,
            turn_by_id=turn_by_id,
            active_branch_set=active_branch_set,
            visible_children_by_parent=visible_children_by_parent,
            hidden_swipe_ids=hidden_swipe_ids,
            deleted_ids=deleted_ids,
            deleted_set=deleted_set,
            blocking_chapters=blocking_chapters,
        )

    @staticmethod
    def _count_preview_artifacts_conn(
        conn: sqlite3.Connection,
        *,
        campaign: CampaignRecord,
        plan: _ResolvedSubtreePlan,
    ) -> dict[str, int]:
        """Count Major Events and turn-anchored spatial/lore/GM/episodic artifacts in deleted_ids."""
        major_event_keys: set[str] = set()
        for tid in plan.deleted_ids:
            row = plan.turn_by_id.get(tid)
            if row is None:
                continue
            post_turn = _parse_post_turn_dict(row["post_turn_json"])
            me = post_turn.get("major_event")
            if isinstance(me, dict) and not bool(me.get("deleted", False)):
                lore_id = me.get("lore_node_id")
                major_event_keys.add(
                    str(lore_id) if isinstance(lore_id, str) and lore_id else f"turn:{tid}"
                )

        imp_loc_count = 0
        imp_lore_count = 0
        gm_msg_count = 0
        ep_chunk_count = 0
        for batch in _chunked(plan.deleted_ids):
            placeholders = ",".join("?" for _ in batch)
            lore_me_rows = conn.execute(
                f"SELECT id FROM lore_nodes WHERE campaign_id = ? AND is_major_event = 1 AND created_at_turn_id IN ({placeholders})",
                [campaign.id, *batch],
            ).fetchall()
            for lr in lore_me_rows:
                major_event_keys.add(str(lr["id"]))

            imp_loc_count += int(
                conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM location_nodes WHERE world_id = ? AND created_at_turn_id IN ({placeholders})",
                    [campaign.world_id, *batch],
                ).fetchone()["cnt"]
            )
            imp_lore_count += int(
                conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM lore_nodes WHERE campaign_id = ? AND created_at_turn_id IN ({placeholders})",
                    [campaign.id, *batch],
                ).fetchone()["cnt"]
            )
            gm_msg_count += int(
                conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM gm_chat_messages WHERE campaign_id = ? AND anchor_turn_id IN ({placeholders})",
                    [campaign.id, *batch],
                ).fetchone()["cnt"]
            )
            ep_chunk_count += int(
                conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM episodic_chunks WHERE campaign_id = ? AND leaf_turn_id IN ({placeholders})",
                    [campaign.id, *batch],
                ).fetchone()["cnt"]
            )

        return {
            "major_event_count": len(major_event_keys),
            "improvised_location_count": imp_loc_count,
            "improvised_lore_count": imp_lore_count,
            "gm_message_count": gm_msg_count,
            "episodic_chunk_count": ep_chunk_count,
        }

    def preview_turn_subtree_delete(
        self,
        campaign_id: str,
        turn_id: str,
        *,
        scope: TurnDeleteScope = "subtree",
        include_anchored_swipes: bool = True,
        owner_id: str | None = None,
    ) -> TurnDeletePreviewResponse:
        """Compute a read-only blast-radius breakdown for deleting a turn subtree or branch."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        conn = self._connect()
        try:
            plan = self._resolve_subtree_plan_conn(
                conn,
                campaign=campaign,
                turn_id=turn_id,
                scope=scope,
                include_anchored_swipes=include_anchored_swipes,
            )
            counts = self._count_preview_artifacts_conn(conn, campaign=campaign, plan=plan)
        finally:
            conn.close()

        deleted_set = plan.deleted_set
        total_turn_count = len(plan.deleted_ids)
        hidden_swipe_count = len(deleted_set & plan.hidden_swipe_ids)
        visible_turn_count = total_turn_count - hidden_swipe_count
        active_branch_turn_count = len(deleted_set & plan.active_branch_set)
        alternate_branch_turn_count = total_turn_count - active_branch_turn_count

        affects_active_timeline = bool(
            campaign.active_leaf_turn_id and campaign.active_leaf_turn_id in deleted_set
        )
        rollback_target_turn_id = (
            str(plan.surviving_parent["id"]) if affects_active_timeline else None
        )
        rollback_target_depth = (
            int(plan.surviving_parent["depth_index"] or 0)
            if affects_active_timeline
            else None
        )

        visible_deleted = deleted_set - plan.hidden_swipe_ids
        removed_tips = [
            tid
            for tid in visible_deleted
            if len(plan.visible_children_by_parent.get(tid, [])) == 0
        ]
        removed_alt_tips = [
            tid for tid in removed_tips if tid not in plan.active_branch_set
        ]

        bookmarked_turns: list[TurnDeleteBookmarkSummary] = []
        for tid in plan.deleted_ids:
            row = plan.turn_by_id.get(tid)
            if row is None or not _is_bookmark_eligible_row(row):
                continue
            post_turn = _parse_post_turn_dict(row["post_turn_json"])
            notable = str(post_turn.get("notable_event_summary") or "").strip()
            bookmarked_turns.append(
                TurnDeleteBookmarkSummary(
                    turn_id=tid,
                    depth_index=int(row["depth_index"] or 0),
                    user_note=str(row["user_note"] or "").strip(),
                    notable_event_summary=notable,
                )
            )
        bookmarked_turns.sort(key=lambda bm: (bm.depth_index, bm.turn_id))

        return TurnDeletePreviewResponse(
            target_turn_id=str(plan.target["id"]),
            effective_root_turn_id=str(plan.effective_root["id"]),
            effective_root_depth=int(plan.effective_root["depth_index"] or 0),
            surviving_parent_turn_id=str(plan.surviving_parent["id"]),
            surviving_parent_depth=int(plan.surviving_parent["depth_index"] or 0),
            scope=plan.effective_scope,
            can_prune_whole_branch=plan.can_prune_whole_branch,
            prune_branch_root_turn_id=(
                str(plan.prune_branch_root["id"]) if plan.prune_branch_root else None
            ),
            prune_branch_root_depth=(
                int(plan.prune_branch_root["depth_index"] or 0)
                if plan.prune_branch_root
                else None
            ),
            can_delete=len(plan.blocking_chapters) == 0,
            total_turn_count=total_turn_count,
            visible_turn_count=visible_turn_count,
            hidden_swipe_count=hidden_swipe_count,
            active_branch_turn_count=active_branch_turn_count,
            alternate_branch_turn_count=alternate_branch_turn_count,
            affects_active_timeline=affects_active_timeline,
            rollback_target_turn_id=rollback_target_turn_id,
            rollback_target_depth=rollback_target_depth,
            removed_tip_count=len(removed_tips),
            removed_alternate_tip_count=len(removed_alt_tips),
            deleted_turn_ids=plan.deleted_ids,
            bookmarked_turns=bookmarked_turns,
            blocking_chapters=plan.blocking_chapters,
            **counts,
        )

    def delete_turn_subtree(
        self,
        campaign_id: str,
        turn_id: str,
        *,
        scope: TurnDeleteScope = "subtree",
        include_anchored_swipes: bool = True,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Atomically delete a turn subtree (or alternate branch) after chapter boundary checks."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            camp_row = conn.execute(
                "SELECT active_leaf_turn_id FROM campaigns WHERE id = ?",
                (campaign_id,),
            ).fetchone()
            if camp_row is None:
                conn.rollback()
                raise KeyError(f"Campaign '{campaign_id}' not found")
            fresh_leaf_id = (
                str(camp_row["active_leaf_turn_id"])
                if camp_row["active_leaf_turn_id"]
                else None
            )
            fresh_campaign = campaign.model_copy(
                update={"active_leaf_turn_id": fresh_leaf_id}
            )
            plan = self._resolve_subtree_plan_conn(
                conn,
                campaign=fresh_campaign,
                turn_id=turn_id,
                scope=scope,
                include_anchored_swipes=include_anchored_swipes,
            )
            if plan.blocking_chapters:
                titles = ", ".join(ch.title for ch in plan.blocking_chapters[:3])
                if len(plan.blocking_chapters) > 3:
                    titles += f" (+{len(plan.blocking_chapters) - 3} more)"
                conn.rollback()
                raise ChapterBoundaryConflictError(
                    f"Cannot delete turns belonging to closed chapter(s): {titles}. Reopen or delete those chapters first."
                )

            if fresh_leaf_id and fresh_leaf_id in plan.deleted_set:
                surviving_id = str(plan.surviving_parent["id"])
                strict_ancestors = [
                    tid
                    for tid in self._load_strict_ancestor_turn_ids_conn(conn, campaign_id, surviving_id)
                    if tid not in plan.deleted_set
                ]
                if strict_ancestors:
                    anc_ph = ",".join("?" for _ in strict_ancestors)
                    anchor_clause = (
                        f"CASE WHEN pov_cut_anchor_turn_id IN ({anc_ph}) THEN pov_cut_anchor_turn_id ELSE NULL END"
                    )
                    anc_params: tuple[str, ...] = tuple(strict_ancestors)
                else:
                    anchor_clause = "NULL"
                    anc_params = ()
                conn.execute(
                    f"""
                    UPDATE campaigns
                    SET active_leaf_turn_id = ?,
                        active_pov_actor_id = COALESCE(
                            (SELECT pov_actor_id FROM turn_nodes WHERE id = ?),
                            persona_character_id,
                            active_pov_actor_id
                        ),
                        pov_cut_anchor_turn_id = {anchor_clause}
                    WHERE id = ?
                    """,
                    (surviving_id, surviving_id, *anc_params, campaign_id),
                )
            elif plan.deleted_set:
                del_list = sorted(plan.deleted_set)
                placeholders = ",".join("?" for _ in del_list)
                conn.execute(
                    f"""
                    UPDATE campaigns
                    SET pov_cut_anchor_turn_id = NULL
                    WHERE id = ? AND pov_cut_anchor_turn_id IN ({placeholders})
                    """,
                    [campaign_id, *del_list],
                )

            self._prune_deleted_turn_memories_and_spatial_conn(
                conn,
                campaign_id=campaign_id,
                world_id=campaign.world_id,
                campaign_character_id=campaign.character_id,
                deleted_ids=plan.deleted_ids,
            )
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)
