"""Slim bundle projections, lightweight turn-tree queries, and lazy-loading endpoints."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.db.repos.fog_of_war import resolve_pov_discovered_state_for_turn
from app.db.repos.pov_view_helpers import load_active_pov_views
from app.db.repos.turns.slim_projections import (
    _truncate_preview,
    apply_slim_world_prop_visibility,
    build_turn_tree_summary,
    compute_swipe_group_key,
    compute_unchaptered_slice_start,
    format_chapters_markdown_text,
    hydrate_slim_turn_character_stubs_from_rows,
    project_pov_world_snapshot,
    project_slim_campaign_state_bundle,
    slim_chapter_record,
    slim_telemetry,
    slim_turn_node,
)
from app.schemas.actor_identity import resolve_legacy_actor_id
from app.schemas.chapter import CampaignChapterRecord, ChapterMarkdownExportResponse
from app.schemas.character import CharacterStateSnapshot
from app.schemas.turn import (
    ActiveBranchMajorEventRecord,
    CampaignRecord,
    CampaignStateBundle,
    CampaignTurnWindowMeta,
    ChapterTurnsResponse,
    CharacterBondHistoryPoint,
    CharacterBondHistoryResponse,
    MajorEventRecord,
    SYNTHETIC_WAYPOINT_ACTORS,
    TurnInspectionDetailResponse,
    TurnNodeRecord,
    TurnTreeNodeSummary,
    UnchapteredTurnsWindowResponse,
)

__all__ = [
    "TurnsSlimBundleMixin",
    "build_turn_tree_summary",
    "compute_swipe_group_key",
    "format_chapters_markdown_text",
    "project_slim_campaign_state_bundle",
    "slim_chapter_record",
    "slim_telemetry",
    "slim_turn_node",
]

_TURN_HYDRATE_SELECT = """
    SELECT
        t.*,
        ws.world_timestamp,
        ws.active_location_id,
        ws.scene_flags_json,
        ws.campaign_elapsed_minutes,
        ws.visited_location_ids_json,
        ws.visited_container_ids_json,
        ws.revealed_lore_ids_json,
        ws.revealed_edge_ids_json,
        ws.edge_block_overrides_json,
        ws.revealed_prop_ids_json,
        ws.claimed_prop_ids_json,
        ws.spawned_props_json,
        ws.location_search_last_turn_depth_json,
        ws.auto_spawned_prop_location_ids_json,
        ws.parties_json,
        ws.met_character_ids_json,
        cs.character_id AS cs_character_id,
        cs.current_location_id,
        cs.mood_label,
        cs.valence,
        cs.arousal,
        cs.active_want,
        cs.active_plan,
        cs.relationship_notes_json,
        cs.equipped_json,
        cs.inventory_json,
        cs.unlocked_persona_keys_json,
        cs.persona_knowledge_provenance_json,
        cs.affective_state_json,
        cs.physical_stance,
        cs.physical_context,
        cs.arc_objective_json,
        cs.movement_plan_json,
        cs.join_meta_json
    FROM turn_nodes t
    JOIN world_state_snapshots ws ON ws.turn_id = t.id
    LEFT JOIN character_states cs ON cs.turn_id = t.id AND cs.character_id = (
        CASE WHEN t.actor_id IN ('__narrator__', '__arrival__', '__solo__', '__fast_travel__')
             THEN (SELECT character_id FROM campaigns WHERE id = t.campaign_id)
             ELSE t.actor_id END
    )
