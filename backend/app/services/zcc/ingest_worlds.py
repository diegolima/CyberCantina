"""World, container, location, prop, edge, lore, and media ingestion helpers."""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import uuid
import zipfile
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.db.repository import CantinaRepository, format_lore_vector_fields, utc_now_iso
from app.dependencies import (
    enforce_quota_and_commit_staged_files,
    enforce_quota_and_write_webp,
    get_user_media_lock,
    render_webp_bytes,
    safe_resolve_asset_path,
)
from app.schemas.auth import UserProfile
from app.schemas.character import sanitize_character_markup
from app.schemas.import_export import ImportCommitRequest
from app.schemas.world import (
    WorldGlobalRules,
    extract_edge_consistency_fields,
    extract_edge_distance_meters,
    extract_edge_link_fields,
    extract_world_unsupported_fields,
    normalize_lore_category,
    normalize_lore_event_timestamp,
    remap_ghost_coords_dict,
)
from app.security.log_sanitize import sanitize_log_value
from app.services.zcc.campaign_remap_core import _remap_link_overrides_list
from app.services.zcc.ingest_media_prep import PreparedImportMedia, _resolve_conflict_strategy
from app.services.zcc.staging import _resolve_zip_member, read_zip_member_bounded

logger = logging.getLogger("cybercantina.import_export")


def _write_world_media_and_videos(
    repo: CantinaRepository,
    zf: zipfile.ZipFile,
    w: dict[str, Any],
    w_idx: int,
    *,
    actor_user: UserProfile | None,
    eff_images: bool,
    prep: PreparedImportMedia,
    zip_names: set[str],
    id_remap: dict[str, str],
    written_world_files: list[Path],
    acquire_lock: bool = True,
    now: str,
) -> tuple[list[tuple[str, str, str, str, str, int, int, str]], list[tuple[Any, ...]]]:
    imported_world_media_rows: list[tuple[str, str, str, str, str, int, int, str]] = []
    imported_world_videos: list[tuple[Any, ...]] = []
    if not eff_images:
        return imported_world_media_rows, imported_world_videos

    for m_idx, m_item in enumerate(w.get("media") or []):
        if not isinstance(m_item, dict) or str(m_item.get("media_type") or "image") != "image":
            continue
        zip_member = _resolve_zip_member(m_item.get("url", ""), zip_names)
        if not zip_member:
            continue
        old_media_id = str(m_item.get("id") or "")
        new_media_id = f"wmed_{uuid.uuid4().hex[:10]}"
        if old_media_id:
            id_remap[old_media_id] = new_media_id
        filename = f"{new_media_id}.webp"
        target_path = safe_resolve_asset_path("images", filename, media_dir=repo.media_dir)
        pre = prep.pre_rendered_world_media.get((w_idx, m_idx))
        webp_bytes = (
            pre
            if pre is not None
            else render_webp_bytes(
                read_zip_member_bounded(
                    zf,
                    zip_member,
                    max_bytes=20 * 1024 * 1024,
                    budget_remaining=prep.archive_budget_remaining,
                ),
                square_crop=False,
                max_size=1920,
            )
        )
        if actor_user is not None:
            enforce_quota_and_write_webp(
                repo, actor_user, webp_bytes, target_path, acquire_lock=acquire_lock
            )
        else:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_bytes(webp_bytes)
        written_world_files.append(target_path)

        sort_ord = int(
            m_item.get("sort_order") if m_item.get("sort_order") is not None else len(imported_world_media_rows)
        )
        imported_world_media_rows.append(
            (
                new_media_id,
                "image",
                filename,
                str(m_item.get("label") or "").strip(),
                "image/webp",
                len(webp_bytes),
                sort_ord,
                str(m_item.get("created_at") or now),
            )
        )
        staged_v = prep.staged_videos.get(("world", w_idx, m_idx))
        if staged_v is not None:
            v_src, v_probe = staged_v
            vid_id = f"vid_{uuid.uuid4().hex[:10]}"
            vid_fname = f"{vid_id}{v_probe.extension}"
            vid_dst = safe_resolve_asset_path("videos", vid_fname, media_dir=repo.media_dir)
            if actor_user is not None:
                enforce_quota_and_commit_staged_files(
                    repo, actor_user, [(v_src, vid_dst)], acquire_lock=acquire_lock
                )
            else:
                vid_dst.parent.mkdir(parents=True, exist_ok=True)
                os.replace(v_src, vid_dst)
            written_world_files.append(vid_dst)
            imported_world_videos.append(
                (
                    vid_id,
                    vid_fname,
                    v_probe.mime_type,
                    str(m_item.get("label") or "").strip(),
                    v_probe.byte_size,
                    v_probe.duration_ms,
                    v_probe.width,
                    v_probe.height,
                    new_media_id,
                    now,
                )
            )
    return imported_world_media_rows, imported_world_videos


