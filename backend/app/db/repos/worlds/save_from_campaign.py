"""Persist an active campaign branch's evolved world state via Save As or CoW Update Existing."""

from __future__ import annotations

import json
import sqlite3
import uuid

import numpy as np

from app.db.repos.base import (
    _compute_missing_embeddings,
    format_lore_vector_fields,
)
from app.db.repos.worlds.cast_lifecycle import (
    clone_campaign_created_cast_conn,
    clone_world_bundled_cast_conn,
)
from app.db.repos.worlds.read import _worlds_now_iso
from app.db.repos.worlds.save_from_campaign_preview import (
    SaveWorldValidationError,
    WorldsSaveFromCampaignPreviewMixin,
    _CampaignBranchContext,
    _MaterializedWorldData,
)
from app.db.vector_store import combine_entry_text, current_embedding_fingerprint
from app.schemas.world import (
    MAX_EDGE_DISTANCE_METERS,
    CampaignSaveWorldRequest,
    CampaignSaveWorldResponse,
    LocationContainer,
    LocationEdge,
    LocationNode,
    LoreNode,
    WorldUpdatePayload,
    normalize_compass_direction,
    normalize_edge_distance_mode,
    normalize_edge_is_vertical,
    normalize_edge_obstacles,
    normalize_edge_speed_modifier,
    normalize_edge_travel_mode,
    pick_available_compass_direction,
)


def _load_cached_campaign_world_lore_blobs_conn(
    conn: sqlite3.Connection,
    world_id: str,
    campaign_id: str,
) -> dict[tuple[str, str, str], bytes]:
    """Load world and campaign lore vector blobs matching the active embedding fingerprint."""
    active_fp = current_embedding_fingerprint()
    rows = conn.execute(
        """
        SELECT title, content, keywords_json, embedding_blob, embedding_fingerprint
        FROM vector_entries
        WHERE world_id = ?
          AND source_type IN ('lore', 'location_lore', 'container_lore')
          AND (campaign_id IS NULL OR campaign_id = '' OR campaign_id = ?)
          AND (embedding_fingerprint IS NULL OR embedding_fingerprint = ?)
        """,
        (world_id, campaign_id, active_fp),
    ).fetchall()
    cached: dict[tuple[str, str, str], bytes] = {}
    for r in rows:
        blob = r["embedding_blob"]
        if not blob:
            continue
        cached[(r["title"], r["content"], r["keywords_json"])] = bytes(blob)
    return cached


def _blobs_to_arrays(
    cached_blobs: dict[tuple[str, str, str], bytes],
) -> dict[tuple[str, str, str], np.ndarray]:
    out: dict[tuple[str, str, str], np.ndarray] = {}
    for key, blob in cached_blobs.items():
        vec = np.frombuffer(blob, dtype=np.float32).copy()
        if vec.size > 0:
            out[key] = vec
    return out


def _collect_non_secret_lore_items_to_embed(
    world_lore: list[LoreNode],
    locations: list[LocationNode],
    containers: list[LocationContainer],
) -> list[tuple[tuple[str, str, str], str]]:
    """Collect (cache_key, combined_text) tuples for all non-secret base lore."""
    items: list[tuple[tuple[str, str, str], str]] = []
    for lore in world_lore:
        vec_title, vec_keywords = format_lore_vector_fields(
            "world", "", lore.title, lore.category, lore.event_timestamp, lore.entity_tags
        )
        tags_json = json.dumps(vec_keywords)
        items.append(
            (
                (vec_title, lore.content, tags_json),
                combine_entry_text(vec_title, lore.content, vec_keywords),
            )
        )
    for loc in locations:
        for loc_lore in loc.lore_nodes:
            if loc_lore.category == "secret":
                continue
            vec_title, vec_keywords = format_lore_vector_fields(
                "location", loc.name, loc_lore.title, loc_lore.category, loc_lore.event_timestamp, loc_lore.entity_tags
            )
            vec_kw_json = json.dumps(vec_keywords)
            items.append(
                (
                    (vec_title, loc_lore.content, vec_kw_json),
                    combine_entry_text(vec_title, loc_lore.content, vec_keywords),
                )
            )
    for cont in containers:
        if cont.depth != 1:
            continue
        for cont_lore in cont.lore_nodes:
            if cont_lore.category == "secret":
                continue
            vec_title, vec_keywords = format_lore_vector_fields(
                "container", cont.name, cont_lore.title, cont_lore.category, cont_lore.event_timestamp, cont_lore.entity_tags
            )
            vec_kw_json = json.dumps(vec_keywords)
            items.append(
                (
                    (vec_title, cont_lore.content, vec_kw_json),
                    combine_entry_text(vec_title, cont_lore.content, vec_keywords),
                )
            )
    return items