"""


class TurnsSlimBundleMixin:
    """Fast SQL slim bundle loading and lazy endpoint queries."""

    def _load_branch_turn_refs(
        self,
        conn: sqlite3.Connection,
        leaf_turn_id: str,
        campaign_id: str,
    ) -> list[tuple[str, int]]:
        rows = conn.execute(
            """
            WITH RECURSIVE branch_path AS (
                SELECT id, parent_turn_id, depth_index
                FROM turn_nodes
                WHERE id = ? AND campaign_id = ?
                UNION ALL
                SELECT t.id, t.parent_turn_id, t.depth_index
                FROM turn_nodes t
                JOIN branch_path bp ON t.id = bp.parent_turn_id
                WHERE t.campaign_id = ?
            )
            SELECT id, depth_index
            FROM branch_path
            ORDER BY depth_index ASC
            """,
            (leaf_turn_id, campaign_id, campaign_id),
        ).fetchall()
        return [(str(r["id"]), int(r["depth_index"])) for r in rows]

    def _hydrate_turns_by_ids_conn(
        self,
        conn: sqlite3.Connection,
        turn_ids: list[str],
        *,
        full_char_state_ids: set[str] | None = None,
        include_slim_char_stubs: bool = False,
    ) -> list[TurnNodeRecord]:
        if not turn_ids:
            return []
        placeholders = ",".join("?" for _ in turn_ids)
        rows = conn.execute(
            f"""
            {_TURN_HYDRATE_SELECT}
            WHERE t.id IN ({placeholders})
            ORDER BY t.depth_index ASC, t.created_at ASC, t.rowid ASC
            """,
            turn_ids,
        ).fetchall()
        turns = [self._row_to_turn_node(r) for r in rows]
        full_ids = full_char_state_ids or set()
        if full_ids:
            to_pop = [t for t in turns if t.id in full_ids]
            if to_pop:
                self._populate_turn_character_states(conn, to_pop)
        if include_slim_char_stubs:
            stub_ids = [t.id for t in turns if t.id not in full_ids]
            if stub_ids:
                stub_ph = ",".join("?" for _ in stub_ids)
                stub_rows = conn.execute(
                    f"SELECT turn_id, character_id, current_location_id, join_meta_json, movement_plan_json FROM character_states WHERE turn_id IN ({stub_ph}) ORDER BY rowid ASC",
                    stub_ids,
                ).fetchall()
                hydrate_slim_turn_character_stubs_from_rows(turns, stub_rows)
        return turns

    def _build_tree_and_major_events_conn(
        self,
        conn: sqlite3.Connection,
        campaign_id: str,
        active_ids_ordered: list[str],
    ) -> tuple[list[TurnTreeNodeSummary], list[ActiveBranchMajorEventRecord]]:
        rows = conn.execute(
            """
            SELECT
                t.id,
                t.parent_turn_id,
                t.depth_index,
                t.actor_id,
                t.pov_actor_id,
                t.user_message,
                t.raw_prose,
                t.post_turn_json,
                t.is_bookmarked,
                t.user_note,
                t.created_at,
                ws.world_timestamp,
                ws.active_location_id
            FROM turn_nodes t
            JOIN world_state_snapshots ws ON ws.turn_id = t.id
            WHERE t.campaign_id = ?
            ORDER BY t.depth_index ASC, t.created_at ASC, t.rowid ASC
            """,
            (campaign_id,),
        ).fetchall()

        active_set = set(active_ids_ordered)
        active_order = {tid: idx for idx, tid in enumerate(active_ids_ordered)}
        summaries: list[TurnTreeNodeSummary] = []
        major_events_sortable: list[tuple[int, ActiveBranchMajorEventRecord]] = []

        for r in rows:
            tid = str(r["id"])
            is_active = tid in active_set
            loc_title: str | None = None
            notable: str | None = None
            has_major = False
            raw_post = r["post_turn_json"]
            if raw_post:
                try:
                    post_obj = json.loads(raw_post)
                    cards = post_obj.get("first_visit_cards") or []
                    if isinstance(cards, list) and cards:
                        loc_card = next(
                            (c for c in cards if isinstance(c, dict) and c.get("entity_type") == "location"),
                            cards[-1],
                        )
                        if isinstance(loc_card, dict) and loc_card.get("title"):
                            loc_title = str(loc_card["title"])
                    raw_notable = str(post_obj.get("notable_event_summary") or "").strip()
                    notable = raw_notable or None
                    raw_me = post_obj.get("major_event")
                    if isinstance(raw_me, dict) and not raw_me.get("deleted"):
                        has_major = True
                        if is_active:
                            me_model = MajorEventRecord.model_validate(raw_me)
                            major_events_sortable.append(
                                (
                                    active_order.get(tid, int(r["depth_index"])),
                                    ActiveBranchMajorEventRecord(
                                        turn_id=tid,
                                        depth_index=int(r["depth_index"]),
                                        major_event=me_model,
                                    ),
                                )
                            )
                except Exception:
                    pass

            parent_id = str(r["parent_turn_id"]) if r["parent_turn_id"] else None
            user_msg = str(r["user_message"] or "")
            raw_prose = str(r["raw_prose"] or "")
            summaries.append(
                TurnTreeNodeSummary(
                    id=tid,
                    parent_turn_id=parent_id,
                    depth_index=int(r["depth_index"]),
                    actor_id=str(r["actor_id"]),
                    pov_actor_id=str(r["pov_actor_id"]) if r["pov_actor_id"] else None,
                    created_at=str(r["created_at"]),
                    is_bookmarked=bool(r["is_bookmarked"]),
                    user_note=str(r["user_note"]) if r["user_note"] else None,
                    user_message_preview=_truncate_preview(user_msg, 200),
                    raw_prose_preview=_truncate_preview(raw_prose, 220),
                    swipe_group_key=compute_swipe_group_key(parent_id, user_msg),
                    active_location_id=str(r["active_location_id"] or ""),
                    first_visit_location_title=loc_title,
                    world_timestamp=str(r["world_timestamp"] or ""),
                    notable_event_summary=notable,
                    has_major_event=has_major,
                    is_on_active_branch=is_active,
                )
            )

        major_events_sortable.sort(key=lambda item: item[0])
        return summaries, [item[1] for item in major_events_sortable]

    def _mask_turns_with_branch_context(
        self,
        campaign: CampaignRecord,
        leaf_turn: TurnNodeRecord,
        turns_to_mask: list[TurnNodeRecord],
        valid_turn_ids: set[str],
    ) -> None:
        if not turns_to_mask:
            return
        self._filter_deleted_turn_media(turns_to_mask)
        gm_unlocked = bool(campaign.world_settings.unlock_lore)
        _, pov_disc, _ = resolve_pov_discovered_state_for_turn(campaign, leaf_turn)
        self._filter_turns_hidden_spawned_props(
            turns_to_mask,
            leaf_turn.world_snapshot,
            gm_lore_unlocked=gm_unlocked,
            pov_revealed_prop_ids=pov_disc.revealed_prop_ids,
        )
        self._mask_secret_movement_for_branch(
            campaign,
            [leaf_turn],
            turns_to_mask,
            valid_turn_ids=valid_turn_ids,
        )

    def get_slim_campaign_state_bundle(
        self,
        campaign_id: str,
        owner_id: str | None = None,
        *,
        unchaptered_limit: int = 25,
    ) -> CampaignStateBundle:
        """Assemble a slim CampaignStateBundle without hydrating historical turn blobs."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise RuntimeError(f"Campaign '{campaign_id}' has no root turn")

        eff_limit = max(5, min(200, int(unchaptered_limit)))
        conn = self._connect()
        try:
            branch_refs = self._load_branch_turn_refs(
                conn, campaign.active_leaf_turn_id, campaign_id
            )
            if not branch_refs:
                raise RuntimeError(f"Campaign '{campaign_id}' has no branch turns")
            branch_ids = [tid for tid, _d in branch_refs]
            valid_turn_ids = set(branch_ids)

            chapters_full = self.chapters.list_campaign_chapters_for_branch_refs_conn(
                conn, campaign_id, branch_refs
            )
            unchaptered_start = compute_unchaptered_slice_start(branch_ids, chapters_full)
            unchaptered_ids = branch_ids[unchaptered_start:]
            unchaptered_total = len(unchaptered_ids)
            loaded_ids = unchaptered_ids[-eff_limit:] if unchaptered_total > 0 else []

            full_tail_ids = set(branch_ids[-2:])
            extra_context_ids: list[str] = [branch_ids[-1]]
            if len(branch_ids) >= 2:
                extra_context_ids.append(branch_ids[-2])

            hydrate_ids = list(dict.fromkeys([*loaded_ids, *extra_context_ids]))
            hydrated = self._hydrate_turns_by_ids_conn(
                conn,
                hydrate_ids,
                full_char_state_ids=set(extra_context_ids) | full_tail_ids,
                include_slim_char_stubs=True,
            )
            by_id = {t.id: t for t in hydrated}
            turn_tree, major_events = self._build_tree_and_major_events_conn(
                conn, campaign_id, branch_ids
            )
        finally:
            conn.close()

        leaf_turn = by_id[branch_ids[-1]]
        prev_turn = by_id.get(branch_ids[-2]) if len(branch_ids) >= 2 else None
        loaded_turns = [by_id[tid] for tid in loaded_ids if tid in by_id]
        to_mask_list = [*loaded_turns, leaf_turn]
        if prev_turn is not None:
            to_mask_list.append(prev_turn)
        to_mask = list({t.id: t for t in to_mask_list}.values())
        self._mask_turns_with_branch_context(campaign, leaf_turn, to_mask, valid_turn_ids)

        prev_char_states: dict[str, CharacterStateSnapshot] = {}
        if prev_turn is not None:
            prev_char_states = dict(prev_turn.character_states or {})

        slimmed_loaded = [
            t if t.id in full_tail_ids else slim_turn_node(t)
            for t in loaded_turns
        ]
        hidden_count = max(0, unchaptered_total - len(slimmed_loaded))
        window_meta = CampaignTurnWindowMeta(
            unchaptered_total_count=unchaptered_total,
            loaded_unchaptered_count=len(slimmed_loaded),
            hidden_unchaptered_count=hidden_count,
            oldest_loaded_turn_id=slimmed_loaded[0].id if slimmed_loaded else None,
            has_more_earlier=hidden_count > 0,
        )

        # Project effective hidden/revealed location props on slim bundle locations and neighbors
        # (handled below via apply_slim_world_prop_visibility).
        gm_lore_unlocked = bool(campaign.world_settings.unlock_lore)
        world_filtered, active_loc, neighbors, visible_edges = self._hydrate_branch_world_and_locations(
            campaign, valid_turn_ids, leaf_turn
        )
        all_episodic_chunks = self.list_campaign_episodic_chunks(campaign_id)
        episodic_chunks = [c for c in all_episodic_chunks if c.leaf_turn_id in valid_turn_ids]
        present_ids, char_records, persona_turn_state = self._load_branch_characters_and_persona(
            campaign, leaf_turn, active_loc.id, valid_turn_ids
        )
        _, pov_disc, pov_active_loc_id = resolve_pov_discovered_state_for_turn(campaign, leaf_turn)
        world_filtered, active_loc = apply_slim_world_prop_visibility(
            world_filtered,
            active_loc,
            neighbors,
            leaf_turn.world_snapshot,
            gm_lore_unlocked=gm_lore_unlocked,
            revealed_prop_ids_override=pov_disc.revealed_prop_ids,
        )
        projected_world_snapshot = project_pov_world_snapshot(
            leaf_turn.world_snapshot, pov_active_loc_id, pov_disc
        )
        pov_views_by_turn_id = load_active_pov_views(
            self._connect, campaign, slimmed_loaded
        )

        return CampaignStateBundle(
            campaign=campaign,
            bundle_mode="slim",
            active_branch_turns=slimmed_loaded,
            all_turn_nodes=[],
            turn_tree=turn_tree,
            active_branch_major_events=major_events,
            turn_window=window_meta,
            previous_turn_character_states=prev_char_states,
            current_world_snapshot=projected_world_snapshot,
            current_character_state=(
                leaf_turn.character_state
                or (prev_char_states.get(campaign.character_id) if campaign.character_id else None)
            ),  # type: ignore[arg-type]
            current_persona_turn_state=persona_turn_state,
            character_states=leaf_turn.character_states,
            character_records=char_records,
            present_character_ids=present_ids,
            active_location=active_loc,
            neighbor_locations=neighbors,
            visible_locations=world_filtered.locations,
            visible_edges=visible_edges,
            containers=world_filtered.containers,
            world_lore_nodes=world_filtered.lore_nodes,
            episodic_chunks=episodic_chunks,
            all_episodic_chunks=all_episodic_chunks,
            chapters=[slim_chapter_record(ch) for ch in chapters_full],
            pov_views_by_turn_id=pov_views_by_turn_id,
        )

    def get_recent_branch_turns_for_summary(
        self,
        campaign_id: str,
        leaf_turn_id: str,
        *,
        limit: int = 24,
    ) -> list[TurnNodeRecord]:
        """Hydrate up to `limit` latest active-branch turns (without character_states) for diagnostics."""
        conn = self._connect()
        try:
            refs = self._load_branch_turn_refs(conn, leaf_turn_id, campaign_id)
            tail_ids = [tid for tid, _d in refs[-max(1, limit) :]]
            return self._hydrate_turns_by_ids_conn(conn, tail_ids, full_char_state_ids=None)
        finally:
            conn.close()

    def get_chapter_turns(
        self,
        campaign_id: str,
        chapter_id: str,
        *,
        owner_id: str | None = None,
    ) -> ChapterTurnsResponse:
        """Load slimmed TurnNodeRecords for a single closed chapter on the active branch."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise KeyError(f"Chapter '{chapter_id}' not found")

        conn = self._connect()
        try:
            refs = self._load_branch_turn_refs(
                conn, campaign.active_leaf_turn_id, campaign_id
            )
            branch_ids = [tid for tid, _d in refs]
            chapters = self.chapters.list_campaign_chapters_for_branch_refs_conn(
                conn, campaign_id, refs
            )
            chapter = next((c for c in chapters if c.id == chapter_id), None)
            if chapter is None:
                raise KeyError(f"Chapter '{chapter_id}' not found in campaign '{campaign_id}'")
            if not branch_ids:
                raise KeyError(f"Chapter '{chapter_id}' has no active branch turns")
            idx_by_id = {tid: i for i, tid in enumerate(branch_ids)}
            s_idx = idx_by_id.get(chapter.start_turn_id)
            e_idx = idx_by_id.get(chapter.end_turn_id)
            if s_idx is None or e_idx is None or s_idx > e_idx:
                raise KeyError(f"Chapter '{chapter_id}' boundaries invalid on active branch")
            span_ids = branch_ids[s_idx : e_idx + 1]
            full_tail_ids = set(branch_ids[-2:])
            hydrate_ids = list(dict.fromkeys([*span_ids, branch_ids[-1]]))
            hydrated = self._hydrate_turns_by_ids_conn(
                conn,
                hydrate_ids,
                full_char_state_ids=full_tail_ids & set(span_ids),
                include_slim_char_stubs=True,
            )
        finally:
            conn.close()

        by_id = {t.id: t for t in hydrated}
        leaf_turn = by_id[branch_ids[-1]]
        span_turns = [by_id[tid] for tid in span_ids if tid in by_id]
        self._mask_turns_with_branch_context(
            campaign, leaf_turn, list({t.id: t for t in [*span_turns, leaf_turn]}.values()), set(branch_ids)
        )
        out_turns = [
            t if t.id in full_tail_ids else slim_turn_node(t)
            for t in span_turns
        ]
        return ChapterTurnsResponse(
            chapter_id=chapter_id,
            turns=out_turns,
            pov_views_by_turn_id=load_active_pov_views(self._connect, campaign, out_turns),
        )

    def get_unchaptered_turns_window(
        self,
        campaign_id: str,
        *,
        owner_id: str | None = None,
        before_turn_id: str | None = None,
        limit: int = 25,
        through_turn_id: str | None = None,
    ) -> UnchapteredTurnsWindowResponse:
        """Load an earlier slice of unchaptered active-branch turns before `before_turn_id` or down to `through_turn_id`."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            return UnchapteredTurnsWindowResponse(
                turns=[],
                turn_window=CampaignTurnWindowMeta(),
            )
        eff_limit = max(1, min(100, int(limit)))
        conn = self._connect()
        try:
            refs = self._load_branch_turn_refs(
                conn, campaign.active_leaf_turn_id, campaign_id
            )
            branch_ids = [tid for tid, _d in refs]
            if not branch_ids:
                return UnchapteredTurnsWindowResponse(
                    turns=[],
                    turn_window=CampaignTurnWindowMeta(),
                )
            chapters = self.chapters.list_campaign_chapters_for_branch_refs_conn(
                conn, campaign_id, refs
            )
            unchaptered_start = compute_unchaptered_slice_start(branch_ids, chapters)
            unchaptered_ids = branch_ids[unchaptered_start:]
            total_unchaptered = len(unchaptered_ids)

            if not unchaptered_ids:
                return UnchapteredTurnsWindowResponse(
                    turns=[],
                    turn_window=CampaignTurnWindowMeta(),
                )

            end_idx = len(unchaptered_ids)
            if before_turn_id:
                if before_turn_id not in unchaptered_ids:
                    raise KeyError(f"Turn '{before_turn_id}' not found in unchaptered turns")
                end_idx = unchaptered_ids.index(before_turn_id)

            if through_turn_id:
                if through_turn_id not in unchaptered_ids:
                    raise KeyError(f"Turn '{through_turn_id}' not found in unchaptered turns")
                target_idx = unchaptered_ids.index(through_turn_id)
                start_idx = min(target_idx, end_idx)
            else:
                start_idx = max(0, end_idx - eff_limit)

            slice_ids = unchaptered_ids[start_idx:end_idx]
            full_tail_ids = set(branch_ids[-2:])
            hydrate_ids = list(dict.fromkeys([*slice_ids, branch_ids[-1]]))
            hydrated = self._hydrate_turns_by_ids_conn(
                conn,
                hydrate_ids,
                full_char_state_ids=full_tail_ids & set(slice_ids),
                include_slim_char_stubs=True,
            )
        finally:
            conn.close()

        by_id = {t.id: t for t in hydrated}
        leaf_turn = by_id[branch_ids[-1]]
        slice_turns = [by_id[tid] for tid in slice_ids if tid in by_id]
        self._mask_turns_with_branch_context(
            campaign, leaf_turn, list({t.id: t for t in [*slice_turns, leaf_turn]}.values()), set(branch_ids)
        )
        out_turns = [
            t if t.id in full_tail_ids else slim_turn_node(t)
            for t in slice_turns
        ]
        loaded_after = total_unchaptered - start_idx
        hidden_after = max(0, start_idx)
        oldest_id = out_turns[0].id if out_turns else (before_turn_id or None)
        return UnchapteredTurnsWindowResponse(
            turns=out_turns,
            turn_window=CampaignTurnWindowMeta(
                unchaptered_total_count=total_unchaptered,
                loaded_unchaptered_count=loaded_after,
                hidden_unchaptered_count=hidden_after,
                oldest_loaded_turn_id=oldest_id,
                has_more_earlier=hidden_after > 0,
            ),
            pov_views_by_turn_id=load_active_pov_views(self._connect, campaign, out_turns),
        )

    def get_turn_inspection_detail(
        self,
        campaign_id: str,
        turn_id: str,
        *,
        owner_id: str | None = None,
    ) -> TurnInspectionDetailResponse:
        """Load full turn + parent snapshots for on-demand inspection modals."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise KeyError(f"Turn '{turn_id}' not found")

        conn = self._connect()
        try:
            refs = self._load_branch_turn_refs(
                conn, campaign.active_leaf_turn_id, campaign_id
            )
            branch_ids = [tid for tid, _d in refs]
            if not branch_ids:
                raise KeyError(f"Turn '{turn_id}' not found on active branch")
            target_rows = self._hydrate_turns_by_ids_conn(
                conn, [turn_id], full_char_state_ids={turn_id}
            )
            if not target_rows or target_rows[0].campaign_id != campaign_id:
                raise KeyError(f"Turn '{turn_id}' not found in campaign '{campaign_id}'")
            turn = target_rows[0]

            parent_turn: TurnNodeRecord | None = None
            if turn.parent_turn_id:
                parent_rows = self._hydrate_turns_by_ids_conn(
                    conn,
                    [turn.parent_turn_id],
                    full_char_state_ids={turn.parent_turn_id},
                )
                if parent_rows:
                    parent_turn = parent_rows[0]

            leaf_rows = (
                [turn]
                if turn.id == branch_ids[-1]
                else self._hydrate_turns_by_ids_conn(conn, [branch_ids[-1]])
            )
        finally:
            conn.close()

        leaf_turn = leaf_rows[0] if leaf_rows else turn
        to_mask = [turn]
        if parent_turn is not None:
            to_mask.append(parent_turn)
        self._mask_turns_with_branch_context(
            campaign, leaf_turn, to_mask, set(branch_ids)
        )
        return TurnInspectionDetailResponse(
            turn=turn,
            parent_world_snapshot=parent_turn.world_snapshot if parent_turn else None,
            parent_character_states=dict(parent_turn.character_states) if parent_turn else {},
            parent_character_state=parent_turn.character_state if parent_turn else None,
        )

    def get_single_chapter(
        self, campaign_id: str, chapter_id: str, *, owner_id: str | None = None
    ) -> CampaignChapterRecord:
        """Fetch a single active-branch chapter with full novel_prose."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise KeyError(f"Chapter '{chapter_id}' not found")
        conn = self._connect()
        try:
            refs = self._load_branch_turn_refs(conn, campaign.active_leaf_turn_id, campaign_id)
            chapters = self.chapters.list_campaign_chapters_for_branch_refs_conn(conn, campaign_id, refs)
        finally:
            conn.close()
        chapter = next((c for c in chapters if c.id == chapter_id), None)
        if chapter is None:
            raise KeyError(f"Chapter '{chapter_id}' not found in campaign '{campaign_id}'")
        return chapter.model_copy(
            update={"prose_loaded": True, "has_prose": bool((chapter.novel_prose or "").strip())}
        )

    def export_chapters_markdown(
        self, campaign_id: str, *, owner_id: str | None = None
    ) -> ChapterMarkdownExportResponse:
        """Export all active-branch chapters with full novel_prose as Markdown."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            return format_chapters_markdown_text(campaign.name, [])
        conn = self._connect()
        try:
            refs = self._load_branch_turn_refs(conn, campaign.active_leaf_turn_id, campaign_id)
            chapters = self.chapters.list_campaign_chapters_for_branch_refs_conn(conn, campaign_id, refs)
        finally:
            conn.close()
        return format_chapters_markdown_text(campaign.name, chapters)

    def get_character_bond_history(
        self,
        campaign_id: str,
        character_id: str,
        *,
        owner_id: str | None = None,
    ) -> CharacterBondHistoryResponse:
        """Return active-branch relational sparkline series for one character keyed by target ID."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            return CharacterBondHistoryResponse(character_id=character_id)

        conn = self._connect()
        try:
            rows = conn.execute(
                """
                WITH RECURSIVE branch_path AS (
                    SELECT id, parent_turn_id, depth_index
                    FROM turn_nodes
                    WHERE id = ? AND campaign_id = ?
                    UNION ALL
                    SELECT t.id, t.parent_turn_id, t.depth_index
                    FROM turn_nodes t
                    JOIN branch_path bp ON t.id = bp.parent_turn_id
                    WHERE t.campaign_id = ?
                )
                SELECT
                    t.id AS turn_id,
                    t.depth_index,
                    t.actor_id,
                    cs.affective_state_json,
                    cs.relationship_notes_json
                FROM branch_path bp
                JOIN turn_nodes t ON t.id = bp.id
                JOIN character_states cs ON cs.turn_id = t.id AND cs.character_id = ?
                ORDER BY t.depth_index ASC
                """,
                (campaign.active_leaf_turn_id, campaign_id, campaign_id, character_id),
            ).fetchall()
        finally:
            conn.close()

        persona_char_id = (campaign.persona_character_id or "").strip() or None
        series_by_target: dict[str, list[CharacterBondHistoryPoint]] = {}
        for r in rows:
            if str(r["actor_id"]) in SYNTHETIC_WAYPOINT_ACTORS:
                continue
            raw_care = r["affective_state_json"]
            if not raw_care:
                continue
            try:
                care_obj = json.loads(raw_care)
            except Exception:
                continue
            relations = care_obj.get("relations") if isinstance(care_obj, dict) else None
            if not isinstance(relations, dict) or not relations:
                continue
            rel_notes: dict[str, Any] = {}
            if r["relationship_notes_json"]:
                try:
                    parsed_notes = json.loads(r["relationship_notes_json"])
                    if isinstance(parsed_notes, dict):
                        rel_notes = parsed_notes
                except Exception:
                    pass
            tid = str(r["turn_id"])
            depth = int(r["depth_index"])
            for target_id, edge in relations.items():
                if not isinstance(edge, dict):
                    continue
                eff_target_id = (
                    resolve_legacy_actor_id(str(target_id), persona_char_id)
                    or str(target_id)
                )
                note = str(
                    edge.get("episodic_note")
                    or rel_notes.get(eff_target_id)
                    or rel_notes.get(target_id)
                    or ""
                )
                series_by_target.setdefault(eff_target_id, []).append(
                    CharacterBondHistoryPoint(
                        turn_id=tid,
                        depth_index=depth,
                        warmth=float(edge.get("warmth") or 0.0),
                        trust=float(edge.get("trust") or 0.0),
                        respect=float(edge.get("respect") or 0.0),
                        power=float(edge.get("power") or 0.0),
                        grievance=float(edge.get("grievance") or 0.0),
                        obligation=float(edge.get("obligation") or 0.0),
                        episodic_note=note,
                    )
                )
        return CharacterBondHistoryResponse(
            character_id=character_id,
            series_by_target=series_by_target,
        )