def _insert_world_containers_and_lore(
    repo: CantinaRepository,
    conn: sqlite3.Connection,
    w: dict[str, Any],
    *,
    new_world_id: str,
    valid_imported_media_ids: set[str],
    id_remap: dict[str, str],
    now: str,
) -> None:
    raw_containers = sorted(
        w.get("containers", []),
        key=lambda c: int(c.get("depth", 1)),
        reverse=True,
    )
    for cont in raw_containers:
        old_cont_id = cont.get("id")
        new_cont_id = f"cont_{uuid.uuid4().hex[:10]}"
        if old_cont_id:
            id_remap[old_cont_id] = new_cont_id
        old_parent_id = cont.get("parent_container_id")
        mapped_parent_id = id_remap.get(old_parent_id) if old_parent_id else None
        old_cont_media = cont.get("image_media_id")
        mapped_cont_media = (
            id_remap.get(old_cont_media)
            if old_cont_media and id_remap.get(old_cont_media) in valid_imported_media_ids
            else None
        )
        c_depth = int(cont.get("depth", 1))
        ghost_coords_json = json.dumps(
            remap_ghost_coords_dict(cont.get("ghost_coords") or {}, id_remap)
        )
        conn.execute(
            """
            INSERT INTO location_containers (
                id, world_id, created_at_turn_id, parent_container_id, depth, name,
                description, environmental_tags_json, ui_x, ui_y, ghost_coords_json, icon, image_media_id, created_at
            )
            VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_cont_id,
                new_world_id,
                mapped_parent_id,
                c_depth,
                cont.get("name", "Unnamed Container"),
                cont.get("description", ""),
                json.dumps(cont.get("environmental_tags", [])),
                cont.get("ui_x"),
                cont.get("ui_y"),
                ghost_coords_json,
                cont.get("icon"),
                mapped_cont_media,
                cont.get("created_at") or now,
            ),
        )
        if c_depth == 1:
            for c_lore in cont.get("lore_nodes", []):
                old_cl_id = c_lore.get("id")
                new_cl_id = f"lore_{uuid.uuid4().hex[:10]}"
                if old_cl_id:
                    id_remap[old_cl_id] = new_cl_id
                clean_c_cat = normalize_lore_category(
                    c_lore.get("category", "history"),
                    allow_secret=True,
                    allow_artifact=False,
                    strict=False,
                )
                c_ev_ts = (
                    normalize_lore_event_timestamp(c_lore.get("event_timestamp"), strict=False)
                    if clean_c_cat == "history"
                    else None
                )
                conn.execute(
                    """
                    INSERT INTO lore_nodes (
                        id, world_id, location_id, container_id, campaign_id, is_major_event, event_timestamp,
                        title, category, content, entity_tags_json
                    )
                    VALUES (?, ?, NULL, ?, NULL, 0, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_cl_id,
                        new_world_id,
                        new_cont_id,
                        c_ev_ts,
                        c_lore.get("title", "Container Lore"),
                        clean_c_cat,
                        c_lore.get("content", ""),
                        json.dumps(c_lore.get("entity_tags", [])),
                    ),
                )
                if clean_c_cat != "secret":
                    vec_title, vec_kws = format_lore_vector_fields(
                        "container",
                        cont.get("name", ""),
                        c_lore.get("title", ""),
                        clean_c_cat,
                        c_ev_ts,
                        c_lore.get("entity_tags", []),
                    )
                    repo.vector_store.upsert_entry(
                        entry_id=new_cl_id,
                        source_type="container_lore",
                        world_id=new_world_id,
                        container_id=new_cont_id,
                        title=vec_title,
                        content=c_lore.get("content", ""),
                        keywords=vec_kws,
                        embedding=None,
                        conn=conn,
                    )