class WorldsSaveFromCampaignMixin(WorldsSaveFromCampaignPreviewMixin):
    """Save As and Update Existing world materialization from running campaigns."""

    @staticmethod
    def _insert_saved_world_edges_conn(
        conn: sqlite3.Connection,
        *,
        target_world_id: str,
        edges: list[LocationEdge],
        loc_id_map: dict[str, str],
    ) -> None:
        """Insert remapped location edges for a Save As copy without touching characters."""
        occupied_from: dict[str, set[str]] = {}
        for edge in edges:
            from_id = loc_id_map.get(edge.from_location_id)
            to_id = loc_id_map.get(edge.to_location_id)
            if not from_id or not to_id:
                continue
            new_edge_id = f"edge_{uuid.uuid4().hex[:10]}"
            occ = occupied_from.setdefault(from_id, set())
            preferred_dir = normalize_compass_direction(edge.compass_direction, edge.direction_label)
            cdir = (
                preferred_dir
                if getattr(edge, "compass_direction", None)
                else pick_available_compass_direction(preferred_dir, occ)
            )
            occ.add(cdir)
            conn.execute(
                """
                INSERT INTO location_edges (
                    id, world_id, from_location_id, to_location_id,
                    direction_label, compass_direction, distance_meters,
                    speed_modifier, travel_mode, obstacles_json,
                    is_blocked, is_secret, distance_mode, is_vertical, created_at_turn_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    new_edge_id,
                    target_world_id,
                    from_id,
                    to_id,
                    edge.direction_label,
                    cdir,
                    max(1, min(MAX_EDGE_DISTANCE_METERS, int(edge.distance_meters))),
                    normalize_edge_speed_modifier(edge.speed_modifier),
                    normalize_edge_travel_mode(edge.travel_mode),
                    json.dumps(normalize_edge_obstacles(edge.obstacles)),
                    1 if edge.is_blocked else 0,
                    1 if edge.is_secret else 0,
                    normalize_edge_distance_mode(getattr(edge, "distance_mode", "flexible")),
                    1 if normalize_edge_is_vertical(getattr(edge, "is_vertical", False)) else 0,
                ),
            )

    def _insert_saved_vector_entry_conn(
        self,
        conn: sqlite3.Connection,
        *,
        entry_id: str,
        source_type: str,
        target_world_id: str,
        location_id: str | None,
        container_id: str | None,
        title: str,
        content: str,
        keywords: list[str],
        cached_blobs: dict[tuple[str, str, str], bytes],
        precomputed_vecs: dict[tuple[str, str, str], np.ndarray],
        active_fp: str,
    ) -> None:
        """Persist a non-secret lore vector entry reusing cached blobs with active fingerprint."""
        kw_json = json.dumps(keywords)
        key = (title, content, kw_json)
        if key in cached_blobs:
            conn.execute(
                """
                INSERT INTO vector_entries (
                    id, source_type, world_id, location_id, container_id, character_id,
                    campaign_id, anchor_turn_id, title, content, keywords_json,
                    embedding_blob, embedding_fingerprint
                )
                VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?, ?, ?, ?)
                """,
                (
                    entry_id,
                    source_type,
                    target_world_id,
                    location_id,
                    container_id,
                    title,
                    content,
                    kw_json,
                    cached_blobs[key],
                    active_fp,
                ),
            )
            return
        self.vector_store.upsert_entry(
            entry_id=entry_id,
            source_type=source_type,
            world_id=target_world_id,
            location_id=location_id,
            container_id=container_id,
            title=title,
            content=content,
            keywords=keywords,
            embedding=precomputed_vecs.get(key),
            embedding_fingerprint=active_fp,
            conn=conn,
        )

    def _insert_saved_world_lore_conn(
        self,
        conn: sqlite3.Connection,
        *,
        target_world_id: str,
        world_lore: list[LoreNode],
        cached_blobs: dict[tuple[str, str, str], bytes],
        precomputed_vecs: dict[tuple[str, str, str], np.ndarray],
        active_fp: str,
    ) -> tuple[dict[str, str], set[str]]:
        """Persist world-level lore and return artifact ID map + valid new artifact IDs."""
        artifact_id_map: dict[str, str] = {}
        valid_new_artifact_ids: set[str] = set()
        for lore in world_lore:
            new_lore_id = f"lore_{uuid.uuid4().hex[:10]}"
            if lore.category == "artifact":
                valid_new_artifact_ids.add(new_lore_id)
                artifact_id_map[lore.id] = new_lore_id
                if lore.origin_lore_id:
                    artifact_id_map[lore.origin_lore_id] = new_lore_id
            w_is_major = 1 if (lore.category == "history" and bool(lore.is_major_event)) else 0
            w_ev_ts = lore.event_timestamp if lore.category == "history" else None
            conn.execute(
                """
                INSERT INTO lore_nodes (
                    id, world_id, location_id, container_id, campaign_id, is_major_event, event_timestamp,
                    title, category, content, entity_tags_json
                )
                VALUES (?, ?, NULL, NULL, NULL, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_lore_id,
                    target_world_id,
                    w_is_major,
                    w_ev_ts,
                    lore.title,
                    lore.category,
                    lore.content,
                    json.dumps(lore.entity_tags),
                ),
            )
            vec_title, vec_keywords = format_lore_vector_fields(
                "world", "", lore.title, lore.category, w_ev_ts, lore.entity_tags
            )
            self._insert_saved_vector_entry_conn(
                conn,
                entry_id=new_lore_id,
                source_type="lore",
                target_world_id=target_world_id,
                location_id=None,
                container_id=None,
                title=vec_title,
                content=lore.content,
                keywords=vec_keywords,
                cached_blobs=cached_blobs,
                precomputed_vecs=precomputed_vecs,
                active_fp=active_fp,
            )
        return artifact_id_map, valid_new_artifact_ids

    def _insert_saved_location_props_and_lore_conn(
        self,
        conn: sqlite3.Connection,
        *,
        target_world_id: str,
        locations: list[LocationNode],
        loc_id_map: dict[str, str],
        artifact_id_map: dict[str, str],
        valid_new_artifact_ids: set[str],
        cached_blobs: dict[tuple[str, str, str], bytes],
        precomputed_vecs: dict[tuple[str, str, str], np.ndarray],
        active_fp: str,
    ) -> None:
        """Persist remapped location props and location lore nodes."""
        for loc in locations:
            mapped_loc_id = loc_id_map.get(loc.id)
            if not mapped_loc_id:
                continue
            for p_idx, prop in enumerate(loc.props):
                new_prop_id = f"prop_{uuid.uuid4().hex[:10]}"
                mapped_lore_id: str | None = None
                if prop.lore_id:
                    cand = artifact_id_map.get(prop.lore_id)
                    if cand in valid_new_artifact_ids:
                        mapped_lore_id = cand
                prop_flags = [f for f in prop.flags if f != "artifact"]
                if mapped_lore_id:
                    prop_flags.append("artifact")
                mapped_links = [
                    {
                        "from_location_id": loc_id_map[ov.from_location_id],
                        "to_location_id": loc_id_map[ov.to_location_id],
                        "bidirectional": bool(ov.bidirectional),
                    }
                    for ov in (getattr(prop, "unlocks_links", None) or [])
                    if ov.from_location_id in loc_id_map and ov.to_location_id in loc_id_map
                ]
                conn.execute(
                    """
                    INSERT INTO location_props (
                        id, world_id, location_id, campaign_id, name, note, directives, flags_json, lore_id, unlocks_links_json, is_hidden, sort_order
                    )
                    VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_prop_id,
                        target_world_id,
                        mapped_loc_id,
                        prop.name,
                        prop.note,
                        getattr(prop, "directives", "") or "",
                        json.dumps(prop_flags),
                        mapped_lore_id,
                        json.dumps(mapped_links),
                        1 if prop.is_hidden else 0,
                        p_idx,
                    ),
                )
            for loc_lore in loc.lore_nodes:
                new_loc_lore_id = f"lore_{uuid.uuid4().hex[:10]}"
                l_is_major = 1 if (loc_lore.category == "history" and bool(loc_lore.is_major_event)) else 0
                l_ev_ts = loc_lore.event_timestamp if loc_lore.category == "history" else None
                conn.execute(
                    """
                    INSERT INTO lore_nodes (
                        id, world_id, location_id, container_id, campaign_id, is_major_event, event_timestamp,
                        title, category, content, entity_tags_json
                    )
                    VALUES (?, ?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_loc_lore_id,
                        target_world_id,
                        mapped_loc_id,
                        l_is_major,
                        l_ev_ts,
                        loc_lore.title,
                        loc_lore.category,
                        loc_lore.content,
                        json.dumps(loc_lore.entity_tags),
                    ),
                )
                if loc_lore.category != "secret":
                    vec_title, vec_keywords = format_lore_vector_fields(
                        "location", loc.name, loc_lore.title, loc_lore.category, l_ev_ts, loc_lore.entity_tags
                    )
                    self._insert_saved_vector_entry_conn(
                        conn,
                        entry_id=new_loc_lore_id,
                        source_type="location_lore",
                        target_world_id=target_world_id,
                        location_id=mapped_loc_id,
                        container_id=None,
                        title=vec_title,
                        content=loc_lore.content,
                        keywords=vec_keywords,
                        cached_blobs=cached_blobs,
                        precomputed_vecs=precomputed_vecs,
                        active_fp=active_fp,
                    )

    def _insert_saved_container_lore_conn(
        self,
        conn: sqlite3.Connection,
        *,
        target_world_id: str,
        containers: list[LocationContainer],
        cont_id_map: dict[str, str],
        cached_blobs: dict[tuple[str, str, str], bytes],
        precomputed_vecs: dict[tuple[str, str, str], np.ndarray],
        active_fp: str,
    ) -> None:
        """Persist Level-1 container lore nodes and non-secret vectors."""
        for cont in containers:
            if cont.depth != 1:
                continue
            mapped_cont_id = cont_id_map.get(cont.id)
            if not mapped_cont_id:
                continue
            for cont_lore in cont.lore_nodes:
                new_cont_lore_id = f"lore_{uuid.uuid4().hex[:10]}"
                c_ev_ts = cont_lore.event_timestamp if cont_lore.category == "history" else None
                conn.execute(
                    """
                    INSERT INTO lore_nodes (
                        id, world_id, location_id, container_id, campaign_id, is_major_event, event_timestamp,
                        title, category, content, entity_tags_json
                    )
                    VALUES (?, ?, NULL, ?, NULL, 0, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_cont_lore_id,
                        target_world_id,
                        mapped_cont_id,
                        c_ev_ts,
                        cont_lore.title,
                        cont_lore.category,
                        cont_lore.content,
                        json.dumps(cont_lore.entity_tags),
                    ),
                )
                if cont_lore.category != "secret":
                    vec_title, vec_keywords = format_lore_vector_fields(
                        "container", cont.name, cont_lore.title, cont_lore.category, c_ev_ts, cont_lore.entity_tags
                    )
                    self._insert_saved_vector_entry_conn(
                        conn,
                        entry_id=new_cont_lore_id,
                        source_type="container_lore",
                        target_world_id=target_world_id,
                        location_id=None,
                        container_id=mapped_cont_id,
                        title=vec_title,
                        content=cont_lore.content,
                        keywords=vec_keywords,
                        cached_blobs=cached_blobs,
                        precomputed_vecs=precomputed_vecs,
                        active_fp=active_fp,
                    )

    def _persist_save_as_world(
        self,
        ctx: _CampaignBranchContext,
        materialized: _MaterializedWorldData,
        *,
        target_name: str,
        owner_id: str | None,
        cached_blobs: dict[tuple[str, str, str], bytes],
        precomputed_vecs: dict[tuple[str, str, str], np.ndarray],
        include_campaign_created_cast: bool = True,
    ) -> str:
        """Persist a clean user-owned Save As world copy without touching source world/characters."""
        now = _worlds_now_iso()
        active_fp = current_embedding_fingerprint()
        target_world_id = f"world_{uuid.uuid4().hex[:10]}"
        effective_owner = owner_id if owner_id is not None else ctx.world_owner_id
        sorted_containers = sorted(materialized.containers, key=lambda c: c.depth, reverse=True)

        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO worlds (
                    id, owner_id, name, global_rules_json, unsupported_fields_json,
                    seed_key, seed_version, seed_modified, dismissed_seed_version,
                    pending_deletion, created_at
                )
                VALUES (?, ?, ?, ?, ?, NULL, NULL, 0, NULL, 0, ?)
                """,
                (
                    target_world_id,
                    effective_owner,
                    target_name,
                    materialized.global_rules.model_dump_json(),
                    json.dumps(materialized.unsupported_fields),
                    now,
                ),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO world_media_links (world_id, media_id, sort_order, label_override, created_at)
                SELECT ?, media_id, sort_order, label_override, created_at
                FROM world_media_links
                WHERE world_id = ?
                """,
                (target_world_id, ctx.base_world.id),
            )
            valid_image_media_ids = {
                r["media_id"]
                for r in conn.execute(
                    """
                    SELECT wml.media_id
                    FROM world_media_links wml
                    JOIN media_assets ma ON ma.id = wml.media_id
                    WHERE wml.world_id = ? AND ma.media_type = 'image'
                    """,
                    (target_world_id,),
                ).fetchall()
            }
            loc_id_map, cont_id_map = self._replace_world_containers_and_locations_conn(
                conn,
                target_world_id=target_world_id,
                sorted_containers=sorted_containers,
                base_locations=materialized.locations,
                valid_image_media_ids=valid_image_media_ids,
                reuse_ids=False,
                now=now,
            )
            self._insert_saved_world_edges_conn(
                conn,
                target_world_id=target_world_id,
                edges=materialized.edges,
                loc_id_map=loc_id_map,
            )
            artifact_id_map, valid_new_artifact_ids = self._insert_saved_world_lore_conn(
                conn,
                target_world_id=target_world_id,
                world_lore=materialized.world_lore,
                cached_blobs=cached_blobs,
                precomputed_vecs=precomputed_vecs,
                active_fp=active_fp,
            )
            valid_loc_ids = set(loc_id_map.values())
            valid_edge_pairs: set[tuple[str, str]] = set()
            for edge in materialized.edges:
                src_l = loc_id_map.get(edge.from_location_id)
                dst_l = loc_id_map.get(edge.to_location_id)
                if src_l and dst_l:
                    valid_edge_pairs.add((src_l, dst_l))
            clone_world_bundled_cast_conn(
                conn,
                self,
                source_world_id=ctx.base_world.id,
                target_world_id=target_world_id,
                owner_id=effective_owner,
                loc_id_map=loc_id_map,
                valid_loc_ids=valid_loc_ids,
                valid_edge_pairs=valid_edge_pairs,
                artifact_id_map=artifact_id_map,
                valid_artifact_ids=valid_new_artifact_ids,
                mark_source_pending_deletion=False,
                now=now,
            )
            if include_campaign_created_cast:
                clone_campaign_created_cast_conn(
                    conn,
                    self,
                    campaign_id=ctx.campaign.id,
                    target_world_id=target_world_id,
                    owner_id=effective_owner,
                    leaf_character_locations={
                        cid: (
                            st.current_location_id
                            or (st.join_meta.join_location_id if st.join_meta else None)
                        )
                        for cid, st in ctx.leaf_turn.character_states.items()
                    },
                    loc_id_map=loc_id_map,
                    valid_loc_ids=valid_loc_ids,
                    valid_edge_pairs=valid_edge_pairs,
                    artifact_id_map=artifact_id_map,
                    valid_artifact_ids=valid_new_artifact_ids,
                    now=now,
                )
            self._insert_saved_location_props_and_lore_conn(
                conn,
                target_world_id=target_world_id,
                locations=materialized.locations,
                loc_id_map=loc_id_map,
                artifact_id_map=artifact_id_map,
                valid_new_artifact_ids=valid_new_artifact_ids,
                cached_blobs=cached_blobs,
                precomputed_vecs=precomputed_vecs,
                active_fp=active_fp,
            )
            self._insert_saved_container_lore_conn(
                conn,
                target_world_id=target_world_id,
                containers=materialized.containers,
                cont_id_map=cont_id_map,
                cached_blobs=cached_blobs,
                precomputed_vecs=precomputed_vecs,
                active_fp=active_fp,
            )
            conn.commit()
        finally:
            conn.close()
        return target_world_id

    async def asave_world_from_campaign(
        self,
        campaign_id: str,
        req: CampaignSaveWorldRequest,
        *,
        owner_id: str | None = None,
    ) -> CampaignSaveWorldResponse:
        """Materialize the campaign's active branch world and persist via Save As or Update Existing."""
        ctx = self._resolve_campaign_branch_context(campaign_id, owner_id=owner_id)
        if req.mode == "update_existing":
            can_update, disabled_reason = self._check_update_existing_eligibility(ctx, owner_id)
            if not can_update:
                msg_map = {
                    "seeded_world": "Built-in worlds must be saved as a new copy.",
                    "frozen_cow": "This campaign is pinned to a frozen world snapshot; save as a new copy instead.",
                    "not_owner": "Only the owner of this world can update it directly; save as a new copy instead.",
                }
                raise SaveWorldValidationError(
                    msg_map.get(disabled_reason or "", "Cannot update this world directly.")
                )

        materialized = self._build_materialized_world_data(
            ctx,
            include_major_events=req.include_major_events,
            use_current_clock=req.use_current_clock,
            allow_future_history=req.allow_future_history,
            bake_branch_lock_overrides=req.bake_branch_lock_overrides,
        )
        if materialized.validation_errors:
            raise SaveWorldValidationError(materialized.validation_errors[0])

        conn = self._connect()
        try:
            cached_blobs = _load_cached_campaign_world_lore_blobs_conn(
                conn,
                ctx.campaign.world_id,
                ctx.campaign.id,
            )
        finally:
            conn.close()

        items_to_embed = _collect_non_secret_lore_items_to_embed(
            materialized.world_lore,
            materialized.locations,
            materialized.containers,
        )
        precomputed_vecs = await _compute_missing_embeddings(items_to_embed, cached_blobs)

        if req.mode == "save_as":
            new_world_id = self._persist_save_as_world(
                ctx,
                materialized,
                target_name=req.name,
                owner_id=owner_id,
                cached_blobs=cached_blobs,
                precomputed_vecs=precomputed_vecs,
                include_campaign_created_cast=req.include_campaign_created_cast,
            )
            saved_world = self.get_world(new_world_id, base_only=True)
            return CampaignSaveWorldResponse(
                world=saved_world,
                mode="save_as",
                major_events_included=materialized.major_events_included,
            )

        merged_precomputed = _blobs_to_arrays(cached_blobs)
        merged_precomputed.update(precomputed_vecs)
        payload = WorldUpdatePayload(
            name=req.name,
            global_rules=materialized.global_rules,
            containers=materialized.containers,
            locations=materialized.locations,
            edges=materialized.edges,
            lore_nodes=materialized.world_lore,
            unsupported_fields=materialized.unsupported_fields,
        )
        update_maps: dict[str, object] = {}
        updated_world = self.update_world(
            ctx.campaign.world_id,
            payload,
            owner_id=owner_id,
            precomputed_embeddings=merged_precomputed,
            out_maps=update_maps,
        )
        if req.include_campaign_created_cast:
            loc_map = update_maps.get("loc_id_map") or {}
            promo_conn = self._connect()
            try:
                clone_campaign_created_cast_conn(
                    promo_conn,
                    self,
                    campaign_id=ctx.campaign.id,
                    target_world_id=updated_world.id,
                    owner_id=owner_id if owner_id is not None else ctx.world_owner_id,
                    leaf_character_locations={
                        cid: (
                            st.current_location_id
                            or (st.join_meta.join_location_id if st.join_meta else None)
                        )
                        for cid, st in ctx.leaf_turn.character_states.items()
                    },
                    loc_id_map=loc_map,  # type: ignore[arg-type]
                    valid_loc_ids=set(loc_map.values()),  # type: ignore[arg-type]
                    valid_edge_pairs=update_maps.get("valid_edge_pairs") or set(),  # type: ignore[arg-type]
                    artifact_id_map=update_maps.get("artifact_id_map") or {},  # type: ignore[arg-type]
                    valid_artifact_ids=update_maps.get("valid_new_artifact_ids") or set(),  # type: ignore[arg-type]
                )
                promo_conn.commit()
            finally:
                promo_conn.close()
            updated_world = self.get_world(updated_world.id, base_only=True)
        return CampaignSaveWorldResponse(
            world=updated_world,
            mode="update_existing",
            major_events_included=materialized.major_events_included,
        )
