"""Campaign single-lore entry upserts, reveal toggles, and major-event CRUD."""

from __future__ import annotations

import json
import sqlite3
from typing import Any
import uuid

import numpy as np

from app.db.repos.base import UNSET, _compute_missing_embeddings, format_lore_vector_fields
from app.db.repos.fog_of_war import sync_actor_discovered_field_conn
from app.db.vector_store import combine_entry_text
from app.schemas.turn import CampaignStateBundle
from app.schemas.world import (
    LoreNode,
    WorldLoreNodeDraft,
    extract_lore_date_label,
    normalize_and_validate_entity_tags,
    normalize_lore_event_timestamp,
)


class CampaignLoreEntriesMixin:
    """Individual world lore upserts, reveal toggles, and story major-event editing/deletion."""

    def get_base_world_lore_ids(self, world_id: str) -> set[str]:
        """Return IDs of base-world authored World Codex entries (`campaign_id IS NULL`)."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT id FROM lore_nodes
                WHERE world_id = ? AND location_id IS NULL AND container_id IS NULL AND campaign_id IS NULL
                """,
                (world_id,),
            ).fetchall()
            return {str(r["id"]) for r in rows}
        finally:
            conn.close()

    async def aupsert_campaign_world_lore_entry(
        self,
        campaign_id: str,
        draft: WorldLoreNodeDraft,
        *,
        replace_lore_id: str | None = None,
        owner_id: str | None = None,
    ) -> tuple[CampaignStateBundle, str]:
        """Append or update a single branch-safe campaign World Codex entry (base-world overwrite requires GM Mode)."""
        bundle = self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)
        base_world_ids = self.get_base_world_lore_ids(bundle.campaign.world_id)
        current_lore = list(bundle.world_lore_nodes)
        before_ids = {ln.id for ln in current_lore}

        next_drafts: list[WorldLoreNodeDraft] = []
        replaced = False
        for existing in current_lore:
            if replace_lore_id and existing.id == replace_lore_id:
                is_base_world = (
                    existing.campaign_id is None
                    or existing.id in base_world_ids
                    or (existing.origin_lore_id is not None and existing.origin_lore_id in base_world_ids)
                )
                if is_base_world and not bundle.campaign.world_settings.unlock_lore:
                    raise PermissionError(
                        "Unlock Lore & Secrets (GM Mode) is required to overwrite pre-existing base-world Codex entries."
                    )
                next_drafts.append(
                    WorldLoreNodeDraft(
                        id=existing.id,
                        title=draft.title,
                        category=draft.category,
                        content=draft.content,
                        entity_tags=list(draft.entity_tags),
                        event_timestamp=draft.event_timestamp,
                        is_major_event=bool(draft.is_major_event),
                    )
                )
                replaced = True
            else:
                next_drafts.append(
                    WorldLoreNodeDraft(
                        id=existing.id,
                        title=existing.title,
                        category=existing.category,
                        content=existing.content,
                        entity_tags=list(existing.entity_tags),
                        event_timestamp=existing.event_timestamp,
                        is_major_event=bool(existing.is_major_event),
                    )
                )

        if replace_lore_id and not replaced:
            raise KeyError(f"World Codex entry '{replace_lore_id}' not found on the active branch.")

        if not replace_lore_id:
            next_drafts.append(
                WorldLoreNodeDraft(
                    id=None,
                    title=draft.title,
                    category=draft.category,
                    content=draft.content,
                    entity_tags=list(draft.entity_tags),
                    event_timestamp=draft.event_timestamp,
                    is_major_event=bool(draft.is_major_event),
                )
            )

        updated_bundle = await self._aupdate_campaign_scoped_lore(
            campaign_id,
            "world",
            None,
            next_drafts,
            owner_id=owner_id,
            enforce_unlock=False,
        )

        new_ids = [ln.id for ln in updated_bundle.world_lore_nodes if ln.id not in before_ids]
        if new_ids:
            saved_lore_id = new_ids[-1]
        elif replace_lore_id:
            saved_lore_id = replace_lore_id
        else:
            matching = [ln.id for ln in updated_bundle.world_lore_nodes if ln.title == draft.title]
            saved_lore_id = matching[-1] if matching else ""

        return updated_bundle, saved_lore_id

    async def _aadd_clerk_major_event_lore(
        self,
        *,
        campaign_id: str,
        world_id: str,
        turn_id: str,
        location_id: str | None,
        location_name: str,
        title: str,
        content: str,
        keywords: list[str],
        event_timestamp: str | None,
    ) -> LoreNode:
        """Insert a branch-safe Phase 5 Clerk history Major Event (world or location) and embed it."""
        clean_title = title.strip()[:120] or "Major World Event"
        clean_content = content.strip()[:2000] or clean_title
        clean_ts = normalize_lore_event_timestamp(event_timestamp, strict=False)
        clean_tags = normalize_and_validate_entity_tags(
            keywords,
            strict=False,
            fallback_title=clean_title,
            fallback_content=clean_content,
        )
        lore_id = f"lore_evt_{uuid.uuid4().hex[:10]}"
        scope_kind = "location" if location_id else "world"
        source_type = "location_lore" if location_id else "lore"
        vec_title, vec_keywords = format_lore_vector_fields(
            scope_kind, location_name, clean_title, "history", clean_ts, clean_tags
        )
        vec_kw_json = json.dumps(vec_keywords)
        precomputed = await _compute_missing_embeddings(
            [((vec_title, clean_content, vec_kw_json), combine_entry_text(vec_title, clean_content, vec_keywords))],
            {},
        )
        pre_vec = precomputed.get((vec_title, clean_content, vec_kw_json))

        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO lore_nodes (
                    id, world_id, location_id, container_id, campaign_id,
                    created_at_turn_id, origin_lore_id, is_major_event, event_timestamp,
                    title, category, content, entity_tags_json
                )
                VALUES (?, ?, ?, NULL, ?, ?, NULL, 1, ?, ?, 'history', ?, ?)
                """,
                (
                    lore_id,
                    world_id,
                    location_id,
                    campaign_id,
                    turn_id,
                    clean_ts,
                    clean_title,
                    clean_content,
                    json.dumps(clean_tags),
                ),
            )
            self.vector_store.upsert_entry(
                entry_id=lore_id,
                source_type=source_type,
                world_id=world_id,
                location_id=location_id,
                container_id=None,
                campaign_id=campaign_id,
                anchor_turn_id=turn_id,
                title=vec_title,
                content=clean_content,
                keywords=vec_keywords,
                embedding=pre_vec,
                conn=conn,
            )
            conn.commit()
        finally:
            conn.close()

        return LoreNode(
            id=lore_id,
            world_id=world_id,
            location_id=location_id,
            container_id=None,
            campaign_id=campaign_id,
            created_at_turn_id=turn_id,
            origin_lore_id=None,
            is_major_event=True,
            event_timestamp=clean_ts,
            title=clean_title,
            category="history",
            content=clean_content,
            entity_tags=clean_tags,
        )

    async def aadd_clerk_world_major_event_lore(
        self,
        *,
        campaign_id: str,
        world_id: str,
        turn_id: str,
        title: str,
        content: str,
        keywords: list[str],
        event_timestamp: str | None = None,
    ) -> LoreNode:
        """Insert a branch-safe Phase 5 Clerk World Codex history Major Event and embed it."""
        return await self._aadd_clerk_major_event_lore(
            campaign_id=campaign_id,
            world_id=world_id,
            turn_id=turn_id,
            location_id=None,
            location_name="",
            title=title,
            content=content,
            keywords=keywords,
            event_timestamp=event_timestamp,
        )

    async def aadd_clerk_location_major_event_lore(
        self,
        *,
        campaign_id: str,
        world_id: str,
        turn_id: str,
        location_id: str,
        location_name: str,
        title: str,
        content: str,
        keywords: list[str],
        event_timestamp: str | None = None,
    ) -> LoreNode:
        """Insert a branch-safe Phase 5 Clerk Location-scoped history Major Event and embed it."""
        return await self._aadd_clerk_major_event_lore(
            campaign_id=campaign_id,
            world_id=world_id,
            turn_id=turn_id,
            location_id=location_id,
            location_name=location_name,
            title=title,
            content=content,
            keywords=keywords,
            event_timestamp=event_timestamp,
        )

    def toggle_campaign_lore_reveal(
        self,
        campaign_id: str,
        lore_id: str,
        *,
        revealed: bool,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Manually mark a location/container secret as revealed or hidden at the active leaf turn (GM Mode)."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        self._require_gm_lore_unlocked(campaign)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")
        leaf_turn_id = campaign.active_leaf_turn_id

        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT id, world_id, campaign_id, category, origin_lore_id FROM lore_nodes WHERE id = ?",
                (lore_id,),
            ).fetchone()
            if not row or row["world_id"] != campaign.world_id:
                raise KeyError(f"Lore entry '{lore_id}' not found in campaign '{campaign_id}'")
            if row["campaign_id"] is not None and row["campaign_id"] != campaign_id:
                raise KeyError(f"Lore entry '{lore_id}' does not belong to campaign '{campaign_id}'")
            if row["category"] != "secret":
                raise ValueError("Only secret lore entries can be marked revealed or hidden.")

            canonical_id = row["origin_lore_id"] or row["id"]
            ws_row = conn.execute(
                "SELECT revealed_lore_ids_json FROM world_state_snapshots WHERE turn_id = ?",
                (leaf_turn_id,),
            ).fetchone()
            existing_revealed: list[str] = []
            if ws_row and ws_row["revealed_lore_ids_json"]:
                try:
                    existing_revealed = json.loads(ws_row["revealed_lore_ids_json"] or "[]")
                except Exception:
                    existing_revealed = []

            if revealed:
                next_revealed = list(dict.fromkeys([*existing_revealed, canonical_id]))
            else:
                drop_ids = {canonical_id, row["id"]}
                next_revealed = [rid for rid in existing_revealed if rid not in drop_ids]

            conn.execute(
                "UPDATE world_state_snapshots SET revealed_lore_ids_json = ? WHERE turn_id = ?",
                (json.dumps(next_revealed), leaf_turn_id),
            )
            sync_actor_discovered_field_conn(
                conn,
                turn_id=leaf_turn_id,
                campaign_id=campaign_id,
                field_name="revealed_lore_ids",
                values=next_revealed,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def _resolve_major_event_linked_lore_conn(
        self,
        conn: sqlite3.Connection,
        *,
        world_id: str,
        campaign_id: str,
        turn_id: str,
        valid_turn_ids: set[str],
        existing_me: Any,
    ) -> tuple[LoreNode | None, str]:
        """Resolve linked World or Location Major Event LoreNode and its scope name."""
        if existing_me is not None and existing_me.scope == "location" and existing_me.location_id:
            candidates = self._resolve_location_lore_map(
                conn,
                [existing_me.location_id],
                campaign_id=campaign_id,
                valid_turn_ids=valid_turn_ids,
            ).get(existing_me.location_id, [])
            loc_name = existing_me.location_name or ""
            if not loc_name:
                row = conn.execute(
                    "SELECT name FROM location_nodes WHERE id = ?",
                    (existing_me.location_id,),
                ).fetchone()
                loc_name = str(row["name"]) if row else ""
        else:
            candidates = self._resolve_world_lore_list(
                conn,
                world_id,
                campaign_id=campaign_id,
                valid_turn_ids=valid_turn_ids,
            )
            loc_name = ""
        linked_lore = next(
            (
                ln
                for ln in candidates
                if ln.is_major_event
                and (
                    (
                        existing_me
                        and existing_me.lore_node_id
                        and (
                            ln.id == existing_me.lore_node_id
                            or ln.origin_lore_id == existing_me.lore_node_id
                        )
                    )
                    or ln.created_at_turn_id == turn_id
                )
            ),
            None,
        )
        return linked_lore, loc_name

    def _upsert_major_event_lore_conn(
        self,
        conn: sqlite3.Connection,
        *,
        world_id: str,
        campaign_id: str,
        leaf_turn_id: str,
        linked_lore: LoreNode,
        loc_name: str,
        clean_title: str,
        clean_summary: str,
        clean_tags: list[str],
        clean_event_timestamp: str | None,
        precomputed: dict[tuple[str, str, str], np.ndarray],
    ) -> str:
        """Update or CoW-fork the World or Location LoreNode and vector entry for a major event."""
        scope_kind = "location" if linked_lore.location_id else "world"
        source_type = "location_lore" if linked_lore.location_id else "lore"
        vec_title, vec_keywords = format_lore_vector_fields(
            scope_kind, loc_name, clean_title, "history", clean_event_timestamp, clean_tags
        )
        vec_kw_json = json.dumps(vec_keywords)
        pre_vec = precomputed.get((vec_title, clean_summary, vec_kw_json))
        raw_tags_json = json.dumps(clean_tags)
        if linked_lore.campaign_id == campaign_id and linked_lore.created_at_turn_id == leaf_turn_id:
            conn.execute(
                """
                UPDATE lore_nodes
                SET title = ?, content = ?, entity_tags_json = ?, event_timestamp = ?
                WHERE id = ?
                """,
                (clean_title, clean_summary, raw_tags_json, clean_event_timestamp, linked_lore.id),
            )
            self.vector_store.upsert_entry(
                entry_id=linked_lore.id,
                source_type=source_type,
                world_id=world_id,
                location_id=linked_lore.location_id,
                campaign_id=campaign_id,
                anchor_turn_id=leaf_turn_id,
                title=vec_title,
                content=clean_summary,
                keywords=vec_keywords,
                embedding=pre_vec,
                conn=conn,
            )
            return linked_lore.id

        conn.execute(
            "INSERT OR IGNORE INTO campaign_lore_tombstones (campaign_id, turn_id, lore_id) VALUES (?, ?, ?)",
            (campaign_id, leaf_turn_id, linked_lore.id),
        )
        new_lore_id = f"lore_evt_{uuid.uuid4().hex[:10]}"
        origin_id = linked_lore.origin_lore_id or linked_lore.id
        conn.execute(
            """
            INSERT INTO lore_nodes (
                id, world_id, location_id, container_id, campaign_id,
                created_at_turn_id, origin_lore_id, is_major_event, event_timestamp,
                title, category, content, entity_tags_json
            )
            VALUES (?, ?, ?, NULL, ?, ?, ?, 1, ?, ?, 'history', ?, ?)
            """,
            (
                new_lore_id,
                world_id,
                linked_lore.location_id,
                campaign_id,
                leaf_turn_id,
                origin_id,
                clean_event_timestamp,
                clean_title,
                clean_summary,
                raw_tags_json,
            ),
        )
        self.vector_store.upsert_entry(
            entry_id=new_lore_id,
            source_type=source_type,
            world_id=world_id,
            location_id=linked_lore.location_id,
            campaign_id=campaign_id,
            anchor_turn_id=leaf_turn_id,
            title=vec_title,
            content=clean_summary,
            keywords=vec_keywords,
            embedding=pre_vec,
            conn=conn,
        )
        return new_lore_id

    @staticmethod
    def _update_major_event_turn_and_spatial_conn(
        conn: sqlite3.Connection,
        *,
        campaign_id: str,
        turn_id: str,
        post_turn: Any,
        existing_me: Any,
        updated_lore_id: str | None,
        clean_title: str,
        clean_summary: str,
        clean_tags: list[str],
        date_label_update: str | None = None,
        updated_description: str | None,
        environmental_tags: list[str] | None,
    ) -> None:
        """Update turn post_turn_json major_event payload and optional location spatial override."""
        if post_turn is None or existing_me is None:
            return
        me_updates: dict[str, Any] = {
            "title": clean_title,
            "summary": clean_summary,
            "keywords": clean_tags,
        }
        if date_label_update is not None:
            me_updates["date_label"] = date_label_update
        if updated_lore_id:
            me_updates["lore_node_id"] = updated_lore_id

        if existing_me.scope == "location" and existing_me.location_id:
            if updated_description is not None and updated_description.strip():
                me_updates["updated_description"] = updated_description.strip()
            ov_row = conn.execute(
                """
                SELECT parent_id, is_entry_exit, ui_x, ui_y, icon, metadata_override_json
                FROM campaign_spatial_overrides
                WHERE turn_id = ? AND campaign_id = ? AND entity_type = 'location' AND entity_id = ?
                """,
                (turn_id, campaign_id, existing_me.location_id),
            ).fetchone()
            if ov_row is not None and (updated_description is not None or environmental_tags is not None):
                meta: dict[str, Any] = {}
                if ov_row["metadata_override_json"]:
                    try:
                        parsed = json.loads(ov_row["metadata_override_json"])
                        if isinstance(parsed, dict):
                            meta = dict(parsed)
                    except Exception:
                        meta = {}
                if updated_description is not None and updated_description.strip():
                    meta["description"] = updated_description.strip()
                if environmental_tags is not None:
                    clean_env = [t.strip()[:64] for t in environmental_tags if t and t.strip()]
                    meta["environmental_tags"] = list(dict.fromkeys(clean_env))
                conn.execute(
                    """
                    UPDATE campaign_spatial_overrides
                    SET metadata_override_json = ?
                    WHERE turn_id = ? AND campaign_id = ? AND entity_type = 'location' AND entity_id = ?
                    """,
                    (json.dumps(meta), turn_id, campaign_id, existing_me.location_id),
                )

        new_me = existing_me.model_copy(update=me_updates)
        new_post_turn = post_turn.model_copy(update={"major_event": new_me})
        conn.execute("UPDATE turn_nodes SET post_turn_json = ? WHERE id = ?", (new_post_turn.model_dump_json(), turn_id))

    async def aupdate_campaign_major_event(
        self,
        campaign_id: str,
        turn_id: str,
        *,
        title: str,
        summary: str,
        keywords: list[str],
        event_timestamp: Any = UNSET,
        updated_description: str | None = None,
        environmental_tags: list[str] | None = None,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Edit a World or Location Major Event directly from the Story Major Events tab (GM Mode)."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        self._require_gm_lore_unlocked(campaign)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")
        leaf_turn_id = campaign.active_leaf_turn_id
        branch_turns = self.get_branch_turn_chain(leaf_turn_id)
        valid_turn_ids = {t.id for t in branch_turns}
        if turn_id not in valid_turn_ids:
            raise KeyError(f"Turn '{turn_id}' is not on the active timeline branch")

        clean_title = title.strip()[:120]
        clean_summary = summary.strip()[:2000]
        if not clean_title or not clean_summary:
            raise ValueError("Major event title and summary cannot be empty.")
        clean_tags = normalize_and_validate_entity_tags(
            keywords, strict=False, fallback_title=clean_title, fallback_content=clean_summary
        )

        target_turn = next(t for t in branch_turns if t.id == turn_id)
        post_turn = target_turn.post_turn
        existing_me = post_turn.major_event if post_turn else None

        conn = self._connect()
        try:
            linked_lore, loc_name = self._resolve_major_event_linked_lore_conn(
                conn,
                world_id=campaign.world_id,
                campaign_id=campaign_id,
                turn_id=turn_id,
                valid_turn_ids=valid_turn_ids,
                existing_me=existing_me,
            )
        finally:
            conn.close()

        if existing_me is None and linked_lore is None:
            raise KeyError(f"No major event found on turn '{turn_id}'")

        if event_timestamp is UNSET:
            next_event_ts = linked_lore.event_timestamp if linked_lore is not None else (
                normalize_lore_event_timestamp(existing_me.date_label) if existing_me else None
            )
            next_date_label = None
        else:
            next_event_ts = normalize_lore_event_timestamp(event_timestamp)
            next_date_label = extract_lore_date_label(next_event_ts)

        precomputed: dict[tuple[str, str, str], np.ndarray] = {}
        if linked_lore is not None:
            scope_kind = "location" if linked_lore.location_id else "world"
            vec_title, vec_keywords = format_lore_vector_fields(
                scope_kind, loc_name, clean_title, "history", next_event_ts, clean_tags
            )
            vec_kw_json = json.dumps(vec_keywords)
            precomputed = await _compute_missing_embeddings(
                [((vec_title, clean_summary, vec_kw_json), combine_entry_text(vec_title, clean_summary, vec_keywords))],
                {},
            )

        updated_lore_id: str | None = linked_lore.id if linked_lore else None
        conn = self._connect()
        try:
            if linked_lore is not None:
                updated_lore_id = self._upsert_major_event_lore_conn(
                    conn,
                    world_id=campaign.world_id,
                    campaign_id=campaign_id,
                    leaf_turn_id=leaf_turn_id,
                    linked_lore=linked_lore,
                    loc_name=loc_name,
                    clean_title=clean_title,
                    clean_summary=clean_summary,
                    clean_tags=clean_tags,
                    clean_event_timestamp=next_event_ts,
                    precomputed=precomputed,
                )
            self._update_major_event_turn_and_spatial_conn(
                conn,
                campaign_id=campaign_id,
                turn_id=turn_id,
                post_turn=post_turn,
                existing_me=existing_me,
                updated_lore_id=updated_lore_id,
                clean_title=clean_title,
                clean_summary=clean_summary,
                clean_tags=clean_tags,
                date_label_update=next_date_label,
                updated_description=updated_description,
                environmental_tags=environmental_tags,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    def delete_campaign_major_event(
        self,
        campaign_id: str,
        turn_id: str,
        *,
        owner_id: str | None = None,
    ) -> CampaignStateBundle:
        """Delete a World or Location Major Event (tombstoning its Codex lore and reverting location changes in GM Mode)."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        self._require_gm_lore_unlocked(campaign)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")
        leaf_turn_id = campaign.active_leaf_turn_id
        branch_turns = self.get_branch_turn_chain(leaf_turn_id)
        valid_turn_ids = {t.id for t in branch_turns}
        if turn_id not in valid_turn_ids:
            raise KeyError(f"Turn '{turn_id}' is not on the active timeline branch")

        target_turn = next(t for t in branch_turns if t.id == turn_id)
        post_turn = target_turn.post_turn
        existing_me = post_turn.major_event if post_turn else None

        conn = self._connect()
        try:
            linked_lore, _ = self._resolve_major_event_linked_lore_conn(
                conn,
                world_id=campaign.world_id,
                campaign_id=campaign_id,
                turn_id=turn_id,
                valid_turn_ids=valid_turn_ids,
                existing_me=existing_me,
            )
            if existing_me is None and linked_lore is None:
                raise KeyError(f"No major event found on turn '{turn_id}'")

            if linked_lore is not None:
                if (
                    linked_lore.campaign_id == campaign_id
                    and linked_lore.created_at_turn_id == leaf_turn_id
                ):
                    conn.execute("DELETE FROM lore_nodes WHERE id = ?", (linked_lore.id,))
                    conn.execute("DELETE FROM vector_entries WHERE id = ?", (linked_lore.id,))
                else:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO campaign_lore_tombstones (campaign_id, turn_id, lore_id)
                        VALUES (?, ?, ?)
                        """,
                        (campaign_id, leaf_turn_id, linked_lore.id),
                    )

            if post_turn is not None and existing_me is not None:
                if existing_me.scope == "location" and existing_me.location_id:
                    # Revert description & environmental_tags override from that turn while preserving spatial layout
                    ov_row = conn.execute(
                        """
                        SELECT metadata_override_json
                        FROM campaign_spatial_overrides
                        WHERE turn_id = ? AND campaign_id = ? AND entity_type = 'location' AND entity_id = ?
                        """,
                        (turn_id, campaign_id, existing_me.location_id),
                    ).fetchone()
                    if ov_row and ov_row["metadata_override_json"]:
                        try:
                            meta = json.loads(ov_row["metadata_override_json"])
                        except Exception:
                            meta = {}
                        if isinstance(meta, dict):
                            meta.pop("description", None)
                            meta.pop("environmental_tags", None)
                            conn.execute(
                                """
                                UPDATE campaign_spatial_overrides
                                SET metadata_override_json = ?
                                WHERE turn_id = ? AND campaign_id = ? AND entity_type = 'location' AND entity_id = ?
                                """,
                                (
                                    json.dumps(meta) if meta else None,
                                    turn_id,
                                    campaign_id,
                                    existing_me.location_id,
                                ),
                            )

                new_me = existing_me.model_copy(update={"deleted": True})
                new_post_turn = post_turn.model_copy(update={"major_event": new_me})
                conn.execute(
                    "UPDATE turn_nodes SET post_turn_json = ? WHERE id = ?",
                    (new_post_turn.model_dump_json(), turn_id),
                )

            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)