def _insert_world_locations_and_lore(
    repo: CantinaRepository,
    conn: sqlite3.Connection,
    w: dict[str, Any],
    *,
    new_world_id: str,
    valid_imported_media_ids: set[str],
    id_remap: dict[str, str],
) -> None:
    for loc in w.get("locations", []):
        old_loc_id = loc.get("id")
        new_loc_id = (
            id_remap[old_loc_id]
            if old_loc_id and old_loc_id in id_remap
            else f"loc_{uuid.uuid4().hex[:10]}"
        )
        old_loc_cont_id = loc.get("container_id")
        mapped_loc_cont_id = id_remap.get(old_loc_cont_id) if old_loc_cont_id else None
        old_loc_media = loc.get("image_media_id")
        mapped_loc_media = (
            id_remap.get(old_loc_media)
            if old_loc_media and id_remap.get(old_loc_media) in valid_imported_media_ids
            else None
        )
        old_anchor_id = loc.get("anchor_location_id")
        mapped_anchor_id = (
            id_remap.get(old_anchor_id)
            if old_anchor_id and old_anchor_id in id_remap and old_anchor_id != old_loc_id
            else None
        )
        if not mapped_loc_cont_id:
            mapped_anchor_id = None
        conn.execute(
            """
            INSERT INTO location_nodes (
                id, world_id, created_at_turn_id, superseded_at_turn_id, container_id,
                name, summary, description, environmental_tags_json,
                is_starting_location, is_character_starting_location, is_entry_exit, starting_message,
                ui_x, ui_y, icon, image_media_id, anchor_location_id
            )
            VALUES (?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_loc_id,
                new_world_id,
                mapped_loc_cont_id,
                loc.get("name", "Unnamed Location"),
                loc.get("summary", ""),
                loc.get("description", ""),
                json.dumps(loc.get("environmental_tags", [])),
                1 if loc.get("is_starting_location") else 0,
                (
                    0
                    if loc.get("is_starting_location")
                    else (1 if loc.get("is_character_starting_location") else 0)
                ),
                1 if loc.get("is_entry_exit") else 0,
                loc.get("starting_message", "") or "",
                loc.get("ui_x"),
                loc.get("ui_y"),
                loc.get("icon"),
                mapped_loc_media,
                mapped_anchor_id,
            ),
        )

        for loc_lore in loc.get("lore_nodes", []):
            old_ll_id = loc_lore.get("id")
            new_ll_id = f"lore_{uuid.uuid4().hex[:10]}"
            if old_ll_id:
                id_remap[old_ll_id] = new_ll_id
            clean_ll_cat = normalize_lore_category(
                loc_lore.get("category", "history"),
                allow_secret=True,
                allow_artifact=False,
                strict=False,
            )
            ll_is_major = 1 if (clean_ll_cat == "history" and bool(loc_lore.get("is_major_event"))) else 0
            ll_ev_ts = (
                normalize_lore_event_timestamp(loc_lore.get("event_timestamp"), strict=False)
                if clean_ll_cat == "history"
                else None
            )
            conn.execute(
                """
                INSERT INTO lore_nodes (
                    id, world_id, location_id, campaign_id, is_major_event, event_timestamp,
                    title, category, content, entity_tags_json
                )
                VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_ll_id,
                    new_world_id,
                    new_loc_id,
                    ll_is_major,
                    ll_ev_ts,
                    loc_lore.get("title", "Lore"),
                    clean_ll_cat,
                    loc_lore.get("content", ""),
                    json.dumps(loc_lore.get("entity_tags", [])),
                ),
            )
            if clean_ll_cat != "secret":
                vec_title, vec_kws = format_lore_vector_fields(
                    "location",
                    loc.get("name", ""),
                    loc_lore.get("title", ""),
                    clean_ll_cat,
                    ll_ev_ts,
                    loc_lore.get("entity_tags", []),
                )
                repo.vector_store.upsert_entry(
                    entry_id=f"lore_{new_ll_id}",
                    source_type="location_lore",
                    world_id=new_world_id,
                    location_id=new_loc_id,
                    title=vec_title,
                    content=loc_lore.get("content", ""),
                    keywords=vec_kws,
                    embedding=None,
                    conn=conn,
                )


