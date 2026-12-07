"""Campaign scoped world/location/container lore update mixins."""

from __future__ import annotations

import json
import sqlite3
from typing import Literal
import uuid

import numpy as np

from app.db.repos.base import _compute_missing_embeddings, format_lore_vector_fields
from app.db.vector_store import combine_entry_text
from app.schemas.turn import CampaignRecord, CampaignStateBundle
from app.schemas.world import (
    LocationLoreNodeDraft,
    LoreNode,
    WorldLoreNodeDraft,
    normalize_lore_event_timestamp,
)


class CampaignLoreMixin:
    """Branch-safe world, location, and container lore updates."""

    @staticmethod
    def _require_gm_lore_unlocked(campaign: CampaignRecord) -> None:
        if not campaign.world_settings.unlock_lore:
            raise PermissionError(
                "Unlock Lore & Secrets (GM Mode) must be enabled in World Settings to modify campaign lore or major events."
            )

    def _resolve_campaign_lore_target(
        self,
        campaign_id: str,
        scope_kind: Literal["world", "location", "container"],
        target_id: str | None,
        *,
        owner_id: str | None = None,
    ) -> tuple[CampaignRecord, str, str, set[str]]:
        """Validate ownership, branch visibility/depth, and return (campaign, entity_name, leaf_turn_id, valid_turn_ids)."""
        campaign = self.get_campaign(campaign_id, owner_id=owner_id)
        if not campaign.active_leaf_turn_id:
            raise ValueError(f"Campaign '{campaign_id}' has no active turn")

        leaf_turn_id = campaign.active_leaf_turn_id
        branch_turns = self.get_branch_turn_chain(leaf_turn_id)
        valid_turn_ids = {t.id for t in branch_turns}

        if scope_kind == "world":
            return campaign, "", leaf_turn_id, valid_turn_ids

        if not target_id:
            raise KeyError(f"Missing target ID for '{scope_kind}' lore scope")

        if scope_kind == "location":
            loc = self.get_location(
                target_id, campaign_id=campaign_id, valid_turn_ids=valid_turn_ids
            )
            if loc.world_id != campaign.world_id:
                raise KeyError(
                    f"Location '{target_id}' does not belong to campaign '{campaign_id}'"
                )
            if loc.created_at_turn_id is not None and loc.created_at_turn_id not in valid_turn_ids:
                raise KeyError(
                    f"Location '{target_id}' is not visible on the active timeline branch"
                )
            return campaign, loc.name, leaf_turn_id, valid_turn_ids

        conn = self._connect()
        try:
            c_row = conn.execute(
                "SELECT id, world_id, name, depth, created_at_turn_id FROM location_containers WHERE id = ?",
                (target_id,),
            ).fetchone()
        finally:
            conn.close()
        if not c_row:
            raise KeyError(f"Container '{target_id}' not found")
        if c_row["world_id"] != campaign.world_id:
            raise KeyError(
                f"Container '{target_id}' does not belong to campaign '{campaign_id}'"
            )
        c_turn = c_row["created_at_turn_id"] if "created_at_turn_id" in c_row.keys() else None
        if c_turn is not None and c_turn not in valid_turn_ids:
            raise KeyError(
                f"Container '{target_id}' is not visible on the active timeline branch"
            )
        if int(c_row["depth"]) != 1:
            raise ValueError(
                f"Only Level 1 containers support scoped lore entries (container '{c_row['name']}' is depth {c_row['depth']})."
            )
        return campaign, c_row["name"], leaf_turn_id, valid_turn_ids

    @staticmethod
    def _lore_vector_fields_for_scope(
        scope_kind: Literal["world", "location", "container"],
        scope_name: str,
        title: str,
        category: str,
        event_timestamp: str | None,
        entity_tags: list[str],
    ) -> tuple[str, list[str]]:
        return format_lore_vector_fields(
            scope_kind, scope_name, title, category, event_timestamp, entity_tags
        )

    def _load_scoped_lore_and_vectors_conn(
        self,
        conn: sqlite3.Connection,
        *,
        world_id: str,
        campaign_id: str,
        scope_kind: Literal["world", "location", "container"],
        target_id: str | None,
        valid_turn_ids: set[str],
    ) -> tuple[list[LoreNode], dict[tuple[str, str, str], bytes]]:
        """Load current branch-visible lore rows and cached embedding blobs for the scope."""
        if scope_kind == "world":
            current_lore = self._resolve_world_lore_list(
                conn, world_id, campaign_id=campaign_id, valid_turn_ids=valid_turn_ids
            )
            vec_rows = conn.execute(
                "SELECT title, content, keywords_json, embedding_blob FROM vector_entries WHERE world_id = ? AND source_type = 'lore'",
                (world_id,),
            ).fetchall()
        elif scope_kind == "location":
            current_lore = self._resolve_location_lore_map(
                conn, [target_id or ""], campaign_id=campaign_id, valid_turn_ids=valid_turn_ids
            ).get(target_id or "", [])
            vec_rows = conn.execute(
                "SELECT title, content, keywords_json, embedding_blob FROM vector_entries WHERE world_id = ? AND location_id = ? AND source_type = 'location_lore'",
                (world_id, target_id),
            ).fetchall()
        else:
            current_lore = self._resolve_container_lore_map(
                conn, [target_id or ""], campaign_id=campaign_id, valid_turn_ids=valid_turn_ids
            ).get(target_id or "", [])
            vec_rows = conn.execute(
                "SELECT title, content, keywords_json, embedding_blob FROM vector_entries WHERE world_id = ? AND container_id = ? AND source_type = 'container_lore'",
                (world_id, target_id),
            ).fetchall()
        blobs = {(r["title"], r["content"], r["keywords_json"]): bytes(r["embedding_blob"]) for r in vec_rows}
        return current_lore, blobs

    def _upsert_scoped_lore_vector_conn(
        self,
        conn: sqlite3.Connection,
        *,
        entry_id: str,
        draft_item: LocationLoreNodeDraft | WorldLoreNodeDraft,
        anchor_turn: str | None,
        world_id: str,
        campaign_id: str,
        scope_kind: Literal["world", "location", "container"],
        scope_name: str,
        source_type: str,
        loc_val: str | None,
        cont_val: str | None,
        existing_blobs: dict[tuple[str, str, str], bytes],
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None,
    ) -> None:
        """Delete or upsert vector index entry for a scoped lore node using cached blobs when unchanged."""
        if draft_item.category == "secret":
            conn.execute("DELETE FROM vector_entries WHERE id = ?", (entry_id,))
            return
        eff_ts = (
            normalize_lore_event_timestamp(getattr(draft_item, "event_timestamp", None))
            if draft_item.category == "history"
            else None
        )
        vec_title, vec_keywords = self._lore_vector_fields_for_scope(
            scope_kind, scope_name, draft_item.title, draft_item.category, eff_ts, draft_item.entity_tags
        )
        vec_kw_json = json.dumps(vec_keywords)
        blob_key = (vec_title, draft_item.content, vec_kw_json)
        if blob_key in existing_blobs:
            conn.execute("DELETE FROM vector_entries WHERE id = ?", (entry_id,))
            conn.execute(
                """
                INSERT INTO vector_entries (
                    id, source_type, world_id, location_id, container_id, character_id, campaign_id,
                    anchor_turn_id, title, content, keywords_json, embedding_blob
                )
                VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry_id, source_type, world_id, loc_val, cont_val, campaign_id,
                    anchor_turn, vec_title, draft_item.content, vec_kw_json, existing_blobs[blob_key],
                ),
            )
            return
        pre_vec = precomputed_embeddings.get(blob_key) if precomputed_embeddings else None
        self.vector_store.upsert_entry(
            entry_id=entry_id,
            source_type=source_type,
            world_id=world_id,
            location_id=loc_val,
            container_id=cont_val,
            campaign_id=campaign_id,
            anchor_turn_id=anchor_turn,
            title=vec_title,
            content=draft_item.content,
            keywords=vec_keywords,
            embedding=pre_vec,
            conn=conn,
        )

    def _reconcile_scoped_lore_rows_conn(
        self,
        conn: sqlite3.Connection,
        *,
        world_id: str,
        campaign_id: str,
        leaf_turn_id: str,
        scope_kind: Literal["world", "location", "container"],
        scope_name: str,
        source_type: str,
        loc_val: str | None,
        cont_val: str | None,
        current_lore: list[LoreNode],
        lore_nodes: list[LocationLoreNodeDraft] | list[WorldLoreNodeDraft],
        existing_blobs: dict[tuple[str, str, str], bytes],
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None,
    ) -> None:
        """Apply branch-safe CoW updates, insertions, deletions, and tombstones for scoped lore."""
        current_by_id = {ln.id: ln for ln in current_lore}
        taken_ids = {r["id"] for r in conn.execute("SELECT id FROM lore_nodes").fetchall()}
        matched_current_ids: set[str] = set()

        def _alloc_lore_id() -> str:
            cand = f"lore_{uuid.uuid4().hex[:10]}"
            while cand in taken_ids:
                cand = f"lore_{uuid.uuid4().hex[:10]}"
            taken_ids.add(cand)
            return cand

        for item_lore in lore_nodes:
            next_cat = item_lore.category
            next_is_major = (
                1
                if (scope_kind != "container" and next_cat == "history" and bool(getattr(item_lore, "is_major_event", False)))
                else 0
            )
            next_ev_ts = (
                normalize_lore_event_timestamp(getattr(item_lore, "event_timestamp", None))
                if next_cat == "history"
                else None
            )
            existing = current_by_id.get(item_lore.id) if getattr(item_lore, "id", None) else None
            if existing is not None and existing.id not in matched_current_ids:
                matched_current_ids.add(existing.id)
                unchanged = (
                    existing.title == item_lore.title
                    and existing.category == next_cat
                    and existing.content == item_lore.content
                    and list(existing.entity_tags) == list(item_lore.entity_tags)
                    and (existing.event_timestamp or None) == next_ev_ts
                    and bool(existing.is_major_event) == bool(next_is_major)
                )
                if unchanged:
                    continue
                tags_json = json.dumps(item_lore.entity_tags)
                if existing.campaign_id == campaign_id and existing.created_at_turn_id == leaf_turn_id:
                    conn.execute(
                        """
                        UPDATE lore_nodes
                        SET title = ?, category = ?, content = ?, entity_tags_json = ?,
                            is_major_event = ?, event_timestamp = ?
                        WHERE id = ?
                        """,
                        (
                            item_lore.title, next_cat, item_lore.content, tags_json,
                            next_is_major, next_ev_ts, existing.id,
                        ),
                    )
                    target_entry_id = existing.id
                else:
                    conn.execute(
                        "INSERT OR IGNORE INTO campaign_lore_tombstones (campaign_id, turn_id, lore_id) VALUES (?, ?, ?)",
                        (campaign_id, leaf_turn_id, existing.id),
                    )
                    target_entry_id = _alloc_lore_id()
                    origin_id = existing.origin_lore_id or existing.id
                    conn.execute(
                        """
                        INSERT INTO lore_nodes (
                            id, world_id, location_id, container_id, campaign_id,
                            created_at_turn_id, origin_lore_id, is_major_event, event_timestamp,
                            title, category, content, entity_tags_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            target_entry_id, world_id, loc_val, cont_val, campaign_id, leaf_turn_id,
                            origin_id, next_is_major, next_ev_ts,
                            item_lore.title, next_cat, item_lore.content, tags_json,
                        ),
                    )
            else:
                target_entry_id = _alloc_lore_id()
                conn.execute(
                    """
                    INSERT INTO lore_nodes (
                        id, world_id, location_id, container_id, campaign_id,
                        created_at_turn_id, origin_lore_id, is_major_event, event_timestamp,
                        title, category, content, entity_tags_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        target_entry_id, world_id, loc_val, cont_val, campaign_id, leaf_turn_id,
                        next_is_major, next_ev_ts,
                        item_lore.title, next_cat, item_lore.content, json.dumps(item_lore.entity_tags),
                    ),
                )
            self._upsert_scoped_lore_vector_conn(
                conn,
                entry_id=target_entry_id,
                draft_item=item_lore,
                anchor_turn=leaf_turn_id,
                world_id=world_id,
                campaign_id=campaign_id,
                scope_kind=scope_kind,
                scope_name=scope_name,
                source_type=source_type,
                loc_val=loc_val,
                cont_val=cont_val,
                existing_blobs=existing_blobs,
                precomputed_embeddings=precomputed_embeddings,
            )

        for old_item in current_lore:
            if old_item.id in matched_current_ids:
                continue
            if old_item.campaign_id == campaign_id and old_item.created_at_turn_id == leaf_turn_id:
                conn.execute("DELETE FROM lore_nodes WHERE id = ?", (old_item.id,))
                conn.execute("DELETE FROM vector_entries WHERE id = ?", (old_item.id,))
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO campaign_lore_tombstones (campaign_id, turn_id, lore_id) VALUES (?, ?, ?)",
                    (campaign_id, leaf_turn_id, old_item.id),
                )

    def _update_campaign_scoped_lore(
        self,
        campaign_id: str,
        scope_kind: Literal["world", "location", "container"],
        target_id: str | None,
        lore_nodes: list[LocationLoreNodeDraft] | list[WorldLoreNodeDraft],
        *,
        owner_id: str | None = None,
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None = None,
        enforce_unlock: bool = True,
    ) -> CampaignStateBundle:
        """Persist branch-safe Copy-on-Write world, location, or Level 1 container lore changes anchored to active_leaf_turn_id."""
        campaign, scope_name, leaf_turn_id, valid_turn_ids = self._resolve_campaign_lore_target(
            campaign_id, scope_kind, target_id, owner_id=owner_id
        )
        if enforce_unlock:
            self._require_gm_lore_unlocked(campaign)

        source_type = (
            "lore" if scope_kind == "world" else ("location_lore" if scope_kind == "location" else "container_lore")
        )
        loc_val = target_id if scope_kind == "location" else None
        cont_val = target_id if scope_kind == "container" else None

        conn = self._connect()
        try:
            current_lore, existing_blobs = self._load_scoped_lore_and_vectors_conn(
                conn,
                world_id=campaign.world_id,
                campaign_id=campaign_id,
                scope_kind=scope_kind,
                target_id=target_id,
                valid_turn_ids=valid_turn_ids,
            )
            self._reconcile_scoped_lore_rows_conn(
                conn,
                world_id=campaign.world_id,
                campaign_id=campaign_id,
                leaf_turn_id=leaf_turn_id,
                scope_kind=scope_kind,
                scope_name=scope_name,
                source_type=source_type,
                loc_val=loc_val,
                cont_val=cont_val,
                current_lore=current_lore,
                lore_nodes=lore_nodes,
                existing_blobs=existing_blobs,
                precomputed_embeddings=precomputed_embeddings,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_campaign_state_bundle(campaign_id, owner_id=owner_id)

    async def _aupdate_campaign_scoped_lore(
        self,
        campaign_id: str,
        scope_kind: Literal["world", "location", "container"],
        target_id: str | None,
        lore_nodes: list[LocationLoreNodeDraft] | list[WorldLoreNodeDraft],
        *,
        owner_id: str | None = None,
        enforce_unlock: bool = True,
    ) -> CampaignStateBundle:
        """Validate ownership/GM unlock/branch visibility, pre-compute missing embeddings asynchronously, and save CoW diff."""
        campaign, scope_name, _, _ = self._resolve_campaign_lore_target(
            campaign_id, scope_kind, target_id, owner_id=owner_id
        )
        if enforce_unlock:
            self._require_gm_lore_unlocked(campaign)

        source_type = (
            "lore"
            if scope_kind == "world"
            else ("location_lore" if scope_kind == "location" else "container_lore")
        )

        conn = self._connect()
        try:
            if scope_kind == "world":
                vec_rows = conn.execute(
                    """
                    SELECT title, content, keywords_json, embedding_blob
                    FROM vector_entries
                    WHERE world_id = ? AND source_type = 'lore'
                    """,
                    (campaign.world_id,),
                ).fetchall()
            else:
                scope_col = "location_id" if scope_kind == "location" else "container_id"
                vec_rows = conn.execute(
                    f"""
                    SELECT title, content, keywords_json, embedding_blob
                    FROM vector_entries
                    WHERE world_id = ?
                      AND {scope_col} = ?
                      AND source_type = ?
                    """,
                    (campaign.world_id, target_id, source_type),
                ).fetchall()
            existing_blobs: dict[tuple[str, str, str], bytes] = {
                (r["title"], r["content"], r["keywords_json"]): bytes(r["embedding_blob"])
                for r in vec_rows
            }
        finally:
            conn.close()

        items_to_embed: list[tuple[tuple[str, str, str], str]] = []
        for item_lore in lore_nodes:
            if item_lore.category == "secret":
                continue
            eff_ts = (
                normalize_lore_event_timestamp(getattr(item_lore, "event_timestamp", None))
                if item_lore.category == "history"
                else None
            )
            vec_title, vec_keywords = self._lore_vector_fields_for_scope(
                scope_kind, scope_name, item_lore.title, item_lore.category, eff_ts, item_lore.entity_tags
            )
            vec_kw_json = json.dumps(vec_keywords)
            items_to_embed.append(
                (
                    (vec_title, item_lore.content, vec_kw_json),
                    combine_entry_text(vec_title, item_lore.content, vec_keywords),
                )
            )

        precomputed = await _compute_missing_embeddings(items_to_embed, existing_blobs)
        return self._update_campaign_scoped_lore(
            campaign_id,
            scope_kind,
            target_id,
            lore_nodes,
            owner_id=owner_id,
            precomputed_embeddings=precomputed,
            enforce_unlock=enforce_unlock,
        )

    def update_campaign_world_lore(
        self,
        campaign_id: str,
        lore_nodes: list[WorldLoreNodeDraft],
        *,
        owner_id: str | None = None,
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None = None,
        enforce_unlock: bool = True,
    ) -> CampaignStateBundle:
        """Persist branch-safe Copy-on-Write world-level Codex lore scoped to a single campaign."""
        return self._update_campaign_scoped_lore(
            campaign_id,
            "world",
            None,
            lore_nodes,
            owner_id=owner_id,
            precomputed_embeddings=precomputed_embeddings,
            enforce_unlock=enforce_unlock,
        )

    async def aupdate_campaign_world_lore(
        self,
        campaign_id: str,
        lore_nodes: list[WorldLoreNodeDraft],
        *,
        owner_id: str | None = None,
        enforce_unlock: bool = True,
    ) -> CampaignStateBundle:
        """Pre-compute embeddings asynchronously and save branch-safe campaign World Codex lore."""
        return await self._aupdate_campaign_scoped_lore(
            campaign_id,
            "world",
            None,
            lore_nodes,
            owner_id=owner_id,
            enforce_unlock=enforce_unlock,
        )

    def update_campaign_location_lore(
        self,
        campaign_id: str,
        location_id: str,
        lore_nodes: list[LocationLoreNodeDraft],
        *,
        owner_id: str | None = None,
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None = None,
        enforce_unlock: bool = True,
    ) -> CampaignStateBundle:
        """Persist branch-safe Copy-on-Write location lore scoped strictly to a single campaign."""
        return self._update_campaign_scoped_lore(
            campaign_id,
            "location",
            location_id,
            lore_nodes,
            owner_id=owner_id,
            precomputed_embeddings=precomputed_embeddings,
            enforce_unlock=enforce_unlock,
        )

    async def aupdate_campaign_location_lore(
        self,
        campaign_id: str,
        location_id: str,
        lore_nodes: list[LocationLoreNodeDraft],
        *,
        owner_id: str | None = None,
        enforce_unlock: bool = True,
    ) -> CampaignStateBundle:
        """Validate ownership/branch visibility, pre-compute missing embeddings asynchronously, and save override."""
        return await self._aupdate_campaign_scoped_lore(
            campaign_id,
            "location",
            location_id,
            lore_nodes,
            owner_id=owner_id,
            enforce_unlock=enforce_unlock,
        )

    def update_campaign_container_lore(
        self,
        campaign_id: str,
        container_id: str,
        lore_nodes: list[LocationLoreNodeDraft],
        *,
        owner_id: str | None = None,
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None = None,
        enforce_unlock: bool = True,
    ) -> CampaignStateBundle:
        """Persist branch-safe Copy-on-Write Level 1 container lore scoped strictly to a single campaign."""
        return self._update_campaign_scoped_lore(
            campaign_id,
            "container",
            container_id,
            lore_nodes,
            owner_id=owner_id,
            precomputed_embeddings=precomputed_embeddings,
            enforce_unlock=enforce_unlock,
        )

    async def aupdate_campaign_container_lore(
        self,
        campaign_id: str,
        container_id: str,
        lore_nodes: list[LocationLoreNodeDraft],
        *,
        owner_id: str | None = None,
        enforce_unlock: bool = True,
    ) -> CampaignStateBundle:
        """Validate ownership/Level 1 container, pre-compute missing embeddings asynchronously, and save override."""
        return await self._aupdate_campaign_scoped_lore(
            campaign_id,
            "container",
            container_id,
            lore_nodes,
            owner_id=owner_id,
            enforce_unlock=enforce_unlock,
        )
