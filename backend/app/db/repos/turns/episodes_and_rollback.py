"""Episodic chunk vector persistence, last-turn deletion, and branch rollback."""

from __future__ import annotations

import json
import sqlite3
import sys
from typing import Any
import uuid

import numpy as np

from app.db.repos.base import (
    _chunked,
    _dump_arc_objective_json,
    _dump_care_state_json,
    _dump_join_meta_json,
    _dump_movement_plan_json,
    _prune_vector_superseded_turn_ids,
    utc_now_iso,
)
from app.db.repos.chapters import ChapterBoundaryConflictError
from app.db.vector_store import combine_entry_text, embed_text
from app.schemas.character import CharacterStateSnapshot
from app.schemas.physical import normalize_physical_stance, sanitize_physical_context
from app.schemas.telemetry import TurnTelemetry
from app.schemas.turn import CampaignStateBundle, EpisodicChunkRecord

_DEFAULT_EMBED_TEXT = embed_text


def _resolve_embed_text():
    """Resolve embed_text via facade identity comparison so monkeypatches on any facade apply."""
    import app.db.repository as repo_mod
    import app.db.vector_store as vs_mod

    turns_mod = sys.modules.get("app.db.repos.turns")
    if turns_mod is not None:
        turns_fn = getattr(turns_mod, "embed_text", _DEFAULT_EMBED_TEXT)
        if turns_fn is not _DEFAULT_EMBED_TEXT:
            return turns_fn
    repo_fn = getattr(repo_mod, "embed_text", _DEFAULT_EMBED_TEXT)
    if repo_fn is not _DEFAULT_EMBED_TEXT:
        return repo_fn
    return getattr(vs_mod, "embed_text", _DEFAULT_EMBED_TEXT)