def _insert_world_lore_props_and_edges(
    repo: CantinaRepository,
    conn: sqlite3.Connection,
    w: dict[str, Any],
    *,
    new_world_id: str,
    id_remap: dict[str, str],
) -> None:
    for w_lore in w.get("lore_nodes", []):
        old_wl_id = w_lore.get("id")
        new_wl_id = f"lore_{uuid.uuid4().hex[:10]}"
        if old_wl_id:
            id_remap[old_wl_id] = new_wl_id
        clean_wl_cat = normalize_lore_category(
            w_lore.get("category", "history"),
            allow_secret=False,
            allow_artifact=True,
            strict=False,
        )
        wl_is_major = 1 if (clean_wl_cat == "history" and bool(w_lore.get("is_major_event"))) else 0
        wl_ev_ts = (
            normalize_lore_event_timestamp(w_lore.get("event_timestamp"), strict=False)
            if clean_wl_cat == "history"
            else None
        )
        conn.execute(
            """
            INSERT INTO lore_nodes (
                id, world_id, location_id, campaign_id, is_major_event, event_timestamp,
                title, category, content, entity_tags_json
            )
            VALUES (?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_wl_id,
                new_world_id,
                wl_is_major,
                wl_ev_ts,
                w_lore.get("title", "World Lore"),
                clean_wl_cat,
                w_lore.get("content", ""),
                json.dumps(w_lore.get("entity_tags", [])),
            ),
        )
        vec_title, vec_kws = format_lore_vector_fields(
            "world",
            "",
            w_lore.get("title", "World Lore"),
            clean_wl_cat,
            wl_ev_ts,
            w_lore.get("entity_tags", []),
        )
        repo.vector_store.upsert_entry(
            entry_id=f"lore_{new_wl_id}",
            source_type="lore",
            world_id=new_world_id,
            title=vec_title,
            content=w_lore.get("content", ""),
            keywords=vec_kws,
            embedding=None,
            conn=conn,
        )

    for loc in w.get("locations", []):
        old_loc_id = loc.get("id")
        mapped_loc_id = id_remap.get(old_loc_id) if old_loc_id else None
        if not mapped_loc_id:
            continue
        for p_idx, prop in enumerate(loc.get("props") or []):
            if not isinstance(prop, dict):
                continue
            raw_pname = str(prop.get("name") or "").strip()[:160]
            if not raw_pname:
                continue
            old_pid = prop.get("id")
            new_pid = f"prop_{uuid.uuid4().hex[:10]}"
            if old_pid:
                id_remap[str(old_pid)] = new_pid
            raw_lore_id = prop.get("lore_id")
            mapped_lore_id = (
                id_remap.get(str(raw_lore_id))
                if raw_lore_id and str(raw_lore_id) in id_remap
                else None
            )
            raw_flags = [
                str(f).strip().lower()
                for f in (prop.get("flags") or [])
                if str(f).strip().lower() in ("permanent", "artifact")
            ]
            if mapped_lore_id and "artifact" not in raw_flags:
                raw_flags.append("artifact")
            elif not mapped_lore_id:
                raw_flags = [f for f in raw_flags if f != "artifact"]
            remapped_unlocks = _remap_link_overrides_list(prop.get("unlocks_links"), id_remap)
            conn.execute(
                """
                INSERT INTO location_props (
                    id, world_id, location_id, campaign_id, name, note, directives, flags_json, lore_id, is_hidden, sort_order, unlocks_links_json
                )
                VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_pid,
                    new_world_id,
                    mapped_loc_id,
                    raw_pname,
                    str(prop.get("note") or "")[:300],
                    sanitize_character_markup(str(prop.get("directives") or ""), single_line=True)[:300],
                    json.dumps(list(dict.fromkeys(raw_flags))),
                    mapped_lore_id,
                    1 if prop.get("is_hidden") else 0,
                    p_idx,
                    json.dumps(remapped_unlocks),
                ),
            )

    _insert_world_edges(conn, w, new_world_id=new_world_id, id_remap=id_remap)


