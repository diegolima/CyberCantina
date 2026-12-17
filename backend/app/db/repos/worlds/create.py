"""World draft persistence and async pre-embedding creation mixin."""

from __future__ import annotations

import json
import sqlite3
from typing import Any
import uuid

import numpy as np

from app.db.repos.base import (
    _compute_missing_embeddings,
    format_lore_vector_fields,
)
from app.db.repos.worlds.read import _worlds_now_iso
from app.db.vector_store import combine_entry_text
from app.errors import DomainBadRequestError
from app.schemas.world import (
    MAX_EDGE_DISTANCE_METERS,
    OPPOSITE_COMPASS,
    WorldWizardCommitPayload,
    WorldWizardDraft,
    WorldRecord,
    normalize_compass_direction,
    normalize_edge_distance_mode,
    normalize_edge_is_vertical,
    normalize_edge_obstacles,
    normalize_edge_speed_modifier,
    normalize_edge_travel_mode,
    pick_available_compass_direction,
    remap_ghost_coords_dict,
    sanitize_world_unsupported_fields,
)


class WorldsCreateMixin:
    """World draft creation and initial lore/vector indexing operations."""

    @staticmethod
    def _insert_draft_containers_conn(
        conn: sqlite3.Connection,
        *,
        world_id: str,
        sorted_containers: list[Any],
        key_to_loc_id: dict[str, str],
        valid_loc_ids: set[str],
        now: str,
    ) -> dict[str, str]:
        """Insert macro-to-micro location containers and return old->new ID mapping."""
        cont_id_map: dict[str, str] = {}
        for cont in sorted_containers:
            new_cont_id = f"cont_{uuid.uuid4().hex[:10]}"
            cont_id_map[cont.id] = new_cont_id
            mapped_parent_id: str | None = None
            if cont.parent_container_id:
                mapped_parent_id = cont_id_map.get(cont.parent_container_id)
                if not mapped_parent_id:
                    raise DomainBadRequestError(
                        f"Container '{cont.name}' references missing parent '{cont.parent_container_id}'."
                    )
            ghost_coords_json = json.dumps(
                remap_ghost_coords_dict(
                    getattr(cont, "ghost_coords", {}),
                    key_to_loc_id,
                    valid_ids=valid_loc_ids,
                )
            )
            conn.execute(
                """
                INSERT INTO location_containers (
                    id, world_id, created_at_turn_id, parent_container_id, depth, name,
                    description, environmental_tags_json, ui_x, ui_y, ghost_coords_json, icon, created_at
                )
                VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_cont_id,
                    world_id,
                    mapped_parent_id,
                    cont.depth,
                    cont.name,
                    cont.description,
                    json.dumps(cont.environmental_tags),
                    cont.ui_x,
                    cont.ui_y,
                    ghost_coords_json,
                    cont.icon,
                    now,
                ),
            )
        return cont_id_map

    def _insert_draft_locations_and_props_conn(
        self,
        conn: sqlite3.Connection,
        *,
        world_id: str,
        draft: WorldWizardDraft | WorldWizardCommitPayload,
        key_to_loc_id: dict[str, str],
        cont_id_map: dict[str, str],
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None,
    ) -> dict[str, str]:
        """Insert draft locations, location lore/vectors, and props; return key->name mapping."""
        has_start = any(loc.is_starting_location for loc in draft.locations)
        key_to_loc_name: dict[str, str] = {}
        for idx, loc in enumerate(draft.locations):
            loc_id = key_to_loc_id[loc.key]
            key_to_loc_name[loc.key] = loc.name
            is_start = 1 if (loc.is_starting_location or (not has_start and idx == 0)) else 0
            is_char_start = (
                0 if is_start else (1 if getattr(loc, "is_character_starting_location", False) else 0)
            )
            raw_cont_id = getattr(loc, "container_id", None)
            mapped_loc_cont = cont_id_map.get(raw_cont_id) if raw_cont_id else None
            if raw_cont_id and not mapped_loc_cont:
                raise DomainBadRequestError(
                    f"Location '{loc.name}' references missing container '{raw_cont_id}'."
                )
            is_portal = 1 if (mapped_loc_cont is not None and getattr(loc, "is_entry_exit", False)) else 0
            starting_msg = getattr(loc, "starting_message", "") or ""
            conn.execute(
                """
                INSERT INTO location_nodes (
                    id, world_id, created_at_turn_id, superseded_at_turn_id, container_id, name, summary,
                    description, environmental_tags_json, is_starting_location, is_character_starting_location,
                    is_entry_exit, starting_message, ui_x, ui_y, icon
                )
                VALUES (?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    loc_id,
                    world_id,
                    mapped_loc_cont,
                    loc.name,
                    loc.summary,
                    loc.description,
                    json.dumps(loc.environmental_tags),
                    is_start,
                    is_char_start,
                    is_portal,
                    starting_msg,
                    getattr(loc, "ui_x", None),
                    getattr(loc, "ui_y", None),
                    getattr(loc, "icon", None),
                ),
            )
            self._insert_single_draft_location_lore_and_props_conn(
                conn,
                world_id=world_id,
                loc_id=loc_id,
                loc=loc,
                precomputed_embeddings=precomputed_embeddings,
            )
        return key_to_loc_name

    def _insert_single_draft_location_lore_and_props_conn(
        self,
        conn: sqlite3.Connection,
        *,
        world_id: str,
        loc_id: str,
        loc: Any,
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None,
    ) -> None:
        """Persist location-scoped lore nodes/vectors and props for one draft location."""
        for loc_lore in loc.lore_nodes:
            loc_lore_id = f"lore_{uuid.uuid4().hex[:10]}"
            loc_tags_json = json.dumps(loc_lore.entity_tags)
            loc_is_major = 1 if (loc_lore.category == "history" and getattr(loc_lore, "is_major_event", False)) else 0
            loc_ev_ts = getattr(loc_lore, "event_timestamp", None) if loc_lore.category == "history" else None
            conn.execute(
                """
                INSERT INTO lore_nodes (
                    id, world_id, location_id, campaign_id, is_major_event, event_timestamp,
                    title, category, content, entity_tags_json
                )
                VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?)
                """,
                (
                    loc_lore_id, world_id, loc_id, loc_is_major, loc_ev_ts,
                    loc_lore.title, loc_lore.category, loc_lore.content, loc_tags_json,
                ),
            )
            if loc_lore.category != "secret":
                vec_title, vec_keywords = format_lore_vector_fields(
                    "location", loc.name, loc_lore.title, loc_lore.category, loc_ev_ts, loc_lore.entity_tags
                )
                vec_kw_json = json.dumps(vec_keywords)
                pre_loc_vec = (
                    precomputed_embeddings.get((vec_title, loc_lore.content, vec_kw_json))
                    if precomputed_embeddings
                    else None
                )
                self.vector_store.upsert_entry(
                    entry_id=loc_lore_id,
                    source_type="location_lore",
                    world_id=world_id,
                    location_id=loc_id,
                    title=vec_title,
                    content=loc_lore.content,
                    keywords=vec_keywords,
                    embedding=pre_loc_vec,
                    conn=conn,
                )
        for p_idx, prop in enumerate(getattr(loc, "props", None) or []):
            prop_id = prop.id if prop.id and not prop.id.startswith("new_") else f"prop_{uuid.uuid4().hex[:10]}"
            conn.execute(
                """
                INSERT INTO location_props (
                    id, world_id, location_id, campaign_id, name, note, directives, flags_json, lore_id, unlocks_links_json, is_hidden, sort_order
                )
                VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    prop_id,
                    world_id,
                    loc_id,
                    prop.name,
                    prop.note,
                    getattr(prop, "directives", "") or "",
                    json.dumps(list(prop.flags)),
                    prop.lore_id,
                    json.dumps([ov.model_dump() for ov in (getattr(prop, "unlocks_links", None) or [])]),
                    1 if prop.is_hidden else 0,
                    p_idx,
                ),
            )

    @staticmethod
    def _insert_draft_edges_conn(
        conn: sqlite3.Connection,
        *,
        world_id: str,
        edges: list[Any],
        key_to_loc_id: dict[str, str],
        key_to_loc_name: dict[str, str],
    ) -> None:
        """Persist forward (and optional reverse) edges for a world draft."""
        occupied_from: dict[str, set[str]] = {}
        for edge in edges:
            from_id = key_to_loc_id.get(edge.from_key)
            to_id = key_to_loc_id.get(edge.to_key)
            if not from_id or not to_id:
                continue
            edge_id = f"edge_{uuid.uuid4().hex[:10]}"
            from_occ = occupied_from.setdefault(from_id, set())
            preferred_dir = normalize_compass_direction(edge.compass_direction, edge.direction_label)
            has_explicit_dir = bool(getattr(edge, "compass_direction", None))
            fwd_dir = (
                preferred_dir
                if has_explicit_dir
                else pick_available_compass_direction(preferred_dir, from_occ)
            )
            from_occ.add(fwd_dir)
            fwd_label = edge.direction_label.strip() or f"Passage to {key_to_loc_name.get(edge.to_key, edge.to_key)}"
            fwd_speed = normalize_edge_speed_modifier(edge.speed_modifier)
            fwd_mode = normalize_edge_travel_mode(edge.travel_mode)
            fwd_obs_json = json.dumps(normalize_edge_obstacles(edge.obstacles))
            fwd_blocked = 1 if edge.is_blocked else 0
            fwd_secret = 1 if edge.is_secret else 0
            fwd_dist_mode = normalize_edge_distance_mode(getattr(edge, "distance_mode", "flexible"))
            fwd_vertical = 1 if normalize_edge_is_vertical(getattr(edge, "is_vertical", False)) else 0
            dist_m = max(1, min(MAX_EDGE_DISTANCE_METERS, int(edge.distance_meters)))
            edge_sql = """
                INSERT INTO location_edges (
                    id, world_id, from_location_id, to_location_id,
                    direction_label, compass_direction, distance_meters,
                    speed_modifier, travel_mode, obstacles_json,
                    is_blocked, is_secret, distance_mode, is_vertical, created_at_turn_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """
            conn.execute(
                edge_sql,
                (
                    edge_id, world_id, from_id, to_id, fwd_label, fwd_dir, dist_m,
                    fwd_speed, fwd_mode, fwd_obs_json, fwd_blocked, fwd_secret, fwd_dist_mode, fwd_vertical,
                ),
            )
            if edge.bidirectional:
                rev_id = f"edge_{uuid.uuid4().hex[:10]}"
                to_occ = occupied_from.setdefault(to_id, set())
                rev_dir = (
                    OPPOSITE_COMPASS[fwd_dir]
                    if has_explicit_dir
                    else pick_available_compass_direction(OPPOSITE_COMPASS[fwd_dir], to_occ)
                )
                to_occ.add(rev_dir)
                rev_label = (
                    edge.reverse_direction_label.strip()
                    or f"Return to {key_to_loc_name.get(edge.from_key, edge.from_key)}"
                )
                conn.execute(
                    edge_sql,
                    (
                        rev_id, world_id, to_id, from_id, rev_label, rev_dir, dist_m,
                        fwd_speed, fwd_mode, fwd_obs_json, fwd_blocked, fwd_secret, fwd_dist_mode, fwd_vertical,
                    ),
                )

    def _insert_draft_world_and_container_lore_conn(
        self,
        conn: sqlite3.Connection,
        *,
        world_id: str,
        draft: WorldWizardDraft | WorldWizardCommitPayload,
        sorted_containers: list[Any],
        cont_id_map: dict[str, str],
        lore_embeddings: list[np.ndarray] | None,
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None,
    ) -> None:
        """Persist world-level lore and Level-1 container lore with vector entries."""
        for idx, lore in enumerate(draft.lore_nodes):
            lore_id = f"lore_{uuid.uuid4().hex[:10]}"
            tags_json = json.dumps(lore.entity_tags)
            w_is_major = 1 if (lore.category == "history" and getattr(lore, "is_major_event", False)) else 0
            w_ev_ts = getattr(lore, "event_timestamp", None) if lore.category == "history" else None
            conn.execute(
                """
                INSERT INTO lore_nodes (
                    id, world_id, location_id, campaign_id, is_major_event, event_timestamp,
                    title, category, content, entity_tags_json
                )
                VALUES (?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?)
                """,
                (lore_id, world_id, w_is_major, w_ev_ts, lore.title, lore.category, lore.content, tags_json),
            )
            vec_title, vec_keywords = format_lore_vector_fields(
                "world", "", lore.title, lore.category, w_ev_ts, lore.entity_tags
            )
            vec_kw_json = json.dumps(vec_keywords)
            precomputed = (
                lore_embeddings[idx]
                if lore_embeddings is not None and idx < len(lore_embeddings)
                else (precomputed_embeddings.get((vec_title, lore.content, vec_kw_json)) if precomputed_embeddings else None)
            )
            self.vector_store.upsert_entry(
                entry_id=lore_id,
                source_type="lore",
                world_id=world_id,
                title=vec_title,
                content=lore.content,
                keywords=vec_keywords,
                embedding=precomputed,
                conn=conn,
            )

        for cont in sorted_containers:
            if cont.depth != 1:
                continue
            mapped_cont_id = cont_id_map.get(cont.id)
            if not mapped_cont_id:
                continue
            for cont_lore in getattr(cont, "lore_nodes", None) or []:
                cont_lore_id = f"lore_{uuid.uuid4().hex[:10]}"
                cont_tags_json = json.dumps(cont_lore.entity_tags)
                c_ev_ts = getattr(cont_lore, "event_timestamp", None) if cont_lore.category == "history" else None
                conn.execute(
                    """
                    INSERT INTO lore_nodes (
                        id, world_id, location_id, container_id, campaign_id, is_major_event, event_timestamp,
                        title, category, content, entity_tags_json
                    )
                    VALUES (?, ?, NULL, ?, NULL, 0, ?, ?, ?, ?, ?)
                    """,
                    (
                        cont_lore_id, world_id, mapped_cont_id, c_ev_ts,
                        cont_lore.title, cont_lore.category, cont_lore.content, cont_tags_json,
                    ),
                )
                if cont_lore.category != "secret":
                    vec_title, vec_keywords = format_lore_vector_fields(
                        "container", cont.name, cont_lore.title, cont_lore.category, c_ev_ts, cont_lore.entity_tags
                    )
                    vec_kw_json = json.dumps(vec_keywords)
                    pre_cont_vec = (
                        precomputed_embeddings.get((vec_title, cont_lore.content, vec_kw_json))
                        if precomputed_embeddings
                        else None
                    )
                    self.vector_store.upsert_entry(
                        entry_id=cont_lore_id,
                        source_type="container_lore",
                        world_id=world_id,
                        container_id=mapped_cont_id,
                        title=vec_title,
                        content=cont_lore.content,
                        keywords=vec_keywords,
                        embedding=pre_cont_vec,
                        conn=conn,
                    )

    def create_world_from_draft(
        self,
        draft: WorldWizardDraft | WorldWizardCommitPayload,
        world_id: str | None = None,
        lore_embeddings: list[np.ndarray] | None = None,
        owner_id: str | None = None,
        precomputed_embeddings: dict[tuple[str, str, str], np.ndarray] | None = None,
        unsupported_fields: dict[str, Any] | None = None,
    ) -> WorldRecord:
        """Persist a WorldWizardDraft (rules, containers, locations, edges, lore) and index lore vectors."""
        w_id = world_id or f"world_{uuid.uuid4().hex[:10]}"
        now = _worlds_now_iso()
        containers = list(getattr(draft, "containers", None) or [])
        # Insert macro containers first (higher depth first) so parent rows exist before children.
        sorted_containers = sorted(containers, key=lambda c: (-c.depth, c.name))
        clean_unsupported = sanitize_world_unsupported_fields(unsupported_fields or {}, strict=True)
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO worlds (id, owner_id, name, global_rules_json, unsupported_fields_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (w_id, owner_id, draft.name, draft.global_rules.model_dump_json(), json.dumps(clean_unsupported), now),
            )
            key_to_loc_id = {loc.key: f"loc_{uuid.uuid4().hex[:10]}" for loc in draft.locations}
            cont_id_map = self._insert_draft_containers_conn(
                conn,
                world_id=w_id,
                sorted_containers=sorted_containers,
                key_to_loc_id=key_to_loc_id,
                valid_loc_ids=set(key_to_loc_id.values()),
                now=now,
            )
            key_to_loc_name = self._insert_draft_locations_and_props_conn(
                conn,
                world_id=w_id,
                draft=draft,
                key_to_loc_id=key_to_loc_id,
                cont_id_map=cont_id_map,
                precomputed_embeddings=precomputed_embeddings,
            )
            self._insert_draft_edges_conn(
                conn,
                world_id=w_id,
                edges=draft.edges,
                key_to_loc_id=key_to_loc_id,
                key_to_loc_name=key_to_loc_name,
            )
            self._insert_draft_world_and_container_lore_conn(
                conn,
                world_id=w_id,
                draft=draft,
                sorted_containers=sorted_containers,
                cont_id_map=cont_id_map,
                lore_embeddings=lore_embeddings,
                precomputed_embeddings=precomputed_embeddings,
            )
            conn.commit()
        finally:
            conn.close()

        return self.get_world(w_id)

    async def acreate_world_from_draft(
        self,
        draft: WorldWizardDraft | WorldWizardCommitPayload,
        world_id: str | None = None,
        owner_id: str | None = None,
    ) -> WorldRecord:
        """Asynchronously pre-compute world, location, & L1 container lore embeddings and persist draft."""
        items_to_embed: list[tuple[tuple[str, str, str], str]] = []
        for lore in draft.lore_nodes:
            w_ev_ts = getattr(lore, "event_timestamp", None) if lore.category == "history" else None
            vec_title, vec_keywords = format_lore_vector_fields(
                "world", "", lore.title, lore.category, w_ev_ts, lore.entity_tags
            )
            tags_json = json.dumps(vec_keywords)
            items_to_embed.append(
                (
                    (vec_title, lore.content, tags_json),
                    combine_entry_text(vec_title, lore.content, vec_keywords),
                )
            )
        for loc in draft.locations:
            for loc_lore in loc.lore_nodes:
                if loc_lore.category == "secret":
                    continue
                l_ev_ts = getattr(loc_lore, "event_timestamp", None) if loc_lore.category == "history" else None
                vec_title, vec_keywords = format_lore_vector_fields(
                    "location", loc.name, loc_lore.title, loc_lore.category, l_ev_ts, loc_lore.entity_tags
                )
                vec_kw_json = json.dumps(vec_keywords)
                items_to_embed.append(
                    (
                        (vec_title, loc_lore.content, vec_kw_json),
                        combine_entry_text(vec_title, loc_lore.content, vec_keywords),
                    )
                )
        for cont in getattr(draft, "containers", None) or []:
            if cont.depth != 1:
                continue
            for cont_lore in getattr(cont, "lore_nodes", None) or []:
                if cont_lore.category == "secret":
                    continue
                c_ev_ts = getattr(cont_lore, "event_timestamp", None) if cont_lore.category == "history" else None
                vec_title, vec_keywords = format_lore_vector_fields(
                    "container", cont.name, cont_lore.title, cont_lore.category, c_ev_ts, cont_lore.entity_tags
                )
                vec_kw_json = json.dumps(vec_keywords)
                items_to_embed.append(
                    (
                        (vec_title, cont_lore.content, vec_kw_json),
                        combine_entry_text(vec_title, cont_lore.content, vec_keywords),
                    )
                )
        precomputed = await _compute_missing_embeddings(items_to_embed, {})
        return self.create_world_from_draft(
            draft,
            world_id=world_id,
            owner_id=owner_id,
            precomputed_embeddings=precomputed,
        )