class TurnsEpisodesRollbackMixin:
    """Episodic memory chunks, branch checkout, turn deletion, and canonical restores."""

    def save_episodic_chunk(
        self,
        *,
        campaign_id: str,
        world_id: str,
        character_id: str | None = None,
        start_turn_depth: int,
        end_turn_depth: int,
        leaf_turn_id: str,
        summary_text: str,
        title: str = "",
        synopsis_text: str = "",
        keywords: list[str] | None = None,
        witness_character_ids: list[str] | None = None,
        salience_score: int = 5,
        embedding: np.ndarray | None = None,
    ) -> EpisodicChunkRecord:
        """Persist a compressed episodic summary and index it in the VectorStore with branch anchor."""
        chunk_id = f"ep_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        clean_title = " ".join((title or "").replace("\r", " ").replace("\n", " ").split()).strip()
        clean_synopsis = " ".join((synopsis_text or "").replace("\r", " ").replace("\n", " ").split()).strip()
        if not clean_synopsis and summary_text:
            first_sent = summary_text.strip().split(". ")[0].strip()
            if first_sent and not first_sent.endswith((".", "!", "?")):
                first_sent += "."
            clean_synopsis = first_sent[:220]
        kw_list = [k.strip() for k in (keywords or []) if isinstance(k, str) and k.strip()]
        witness_list = [w.strip() for w in (witness_character_ids or []) if isinstance(w, str) and w.strip()]
        clamped_salience = max(1, min(10, int(salience_score or 5)))
        vec_title = f"Episode Turns {start_turn_depth}-{end_turn_depth}"
        if clean_title and not clean_title.lower().startswith("episode turns"):
            vec_title = f"Episode Turns {start_turn_depth}-{end_turn_depth} — {clean_title}"

        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO episodic_chunks (
                    id, campaign_id, start_turn_depth, end_turn_depth,
                    leaf_turn_id, title, synopsis_text, summary_text,
                    keywords_json, witness_character_ids_json, salience_score, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk_id,
                    campaign_id,
                    start_turn_depth,
                    end_turn_depth,
                    leaf_turn_id,
                    clean_title,
                    clean_synopsis,
                    summary_text,
                    json.dumps(kw_list),
                    json.dumps(witness_list),
                    clamped_salience,
                    now,
                ),
            )
            self.vector_store.upsert_entry(
                entry_id=chunk_id,
                source_type="episodic_chunk",
                world_id=world_id,
                character_id=character_id,
                campaign_id=campaign_id,
                anchor_turn_id=leaf_turn_id,
                title=vec_title,
                content=summary_text,
                keywords=kw_list,
                embedding=embedding,
                conn=conn,
            )
            conn.commit()
        finally:
            conn.close()

        return EpisodicChunkRecord(
            id=chunk_id,
            campaign_id=campaign_id,
            start_turn_depth=start_turn_depth,
            end_turn_depth=end_turn_depth,
            leaf_turn_id=leaf_turn_id,
            title=clean_title,
            synopsis_text=clean_synopsis,
            summary_text=summary_text,
            keywords=kw_list,
            witness_character_ids=witness_list,
            salience_score=clamped_salience,
            created_at=now,
        )

    async def asave_episodic_chunk(
        self,
        *,
        campaign_id: str,
        world_id: str,
        character_id: str | None = None,
        start_turn_depth: int,
        end_turn_depth: int,
        leaf_turn_id: str,
        summary_text: str,
        title: str = "",
        synopsis_text: str = "",
        keywords: list[str] | None = None,
        witness_character_ids: list[str] | None = None,
        salience_score: int = 5,
        embedding: np.ndarray | None = None,
    ) -> EpisodicChunkRecord:
        """Asynchronously compute the embedding using embed_text and persist the episodic chunk."""
        clean_title = " ".join((title or "").replace("\r", " ").replace("\n", " ").split()).strip()
        vec_title = f"Episode Turns {start_turn_depth}-{end_turn_depth}"
        if clean_title and not clean_title.lower().startswith("episode turns"):
            vec_title = f"Episode Turns {start_turn_depth}-{end_turn_depth} — {clean_title}"
        vec = (
            embedding
            if embedding is not None
            else await _resolve_embed_text()(combine_entry_text(vec_title, summary_text, keywords))
        )
        return self.save_episodic_chunk(
            campaign_id=campaign_id,
            world_id=world_id,
            character_id=character_id,
            start_turn_depth=start_turn_depth,
            end_turn_depth=end_turn_depth,
            leaf_turn_id=leaf_turn_id,
            summary_text=summary_text,
            title=clean_title,
            synopsis_text=synopsis_text,
            keywords=keywords,
            witness_character_ids=witness_character_ids,
            salience_score=salience_score,
            embedding=vec,
        )

    @staticmethod
    def _hydrate_episodic_chunk_row(r: sqlite3.Row) -> EpisodicChunkRecord:
        rkeys = r.keys()
        raw_kw = r["keywords_json"] if "keywords_json" in rkeys and r["keywords_json"] else "[]"
        raw_wit = (
            r["witness_character_ids_json"]
            if "witness_character_ids_json" in rkeys and r["witness_character_ids_json"]
            else "[]"
        )
        try:
            kw_list = [str(k) for k in json.loads(raw_kw) if k]
        except Exception:
            kw_list = []
        try:
            wit_list = [str(w) for w in json.loads(raw_wit) if w]
        except Exception:
            wit_list = []
        raw_salience = (
            r["salience_score"]
            if "salience_score" in rkeys and r["salience_score"] is not None
            else 5
        )
        return EpisodicChunkRecord(
            id=r["id"],
            campaign_id=r["campaign_id"],
            start_turn_depth=r["start_turn_depth"],
            end_turn_depth=r["end_turn_depth"],
            leaf_turn_id=r["leaf_turn_id"],
            title=r["title"] if "title" in rkeys and r["title"] else "",
            synopsis_text=r["synopsis_text"] if "synopsis_text" in rkeys and r["synopsis_text"] else "",
            summary_text=r["summary_text"],
            keywords=kw_list,
            witness_character_ids=wit_list,
            salience_score=max(1, min(10, int(raw_salience))),
            created_at=r["created_at"],
        )

    def list_campaign_episodic_chunks(
        self,
        campaign_id: str,
    ) -> list[EpisodicChunkRecord]:
        """Return all episodic chunks across every timeline branch of a campaign."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT * FROM episodic_chunks
                WHERE campaign_id = ?
                ORDER BY start_turn_depth ASC, created_at ASC
                """,
                (campaign_id,),
            ).fetchall()
        finally:
            conn.close()

        return [self._hydrate_episodic_chunk_row(r) for r in rows]

    def get_branch_episodic_chunks(
        self,
        campaign_id: str,
        valid_turn_ids: set[str],
    ) -> list[EpisodicChunkRecord]:
        """Return all episodic chunks anchored to turns in the active branch ancestor chain."""
        return [
            chunk
            for chunk in self.list_campaign_episodic_chunks(campaign_id)
            if chunk.leaf_turn_id in valid_turn_ids
        ]

    @staticmethod
    def _prune_deleted_turn_character_memories_conn(
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        deleted_set: set[str],
    ) -> None:
        """Remove or clear deleted turn anchors and supersession markers from character memory shards."""
        mem_rows = conn.execute(
            "SELECT character_id, memory_shards_json FROM campaign_character_memories WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchall()
        for mem_row in mem_rows:
            try:
                raw_shards = json.loads(mem_row["memory_shards_json"] or "[]")
            except Exception:
                continue
            if not isinstance(raw_shards, list):
                continue
            kept_shards: list[Any] = []
            changed = False
            for shard in raw_shards:
                if not isinstance(shard, dict):
                    continue
                anchor = shard.get("anchor_turn_id")
                if isinstance(anchor, str) and anchor in deleted_set:
                    changed = True
                    continue
                shard_copy = dict(shard)
                sup = shard_copy.get("superseded_at_turn_id")
                if isinstance(sup, str) and sup in deleted_set:
                    shard_copy["superseded_at_turn_id"] = None
                    changed = True
                sup_list = shard_copy.get("superseded_at_turn_ids")
                if isinstance(sup_list, list):
                    filtered_sup = [tid for tid in sup_list if isinstance(tid, str) and tid not in deleted_set]
                    if len(filtered_sup) != len(sup_list):
                        shard_copy["superseded_at_turn_ids"] = filtered_sup
                        changed = True
                kept_shards.append(shard_copy)
            if changed:
                conn.execute(
                    "UPDATE campaign_character_memories SET memory_shards_json = ?, updated_at = ? WHERE campaign_id = ? AND character_id = ?",
                    (json.dumps(kept_shards), utc_now_iso(), campaign_id, mem_row["character_id"]),
                )

    @classmethod
    def _prune_deleted_turn_memories_and_spatial_conn(
        cls,
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        world_id: str,
        campaign_character_id: str | None,
        deleted_ids: list[str],
    ) -> None:
        """Remove turn-anchored vectors, memory shards, improvised lore/spatial rows, and orphan cast."""
        if not deleted_ids:
            return
        batches = _chunked(deleted_ids)

        # Phase 1: Non-FK cleanup (vectors, memory shards, improvised lore & tombstones)
        for batch in batches:
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM vector_entries WHERE campaign_id = ? AND anchor_turn_id IN ({placeholders})",
                [campaign_id, *batch],
            )
            conn.execute(
                f"""
                DELETE FROM vector_entries
                WHERE world_id = ?
                  AND location_id IN (
                    SELECT id FROM location_nodes WHERE world_id = ? AND created_at_turn_id IN ({placeholders})
                  )
                """,
                [world_id, world_id, *batch],
            )
            conn.execute(
                f"""
                DELETE FROM vector_entries
                WHERE world_id = ?
                  AND container_id IN (
                    SELECT id FROM location_containers WHERE world_id = ? AND created_at_turn_id IN ({placeholders})
                  )
                """,
                [world_id, world_id, *batch],
            )
        _prune_vector_superseded_turn_ids(conn, deleted_ids, campaign_id=campaign_id)
        cls._prune_deleted_turn_character_memories_conn(
            conn, campaign_id=campaign_id, deleted_set=set(deleted_ids)
        )
        for batch in batches:
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM lore_nodes WHERE campaign_id = ? AND created_at_turn_id IN ({placeholders})",
                [campaign_id, *batch],
            )
            conn.execute(
                f"DELETE FROM campaign_lore_tombstones WHERE campaign_id = ? AND turn_id IN ({placeholders})",
                [campaign_id, *batch],
            )
            conn.execute(
                f"DELETE FROM campaign_appointment_history WHERE campaign_id = ? AND created_at_turn_id IN ({placeholders})",
                [campaign_id, *batch],
            )

        # Phase 2: Delete turn_nodes (ON DELETE CASCADE removes snapshots, states, chunks, gm_chat)
        for batch in batches:
            placeholders = ",".join("?" for _ in batch)
            conn.execute(f"DELETE FROM turn_nodes WHERE id IN ({placeholders})", batch)

        # Phase 3: Reset supersessions and delete improvised spatial rows in FK order
        for batch in batches:
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"UPDATE location_edges SET superseded_at_turn_id = NULL WHERE world_id = ? AND superseded_at_turn_id IN ({placeholders})",
                [world_id, *batch],
            )
            conn.execute(
                f"UPDATE location_nodes SET superseded_at_turn_id = NULL WHERE world_id = ? AND superseded_at_turn_id IN ({placeholders})",
                [world_id, *batch],
            )
        for batch in batches:
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM location_edges WHERE world_id = ? AND created_at_turn_id IN ({placeholders})",
                [world_id, *batch],
            )
        for batch in batches:
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM location_nodes WHERE world_id = ? AND created_at_turn_id IN ({placeholders})",
                [world_id, *batch],
            )
        for batch in batches:
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"DELETE FROM location_containers WHERE world_id = ? AND created_at_turn_id IN ({placeholders})",
                [world_id, *batch],
            )

        # Phase 4: Clear surviving cast join/retirement anchors pointing at deleted turns and prune orphans
        for batch in batches:
            placeholders = ",".join("?" for _ in batch)
            conn.execute(
                f"UPDATE campaign_characters SET joined_at_turn_id = NULL WHERE campaign_id = ? AND joined_at_turn_id IN ({placeholders})",
                [campaign_id, *batch],
            )
            conn.execute(
                f"UPDATE campaign_characters SET is_retired = 0, retired_at_turn_id = NULL WHERE campaign_id = ? AND retired_at_turn_id IN ({placeholders})",
                [campaign_id, *batch],
            )
        conn.execute(
            """
            DELETE FROM campaign_characters
            WHERE campaign_id = ?
              AND (? IS NULL OR character_id != ?)
              AND NOT EXISTS (
                  SELECT 1 FROM character_states cs
                  JOIN turn_nodes t ON t.id = cs.turn_id
                  WHERE t.campaign_id = ? AND cs.character_id = campaign_characters.character_id
              )
            """,
            [campaign_id, campaign_character_id, campaign_character_id, campaign_id],
        )

    @staticmethod
    def _load_strict_ancestor_turn_ids_conn(
        conn: sqlite3.Connection,
        campaign_id: str,
        turn_id: str,
    ) -> list[str]:
        rows = conn.execute(
            """
            WITH RECURSIVE branch_path AS (
                SELECT id, parent_turn_id
                FROM turn_nodes
                WHERE id = ? AND campaign_id = ?
                UNION ALL
                SELECT t.id, t.parent_turn_id
                FROM turn_nodes t
                JOIN branch_path bp ON t.id = bp.parent_turn_id
                WHERE t.campaign_id = ?
            )
            SELECT id FROM branch_path WHERE id != ?
            """,
            (turn_id, campaign_id, campaign_id, turn_id),
        ).fetchall()
        return [str(r["id"]) for r in rows]

    def delete_last_turn(
        self,
        campaign_id: str,
        turn_id: str | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Delete the active leaf turn (and its childless same-prompt swipes) without touching sibling or descendant branches."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            camp_row = conn.execute(
                "SELECT active_leaf_turn_id, pov_cut_anchor_turn_id FROM campaigns WHERE id = ?",
                (campaign_id,),
            ).fetchone()
            if camp_row is None:
                conn.rollback()
                raise KeyError(f"Campaign '{campaign_id}' not found")
            fresh_leaf_id = str(camp_row["active_leaf_turn_id"]) if camp_row["active_leaf_turn_id"] else None
            if not fresh_leaf_id:
                conn.rollback()
                raise ValueError(f"Campaign '{campaign_id}' has no active turn")
            leaf_row = conn.execute(
                "SELECT id, parent_turn_id, depth_index, user_message FROM turn_nodes WHERE id = ? AND campaign_id = ?",
                (fresh_leaf_id, campaign_id),
            ).fetchone()
            if leaf_row is None:
                conn.rollback()
                raise KeyError(f"Turn '{fresh_leaf_id}' not found")
            anchor_row = leaf_row
            if turn_id is not None and turn_id != fresh_leaf_id:
                target_row = conn.execute(
                    "SELECT id, campaign_id, parent_turn_id, depth_index, user_message FROM turn_nodes WHERE id = ?",
                    (turn_id,),
                ).fetchone()
                if target_row is None:
                    conn.rollback()
                    raise KeyError(f"Turn '{turn_id}' not found")
                if target_row["campaign_id"] != campaign_id:
                    conn.rollback()
                    raise ValueError(f"Turn '{turn_id}' does not belong to campaign '{campaign_id}'")
                if target_row["parent_turn_id"] != leaf_row["parent_turn_id"]:
                    conn.rollback()
                    raise ValueError(
                        f"Turn '{turn_id}' is not the active last message turn of campaign '{campaign_id}'"
                    )
                anchor_row = target_row

            if anchor_row["parent_turn_id"] is None or int(anchor_row["depth_index"] or 0) == 0:
                conn.rollback()
                raise ValueError("Cannot delete the root opening scene turn")

            anchor_id = str(anchor_row["id"])
            parent_id = str(anchor_row["parent_turn_id"])
            anchor_user_msg = str(anchor_row["user_message"] or "")
            has_descendants = conn.execute(
                "SELECT 1 FROM turn_nodes WHERE campaign_id = ? AND parent_turn_id = ? LIMIT 1",
                (campaign_id, anchor_id),
            ).fetchone()
            if has_descendants is not None:
                conn.rollback()
                raise ValueError("Cannot delete a turn that has descendant branches")

            rows = conn.execute(
                """
                SELECT t.id
                FROM turn_nodes t
                WHERE t.campaign_id = ?
                  AND (
                    t.id = ?
                    OR (
                      t.parent_turn_id = ?
                      AND t.user_message = ?
                      AND COALESCE(t.is_bookmarked, 0) = 0
                      AND NOT EXISTS (
                        SELECT 1
                        FROM turn_nodes child
                        WHERE child.campaign_id = ? AND child.parent_turn_id = t.id
                      )
                    )
                  )
                """,
                (campaign_id, anchor_id, parent_id, anchor_user_msg, campaign_id),
            ).fetchall()
            deleted_ids = [str(r["id"]) for r in rows]
            if not deleted_ids:
                conn.rollback()
                raise KeyError(f"No turns found to delete under parent '{parent_id}'")

            for batch in _chunked(deleted_ids):
                placeholders = ",".join("?" for _ in batch)
                chapter_hit = conn.execute(
                    f"""
                    SELECT id FROM campaign_chapters
                    WHERE campaign_id = ?
                      AND (end_turn_id IN ({placeholders}) OR start_turn_id IN ({placeholders}))
                    LIMIT 1
                    """,
                    [campaign_id, *batch, *batch],
                ).fetchone()
                if chapter_hit is not None:
                    conn.rollback()
                    raise ChapterBoundaryConflictError(
                        "Cannot delete a turn that closes a chapter. Reopen or adjust the chapter first."
                    )

            cur_anchor = str(camp_row["pov_cut_anchor_turn_id"]) if camp_row["pov_cut_anchor_turn_id"] else None
            deleted_set = set(deleted_ids)
            if fresh_leaf_id in deleted_set:
                strict_ancestors = {
                    tid for tid in self._load_strict_ancestor_turn_ids_conn(conn, campaign_id, parent_id)
                    if tid not in deleted_set
                }
                next_anchor = cur_anchor if (cur_anchor and cur_anchor in strict_ancestors) else None
                conn.execute(
                    """
                    UPDATE campaigns
                    SET active_leaf_turn_id = ?,
                        active_pov_actor_id = COALESCE(
                            (SELECT pov_actor_id FROM turn_nodes WHERE id = ?),
                            persona_character_id,
                            active_pov_actor_id
                        ),
                        pov_cut_anchor_turn_id = ?
                    WHERE id = ?
                    """,
                    (parent_id, parent_id, next_anchor, campaign_id),
                )
            elif cur_anchor and cur_anchor in deleted_set:
                conn.execute(
                    "UPDATE campaigns SET pov_cut_anchor_turn_id = NULL WHERE id = ?",
                    (campaign_id,),
                )

            self._prune_deleted_turn_memories_and_spatial_conn(
                conn,
                campaign_id=campaign_id,
                world_id=campaign.world_id,
                campaign_character_id=campaign.character_id,
                deleted_ids=deleted_ids,
            )
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)


    def checkout_turn_branch(
        self,
        campaign_id: str,
        turn_id: str,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Switch the campaign's active_leaf_turn_id to any node in the tree, rolling back state."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            camp_row = conn.execute(
                "SELECT persona_character_id, pov_cut_anchor_turn_id FROM campaigns WHERE id = ?",
                (campaign_id,),
            ).fetchone()
            if camp_row is None:
                conn.rollback()
                raise KeyError(f"Campaign '{campaign_id}' not found")
            turn_row = conn.execute(
                "SELECT campaign_id FROM turn_nodes WHERE id = ?",
                (turn_id,),
            ).fetchone()
            if turn_row is None:
                conn.rollback()
                raise KeyError(f"Turn '{turn_id}' not found")
            if turn_row["campaign_id"] != campaign_id:
                conn.rollback()
                raise ValueError(f"Turn '{turn_id}' does not belong to campaign '{campaign_id}'")
            strict_ancestors = set(
                self._load_strict_ancestor_turn_ids_conn(conn, campaign_id, turn_id)
            )
            persona_char_id = (
                str(camp_row["persona_character_id"])
                if camp_row["persona_character_id"]
                else campaign.persona_character_id
            )
            if persona_char_id:
                from app.db.repos.legacy_persona_materialization import (
                    ensure_persona_character_state_for_turn_conn,
                )

                ensure_persona_character_state_for_turn_conn(
                    conn,
                    campaign_id=campaign_id,
                    turn_id=turn_id,
                    persona_character_id=persona_char_id,
                )
            cur_anchor = str(camp_row["pov_cut_anchor_turn_id"]) if camp_row["pov_cut_anchor_turn_id"] else None
            next_anchor = cur_anchor if (cur_anchor and cur_anchor in strict_ancestors) else None
            conn.execute(
                """
                UPDATE campaigns
                SET active_leaf_turn_id = ?,
                    active_pov_actor_id = COALESCE(
                        (SELECT pov_actor_id FROM turn_nodes WHERE id = ?),
                        persona_character_id,
                        active_pov_actor_id
                    ),
                    pov_cut_anchor_turn_id = ?
                WHERE id = ?
                """,
                (turn_id, turn_id, next_anchor, campaign_id),
            )
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()
        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def restore_turn_canonical_states(
        self,
        *,
        turn_id: str,
        character_states: list[CharacterStateSnapshot],
        telemetry: TurnTelemetry | None = None,
    ) -> None:
        """Restore canonical non-provisional character states if Phase 5 Clerk fails."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            exists = conn.execute(
                "SELECT 1 FROM turn_nodes WHERE id = ?",
                (turn_id,),
            ).fetchone()
            if not exists:
                conn.rollback()
                return
            for st in character_states:
                conn.execute(
                    """
                    UPDATE character_states
                    SET mood_label = ?,
                        valence = ?,
                        arousal = ?,
                        active_want = ?,
                        active_plan = ?,
                        affective_state_json = ?,
                        physical_stance = ?,
                        physical_context = ?,
                        arc_objective_json = ?,
                        movement_plan_json = ?,
                        join_meta_json = ?
                    WHERE turn_id = ? AND character_id = ?
                    """,
                    (
                        st.mood_label,
                        st.valence,
                        st.arousal,
                        st.active_want,
                        st.active_plan,
                        _dump_care_state_json(st.care_state),
                        normalize_physical_stance(st.physical_stance),
                        sanitize_physical_context(st.physical_context),
                        _dump_arc_objective_json(st.arc_objective),
                        _dump_movement_plan_json(st.movement_plan),
                        _dump_join_meta_json(st.join_meta),
                        turn_id,
                        st.character_id,
                    ),
                )
            if telemetry is not None:
                conn.execute(
                    "UPDATE turn_nodes SET telemetry_json = ? WHERE id = ?",
                    (telemetry.model_dump_json(), turn_id),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