def _insert_world_edges(
    conn: sqlite3.Connection,
    w: dict[str, Any],
    *,
    new_world_id: str,
    id_remap: dict[str, str],
) -> None:
    for edge in w.get("edges", []):
        old_edge_id = edge.get("id")
        new_edge_id = f"edge_{uuid.uuid4().hex[:10]}"
        if old_edge_id:
            id_remap[str(old_edge_id)] = new_edge_id
        from_id = id_remap.get(edge.get("from_location_id", ""), edge.get("from_location_id"))
        to_id = id_remap.get(edge.get("to_location_id", ""), edge.get("to_location_id"))
        speed_modifier, travel_mode, obstacles, is_blocked, is_secret = extract_edge_link_fields(edge)
        distance_mode, is_vertical = extract_edge_consistency_fields(edge)
        conn.execute(
            """
            INSERT INTO location_edges (
                id, world_id, from_location_id, to_location_id,
                direction_label, compass_direction, distance_meters,
                speed_modifier, travel_mode, obstacles_json,
                is_blocked, is_secret, distance_mode, is_vertical,
                created_at_turn_id, superseded_at_turn_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)
            """,
            (
                new_edge_id,
                new_world_id,
                from_id,
                to_id,
                edge.get("direction_label", "forward"),
                edge.get("compass_direction"),
                extract_edge_distance_meters(edge),
                speed_modifier,
                travel_mode,
                json.dumps(obstacles),
                1 if is_blocked else 0,
                1 if is_secret else 0,
                distance_mode,
                1 if is_vertical else 0,
            ),
        )


def _ingest_single_world(
    repo: CantinaRepository,
    zf: zipfile.ZipFile,
    w: dict[str, Any],
    w_idx: int,
    *,
    user_id: str,
    actor_user: UserProfile | None,
    strategy: str,
    is_campaign_private_world: bool,
    eff_images: bool,
    prep: PreparedImportMedia,
    zip_names: set[str],
    id_remap: dict[str, str],
    written_world_files: list[Path],
) -> tuple[str, str]:
    old_world_id = str(w.get("id") or "")
    w_name = str(w.get("name") or "Unnamed World").strip()
    new_world_id = f"world_{uuid.uuid4().hex[:10]}"
    id_remap[old_world_id] = new_world_id

    final_name = w_name
    if not is_campaign_private_world and strategy == "copy":
        existing = [
            ew for ew in repo.list_worlds(owner_id=user_id) if ew.name.strip().lower() == w_name.lower()
        ]
        if existing:
            final_name = f"{w_name} (Imported)"

    try:
        world_unsupported = extract_world_unsupported_fields(w, strict=True)
    except ValueError as exc:
        logger.warning(
            "World '%s' unsupported_fields rejected: %s",
            sanitize_log_value(w_name),
            sanitize_log_value(exc),
        )
        raise HTTPException(
            status_code=400, detail="World unsupported fields failed validation bounds."
        ) from exc
    canonical_rules = WorldGlobalRules.model_validate(w.get("global_rules") or {})
    now = utc_now_iso()
    import contextlib

    lock_ctx = (
        get_user_media_lock(actor_user.id)
        if (actor_user is not None and eff_images)
        else contextlib.nullcontext()
    )
    with lock_ctx:
        imported_world_media_rows, imported_world_videos = _write_world_media_and_videos(
            repo,
            zf,
            w,
            w_idx,
            actor_user=actor_user,
            eff_images=eff_images,
            prep=prep,
            zip_names=zip_names,
            id_remap=id_remap,
            written_world_files=written_world_files,
            acquire_lock=False,
            now=now,
        )

        conn = repo._connect()
        try:
            conn.execute(
                "INSERT INTO worlds (id, owner_id, name, global_rules_json, unsupported_fields_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    new_world_id,
                    user_id,
                    final_name,
                    canonical_rules.model_dump_json(),
                    json.dumps(world_unsupported),
                    now,
                ),
            )
            valid_imported_media_ids: set[str] = set()
            for m_id, m_type, m_fname, m_label, m_mime, m_bytes, m_sort, m_created in imported_world_media_rows:
                valid_imported_media_ids.add(m_id)
                conn.execute(
                    """
                    INSERT INTO media_assets (
                        id, owner_id, entity_scope, media_type, role, filename, label,
                        mime_type, byte_size, is_public, seed_key, parent_image_id, created_at
                    )
                    VALUES (?, ?, 'world', ?, 'world_scene', ?, ?, ?, ?, 0, NULL, NULL, ?)
                    """,
                    (m_id, user_id, m_type, m_fname, m_label, m_mime, m_bytes, m_created),
                )
                conn.execute(
                    "INSERT INTO world_media_links (world_id, media_id, sort_order, created_at) VALUES (?, ?, ?, ?)",
                    (new_world_id, m_id, m_sort, now),
                )
            for vid_id, vid_fname, vid_mime, vid_label, vid_bytes, vid_dur, vid_w, vid_h, parent_img_id, vid_created in imported_world_videos:
                conn.execute(
                    """
                    INSERT INTO media_assets (
                        id, owner_id, entity_scope, media_type, role, filename, label,
                        mime_type, byte_size, is_public, seed_key, parent_image_id,
                        duration_ms, width, height, created_at
                    )
                    VALUES (?, ?, 'world', 'video', 'linked_video', ?, ?, ?, ?, 0, NULL, ?, ?, ?, ?, ?)
                    """,
                    (vid_id, user_id, vid_fname, vid_label, vid_mime, vid_bytes, parent_img_id, vid_dur, vid_w, vid_h, vid_created),
                )

            for loc in w.get("locations", []):
                old_loc_id = loc.get("id")
                if old_loc_id:
                    id_remap[old_loc_id] = f"loc_{uuid.uuid4().hex[:10]}"

            _insert_world_containers_and_lore(
                repo,
                conn,
                w,
                new_world_id=new_world_id,
                valid_imported_media_ids=valid_imported_media_ids,
                id_remap=id_remap,
                now=now,
            )
            _insert_world_locations_and_lore(
                repo,
                conn,
                w,
                new_world_id=new_world_id,
                valid_imported_media_ids=valid_imported_media_ids,
                id_remap=id_remap,
            )
            _insert_world_lore_props_and_edges(repo, conn, w, new_world_id=new_world_id, id_remap=id_remap)
            conn.commit()
        finally:
            conn.close()
    return new_world_id, final_name


def ingest_worlds(
    repo: CantinaRepository,
    zf: zipfile.ZipFile,
    req: ImportCommitRequest,
    prep: PreparedImportMedia,
    *,
    worlds_data: list[dict[str, Any]],
    user_id: str,
    actor_user: UserProfile | None,
    has_campaigns: bool,
    standalone_campaign_assets: bool,
    campaign_world_ids: set[str],
    eff_images: bool,
    zip_names: set[str],
    id_remap: dict[str, str],
    imported_worlds: list[str],
    campaign_private_world_ids: set[str],
    skipped_entities: list[str],
    errors: list[str],
) -> None:
    """Ingest worlds, map topology, media, props, edges, and lore into the repository."""
    for w_idx, w in enumerate(worlds_data):
        old_world_id = str(w.get("id") or "")
        w_name = str(w.get("name") or "Unnamed World").strip()
        strategy = _resolve_conflict_strategy(req, old_world_id, w_name)

        is_camp_world = has_campaigns and old_world_id in campaign_world_ids
        is_campaign_private_world = False
        if is_camp_world and not standalone_campaign_assets:
            is_campaign_private_world = True
        elif strategy == "skip":
            skipped_entities.append(f"World: {w_name}")
            if is_camp_world:
                is_campaign_private_world = True
            else:
                continue

        written_world_files: list[Path] = []
        try:
            new_world_id, final_name = _ingest_single_world(
                repo,
                zf,
                w,
                w_idx,
                user_id=user_id,
                actor_user=actor_user,
                strategy=strategy,
                is_campaign_private_world=is_campaign_private_world,
                eff_images=eff_images,
                prep=prep,
                zip_names=zip_names,
                id_remap=id_remap,
                written_world_files=written_world_files,
            )
            if is_campaign_private_world:
                campaign_private_world_ids.add(new_world_id)
            else:
                imported_worlds.append(final_name)
        except HTTPException:
            for wf in written_world_files:
                wf.unlink(missing_ok=True)
            raise
        except Exception as exc:
            for wf in written_world_files:
                wf.unlink(missing_ok=True)
            logger.exception(
                "Failed importing world '%s': %s",
                sanitize_log_value(w_name),
                sanitize_log_value(exc),
            )
            errors.append(f"World '{w_name}': failed to import.")
