"""Campaign header, cast, turn tree, improvised spatial, and lore ingestion helpers."""

from __future__ import annotations

import json
import sqlite3
import uuid
import zipfile
from pathlib import Path
from typing import Any

from app.db.repos.character_clone_helpers import insert_character_row_conn
from app.db.repository import CantinaRepository
from app.schemas.auth import UserProfile
from app.schemas.character import (
    CharacterWizardDraft,
    dump_items_json,
    sanitize_character_markup,
)
from app.schemas.routing import TurnRoutingDecision
from app.schemas.world import (
    extract_edge_consistency_fields,
    extract_edge_distance_meters,
    extract_edge_link_fields,
    normalize_lore_category,
    remap_ghost_coords_dict,
)
from app.services.zcc.ingest_media_prep import PreparedImportMedia
from app.services.zcc.ingest_personas_characters import (
    _resolve_imported_campaign_persona_media,
)
from app.services.zcc.campaign_remap_core import (
    _remap_id,
    _remap_link_overrides_json,
    _remap_memory_shards_json,
    _topological_sort_turns,
)
from app.services.zcc.campaign_remap_turns import (
    _remap_cognitions_json,
    _remap_post_turn_json,
    _remap_pre_turn_json,
    _remap_recalled_items_json,
    _remap_whispers_json,
)


def _prepare_campaign_ids(
    repo: CantinaRepository,
    camp: dict[str, Any],
    user_id: str,
    id_remap: dict[str, str],
    existing_camp_names: set[str],
    import_as_standalone: bool,
) -> dict[str, Any]:
    raw_name = str(camp.get("name") or "Imported Campaign").strip() or "Imported Campaign"
    final_name = raw_name
    if final_name.lower() in existing_camp_names:
        final_name = f"{raw_name} (Imported)"
    existing_camp_names.add(final_name.lower())

    old_world_id = str(camp.get("world_id") or "")
    old_char_id = str(camp.get("character_id") or "").strip()
    new_world_id = id_remap.get(old_world_id)
    new_char_id = id_remap.get(old_char_id) if old_char_id else None
    if not new_world_id or (old_char_id and not new_char_id):
        raise ValueError(
            f"Campaign '{raw_name}' is missing required base world or primary character."
        )

    new_camp_id = f"camp_{uuid.uuid4().hex[:10]}"
    old_camp_id = str(camp.get("id") or "")
    if old_camp_id:
        id_remap[old_camp_id] = new_camp_id

    old_persona_id = camp.get("persona_id")
    new_persona_id = (
        id_remap.get(str(old_persona_id))
        if (import_as_standalone and old_persona_id)
        else None
    )
    imported_persona = None
    persona_snapshot_json = camp.get("persona_snapshot_json")
    if new_persona_id:
        imported_persona = repo.get_persona(new_persona_id, owner_id=user_id)
    if new_persona_id and isinstance(persona_snapshot_json, str) and persona_snapshot_json:
        try:
            snap_obj = json.loads(persona_snapshot_json)
        except (TypeError, ValueError):
            snap_obj = None
        if isinstance(snap_obj, dict):
            snap_obj["id"] = new_persona_id
            if imported_persona is not None:
                snap_obj["portrait_url"] = imported_persona.portrait_url
                snap_obj["gallery"] = [g.model_dump() for g in imported_persona.gallery]
            persona_snapshot_json = json.dumps(snap_obj)

    raw_turns = _topological_sort_turns(
        [t for t in (camp.get("turns") or []) if isinstance(t, dict)]
    )
    for t in raw_turns:
        old_tid = str(t.get("id") or "")
        if old_tid:
            id_remap[old_tid] = f"turn_{uuid.uuid4().hex[:10]}"

    spatial_deltas = camp.get("spatial_deltas") or {}
    imp_containers = sorted(
        [c for c in (spatial_deltas.get("containers") or []) if isinstance(c, dict)],
        key=lambda c: int(c.get("depth") or 1),
        reverse=True,
    )
    for cont in imp_containers:
        old_cid = str(cont.get("id") or "")
        if old_cid:
            id_remap[old_cid] = f"cont_{uuid.uuid4().hex[:10]}"

    imp_locations = [
        loc for loc in (spatial_deltas.get("locations") or []) if isinstance(loc, dict)
    ]
    for loc in imp_locations:
        old_lid = str(loc.get("id") or "")
        if old_lid:
            id_remap[old_lid] = f"loc_{uuid.uuid4().hex[:10]}"

    imp_props = [
        p for p in (spatial_deltas.get("location_props") or []) if isinstance(p, dict)
    ]
    for pr in imp_props:
        old_pid = str(pr.get("id") or "")
        if old_pid:
            id_remap[old_pid] = f"prop_{uuid.uuid4().hex[:10]}"

    lore_deltas = camp.get("lore_deltas") or {}
    camp_lore_nodes = [
        ln for ln in (lore_deltas.get("lore_nodes") or []) if isinstance(ln, dict)
    ]
    for ln in camp_lore_nodes:
        old_ln_id = str(ln.get("id") or "")
        if old_ln_id:
            id_remap[old_ln_id] = f"lore_{uuid.uuid4().hex[:10]}"

    raw_chunks = [
        ch for ch in (camp.get("episodic_chunks") or []) if isinstance(ch, dict)
    ]
    for ch in raw_chunks:
        old_ch_id = str(ch.get("id") or "")
        if old_ch_id:
            id_remap[old_ch_id] = f"ep_{uuid.uuid4().hex[:10]}"

    old_active_leaf = camp.get("active_leaf_turn_id")
    new_active_leaf = id_remap.get(str(old_active_leaf)) if old_active_leaf else None
    raw_replay_mode = str(camp.get("pov_replay_mode") or "replay").strip().lower()
    pov_replay_mode = raw_replay_mode if raw_replay_mode in ("cut", "replay") else "replay"
    old_cut_anchor = camp.get("pov_cut_anchor_turn_id")
    new_cut_anchor = id_remap.get(str(old_cut_anchor)) if old_cut_anchor else None

    world_settings_json = camp.get("world_settings_json") or '{"describe_on_first_visit": true}'
    if not isinstance(world_settings_json, str):
        world_settings_json = json.dumps(world_settings_json)

    return {
        "final_name": final_name,
        "new_camp_id": new_camp_id,
        "new_world_id": new_world_id,
        "new_char_id": new_char_id,
        "new_persona_id": new_persona_id,
        "imported_persona": imported_persona,
        "persona_snapshot_json": persona_snapshot_json,
        "new_active_leaf": new_active_leaf,
        "pov_replay_mode": pov_replay_mode,
        "new_cut_anchor": new_cut_anchor,
        "world_settings_json": world_settings_json,
        "raw_turns": raw_turns,
        "spatial_deltas": spatial_deltas,
        "imp_containers": imp_containers,
        "imp_locations": imp_locations,
        "imp_props": imp_props,
        "lore_deltas": lore_deltas,
        "camp_lore_nodes": camp_lore_nodes,
        "raw_chunks": raw_chunks,
    }


def _materialize_imported_campaign_persona_conn(
    conn: sqlite3.Connection,
    *,
    raw_persona_char: dict[str, Any],
    campaign_id: str,
    user_id: str,
    id_remap: dict[str, str],
    now: str,
    imported_persona: Any = None,
    resolved_media: tuple[dict[str, str], list[Any]] | None = None,
) -> tuple[str, dict[str, str], list[Any]]:
    old_id = str(raw_persona_char.get("id") or "").strip()
    new_id = f"char_{uuid.uuid4().hex[:10]}"
    if old_id:
        id_remap[old_id] = new_id
    skip_keys = {
        "id", "world_id", "character_scope", "origin_campaign_id",
        "pending_deletion", "version", "created_at", "seed_update",
    }
    draft_input = {k: v for k, v in raw_persona_char.items() if k not in skip_keys}
    draft_input["default_starting_location_id"] = None
    draft_input["default_routine"] = None
    if resolved_media is not None:
        draft_input["portraits"] = resolved_media[0]
        draft_input["gallery"] = [g.model_dump() for g in resolved_media[1]]
    elif imported_persona is not None:
        if imported_persona.portrait_url:
            draft_input["portraits"] = {"default": imported_persona.portrait_url}
        if imported_persona.gallery:
            draft_input["gallery"] = [g.model_dump() for g in imported_persona.gallery]
    draft = CharacterWizardDraft.model_validate(draft_input)
    insert_character_row_conn(
        conn,
        character_id=new_id, owner_id=user_id, character_scope="campaign_persona",
        origin_campaign_id=campaign_id, world_id=None, default_loc_id=None,
        default_routine_json=None, draft=draft,
        equipped_json=dump_items_json(draft.equipped),
        inventory_json=dump_items_json(draft.inventory),
        clean_tags=list(draft.tags),
        address_aliases_json=json.dumps(draft.address_aliases),
        creator_str=draft.creator, creator_notes_str=draft.creator_notes,
        portraits_json=json.dumps(draft.portraits or {}),
        gallery_json=json.dumps([g.model_dump() for g in draft.gallery]),
        now=str(raw_persona_char.get("created_at") or now),
    )
    return new_id, dict(draft.portraits or {}), list(draft.gallery)


def _sync_imported_persona_snapshot_media(
    raw_snapshot_json: Any,
    portraits: dict[str, str],
    gallery: list[Any],
) -> str | None:
    if not isinstance(raw_snapshot_json, str) or not raw_snapshot_json:
        return raw_snapshot_json
    try:
        snap_obj = json.loads(raw_snapshot_json)
    except (TypeError, ValueError):
        return raw_snapshot_json
    if not isinstance(snap_obj, dict):
        return raw_snapshot_json
    snap_obj["portrait_url"] = portraits.get("default") or next(
        iter(portraits.values()), None
    )
    snap_obj["gallery"] = [g.model_dump() for g in gallery]
    return json.dumps(snap_obj)


def _insert_campaign_header_and_cast(
    conn: sqlite3.Connection,
    camp: dict[str, Any],
    ctx: dict[str, Any],
    user_id: str,
    id_remap: dict[str, str],
    now: str,
    pending_origin_campaign_remaps: dict[str, str] | None = None,
    *,
    repo: CantinaRepository | None = None,
    camp_idx: int = 0,
    zf: zipfile.ZipFile | None = None,
    prep: PreparedImportMedia | None = None,
    eff_images: bool = False,
    actor_user: UserProfile | None = None,
    zip_names: set[str] | None = None,
    written_files: list[Path] | None = None,
    registered_asset_ids: list[str] | None = None,
) -> str | None:
    new_camp_id = ctx["new_camp_id"]
    new_char_id = ctx["new_char_id"]
    old_camp_id = str(camp.get("id") or "")
    old_persona_char_id = str(camp.get("persona_character_id") or "").strip()
    old_active_pov_id = str(camp.get("active_pov_actor_id") or "").strip()

    conn.execute(
        """
        INSERT INTO campaigns (
            id, owner_id, name, world_id, character_id, persona_id,
            persona_character_id, active_pov_actor_id,
            persona_snapshot_json, active_leaf_turn_id, prompt_preset_id,
            world_settings_json, pov_replay_mode, pov_cut_anchor_turn_id, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?, NULL, ?, ?, ?, ?)
        """,
        (
            new_camp_id,
            user_id,
            ctx["final_name"],
            ctx["new_world_id"],
            new_char_id,
            ctx["new_persona_id"],
            ctx["persona_snapshot_json"],
            ctx["new_active_leaf"],
            ctx["world_settings_json"],
            ctx["pov_replay_mode"],
            ctx["new_cut_anchor"],
            str(camp.get("created_at") or now),
        ),
    )
    raw_persona_char = camp.get("campaign_persona_character")
    if isinstance(raw_persona_char, dict):
        resolved_media: tuple[dict[str, str], list[Any]] | None = None
        if repo is not None and zf is not None and written_files is not None and registered_asset_ids is not None:
            resolved_media = _resolve_imported_campaign_persona_media(
                repo, zf, raw_persona_char, camp_idx,
                user_id=user_id, actor_user=actor_user, eff_images=eff_images,
                prep=prep, zip_names=zip_names or set(), written_files=written_files,
                registered_asset_ids=registered_asset_ids,
                imported_persona=ctx.get("imported_persona"),
                conn=conn,
            )
        new_persona_char_id, mat_portraits, mat_gallery = _materialize_imported_campaign_persona_conn(
            conn, raw_persona_char=raw_persona_char, campaign_id=new_camp_id,
            user_id=user_id, id_remap=id_remap, now=now,
            imported_persona=ctx.get("imported_persona"), resolved_media=resolved_media,
        )
        if resolved_media is not None and ctx.get("new_persona_id") is None:
            synced_snap = _sync_imported_persona_snapshot_media(
                ctx.get("persona_snapshot_json"), mat_portraits, mat_gallery
            )
            if synced_snap != ctx.get("persona_snapshot_json"):
                conn.execute(
                    "UPDATE campaigns SET persona_snapshot_json = ? WHERE id = ?",
                    (synced_snap, new_camp_id),
                )
    else:
        new_persona_char_id = id_remap.get(old_persona_char_id) if old_persona_char_id else None

    if pending_origin_campaign_remaps and old_camp_id:
        for remapped_char_id, old_origin_cid in pending_origin_campaign_remaps.items():
            if old_origin_cid == old_camp_id:
                conn.execute(
                    "UPDATE characters SET origin_campaign_id = ? WHERE id = ?",
                    (new_camp_id, remapped_char_id),
                )

    new_active_pov_id = (
        (id_remap.get(old_active_pov_id) if old_active_pov_id else None)
        or new_persona_char_id
    )
    if new_persona_char_id or new_active_pov_id:
        conn.execute(
            "UPDATE campaigns SET persona_character_id = ?, active_pov_actor_id = ? WHERE id = ?",
            (new_persona_char_id, new_active_pov_id, new_camp_id),
        )

    seen_cc: set[str] = set()
    for cc in camp.get("campaign_characters") or []:
        if not isinstance(cc, dict):
            continue
        mapped_cid = id_remap.get(str(cc.get("character_id") or ""))
        if not mapped_cid or mapped_cid in seen_cc or mapped_cid == new_persona_char_id:
            continue
        seen_cc.add(mapped_cid)
        old_joined = cc.get("joined_at_turn_id")
        mapped_joined = id_remap.get(str(old_joined)) if old_joined else None
        old_retired_tid = cc.get("retired_at_turn_id")
        mapped_retired_tid = id_remap.get(str(old_retired_tid)) if old_retired_tid else None
        is_retired_int = 1 if cc.get("is_retired") else 0
        conn.execute(
            """
            INSERT INTO campaign_characters (
                campaign_id, character_id, joined_at_turn_id, is_retired, retired_at_turn_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                new_camp_id,
                mapped_cid,
                mapped_joined,
                is_retired_int,
                mapped_retired_tid,
                str(cc.get("created_at") or now),
            ),
        )
    if new_char_id and new_char_id not in seen_cc:
        conn.execute(
            """
            INSERT INTO campaign_characters (campaign_id, character_id, joined_at_turn_id, created_at)
            VALUES (?, ?, NULL, ?)
            """,
            (new_camp_id, new_char_id, now),
        )

    for mem in camp.get("campaign_character_memories") or []:
        if not isinstance(mem, dict):
            continue
        mapped_cid = id_remap.get(str(mem.get("character_id") or ""))
        if not mapped_cid:
            continue
        shards_json = _remap_memory_shards_json(mem.get("memory_shards_json"), id_remap)
        conn.execute(
            """
            INSERT INTO campaign_character_memories (campaign_id, character_id, memory_shards_json, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (new_camp_id, mapped_cid, shards_json, str(mem.get("updated_at") or now)),
        )
    return new_persona_char_id


def _insert_turn_nodes(
    conn: sqlite3.Connection,
    raw_turns: list[dict[str, Any]],
    new_camp_id: str,
    new_char_id: str | None,
    id_remap: dict[str, str],
    now: str,
    new_persona_char_id: str | None = None,
) -> None:
    for t in raw_turns:
        old_tid = str(t.get("id") or "")
        new_tid = id_remap[old_tid]
        old_parent = t.get("parent_turn_id")
        new_parent = id_remap.get(str(old_parent)) if old_parent else None
        mapped_actor = str(_remap_id(str(t.get("actor_id") or new_char_id or "__narrator__"), id_remap))
        raw_pov = str(t.get("pov_actor_id") or "").strip()
        if not raw_pov:
            mapped_pov = None
        elif raw_pov.lower() in ("player", "user"):
            mapped_pov = new_persona_char_id
        else:
            mapped_pov = id_remap.get(raw_pov)
        recalled_json = _remap_recalled_items_json(t.get("recalled_items_json"), id_remap)
        cognitions_json = _remap_cognitions_json(t.get("cognitions_json"), id_remap)
        whispers_json = _remap_whispers_json(t.get("whispers_json"), id_remap, new_persona_char_id)
        pre_turn_json = _remap_pre_turn_json(t.get("pre_turn_json"), id_remap)
        post_turn_json = _remap_post_turn_json(t.get("post_turn_json"), id_remap)
        imported_routing_json: str | None = None
        raw_imp_routing = t.get("routing_json")
        if raw_imp_routing:
            try:
                parsed_imp_rt = TurnRoutingDecision.model_validate_json(str(raw_imp_routing))
                imported_routing_json = parsed_imp_rt.model_copy(
                    update={
                        "sticky_cooldown_remaining": 0,
                        "classification_scores": [],
                        "classifier_mode": None,
                        "classifier_model": None,
                        "classifier_latency_ms": None,
                        "sticky_preemption_blocked_rule_name": None,
                    }
                ).model_dump_json()
            except Exception:
                imported_routing_json = None
        conn.execute(
            """
            INSERT INTO turn_nodes (
                id, campaign_id, parent_turn_id, depth_index, user_message, actor_id, pov_actor_id,
                raw_prose, original_raw_prose, cognition_json, cognitions_json, whispers_json,
                pre_turn_json, post_turn_json, recalled_items_json, telemetry_json,
                routing_json, is_bookmarked, user_note, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_tid, new_camp_id, new_parent, int(t.get("depth_index") or 0),
                str(t.get("user_message") or ""), mapped_actor, mapped_pov,
                str(t.get("raw_prose") or ""), t.get("original_raw_prose"), str(t.get("cognition_json") or "{}"),
                cognitions_json, whispers_json, pre_turn_json, post_turn_json,
                recalled_json, t.get("telemetry_json"), imported_routing_json,
                1 if t.get("is_bookmarked") else 0, t.get("user_note"),
                str(t.get("created_at") or now),
            ),
        )


def _insert_improvised_containers_and_locations(
    conn: sqlite3.Connection,
    new_world_id: str,
    imp_containers: list[dict[str, Any]],
    imp_locations: list[dict[str, Any]],
    id_remap: dict[str, str],
    now: str,
) -> None:
    for cont in imp_containers:
        new_cont_id = id_remap[str(cont["id"])]
        old_parent_c = cont.get("parent_container_id")
        mapped_parent_c = id_remap.get(str(old_parent_c)) if old_parent_c else None
        old_ct = cont.get("created_at_turn_id")
        mapped_ct = id_remap.get(str(old_ct)) if old_ct else None
        old_img = cont.get("image_media_id")
        mapped_img = id_remap.get(str(old_img)) if old_img else None
        raw_ghost = cont.get("ghost_coords_json")
        if raw_ghost is None:
            raw_ghost = cont.get("ghost_coords") or {}
        ghost_coords_json = json.dumps(remap_ghost_coords_dict(raw_ghost, id_remap))
        conn.execute(
            """
            INSERT INTO location_containers (
                id, world_id, created_at_turn_id, parent_container_id, depth, name,
                description, environmental_tags_json, ui_x, ui_y, ghost_coords_json, icon, image_media_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_cont_id, new_world_id, mapped_ct, mapped_parent_c,
                int(cont.get("depth") or 1), str(cont.get("name") or "Area"),
                str(cont.get("description") or ""), str(cont.get("environmental_tags_json") or "[]"),
                cont.get("ui_x"), cont.get("ui_y"), ghost_coords_json,
                cont.get("icon"), mapped_img, str(cont.get("created_at") or now),
            ),
        )

    for loc in imp_locations:
        new_loc_id = id_remap[str(loc["id"])]
        old_cont_id = loc.get("container_id")
        mapped_cont_id = id_remap.get(str(old_cont_id)) if old_cont_id else None
        old_ct = loc.get("created_at_turn_id")
        mapped_ct = id_remap.get(str(old_ct)) if old_ct else None
        old_sup = loc.get("superseded_at_turn_id")
        mapped_sup = id_remap.get(str(old_sup)) if old_sup else None
        old_img = loc.get("image_media_id")
        mapped_img = id_remap.get(str(old_img)) if old_img else None
        old_anchor = loc.get("anchor_location_id")
        mapped_anchor = (
            id_remap.get(str(old_anchor))
            if old_anchor and str(old_anchor) in id_remap and str(old_anchor) != str(loc["id"])
            else None
        )
        if not mapped_cont_id:
            mapped_anchor = None
        conn.execute(
            """
            INSERT INTO location_nodes (
                id, world_id, created_at_turn_id, superseded_at_turn_id, container_id,
                is_entry_exit, name, summary, description, environmental_tags_json,
                is_starting_location, is_character_starting_location, starting_message, ui_x, ui_y, icon, image_media_id, anchor_location_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_loc_id, new_world_id, mapped_ct, mapped_sup, mapped_cont_id,
                1 if loc.get("is_entry_exit") else 0, str(loc.get("name") or "Location"),
                str(loc.get("summary") or ""), str(loc.get("description") or ""),
                str(loc.get("environmental_tags_json") or "[]"),
                1 if loc.get("is_starting_location") else 0,
                0 if loc.get("is_starting_location") else (1 if loc.get("is_character_starting_location") else 0),
                str(loc.get("starting_message") or ""), loc.get("ui_x"), loc.get("ui_y"),
                loc.get("icon"), mapped_img, mapped_anchor,
            ),
        )


def _insert_improvised_edges_and_props(
    conn: sqlite3.Connection,
    new_world_id: str,
    new_camp_id: str,
    spatial_deltas: dict[str, Any],
    imp_props: list[dict[str, Any]],
    id_remap: dict[str, str],
) -> None:
    for edge in spatial_deltas.get("edges") or []:
        if not isinstance(edge, dict):
            continue
        from_id = id_remap.get(str(edge.get("from_location_id") or ""))
        to_id = id_remap.get(str(edge.get("to_location_id") or ""))
        if not from_id or not to_id:
            continue
        old_edge_id = edge.get("id")
        new_edge_id = f"edge_{uuid.uuid4().hex[:10]}"
        if old_edge_id:
            id_remap[str(old_edge_id)] = new_edge_id
        old_ct = edge.get("created_at_turn_id")
        mapped_ct = id_remap.get(str(old_ct)) if old_ct else None
        old_sup = edge.get("superseded_at_turn_id")
        mapped_sup = id_remap.get(str(old_sup)) if old_sup else None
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
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_edge_id, new_world_id, from_id, to_id,
                str(edge.get("direction_label") or "forward"), edge.get("compass_direction"),
                extract_edge_distance_meters(edge), speed_modifier, travel_mode,
                json.dumps(obstacles), 1 if is_blocked else 0, 1 if is_secret else 0,
                distance_mode, 1 if is_vertical else 0, mapped_ct, mapped_sup,
            ),
        )

    for pr in imp_props:
        mapped_loc_id = id_remap.get(str(pr.get("location_id") or ""))
        if not mapped_loc_id:
            continue
        old_pid = str(pr.get("id") or "")
        new_pid = id_remap.get(old_pid) or f"prop_{uuid.uuid4().hex[:10]}"
        old_lore = pr.get("lore_id")
        mapped_lore = id_remap.get(str(old_lore)) if old_lore else None
        remapped_unlocks_json = _remap_link_overrides_json(
            pr.get("unlocks_links_json") if pr.get("unlocks_links_json") is not None else pr.get("unlocks_links"),
            id_remap,
        )
        conn.execute(
            """
            INSERT INTO location_props (
                id, world_id, location_id, campaign_id, name, note, directives, flags_json, lore_id, is_hidden, sort_order, unlocks_links_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_pid, new_world_id, mapped_loc_id, new_camp_id,
                str(pr.get("name") or "Prop")[:160], str(pr.get("note") or "")[:300],
                sanitize_character_markup(str(pr.get("directives") or ""), single_line=True)[:300],
                str(pr.get("flags_json") or "[]"), mapped_lore,
                1 if pr.get("is_hidden") else 0, int(pr.get("sort_order") or 0),
                remapped_unlocks_json,
            ),
        )


def _insert_spatial_supersedures_and_overrides(
    conn: sqlite3.Connection,
    new_camp_id: str,
    spatial_deltas: dict[str, Any],
    id_remap: dict[str, str],
) -> None:
    for sup_loc in spatial_deltas.get("superseded_base_locations") or []:
        if isinstance(sup_loc, dict):
            mapped_lid = id_remap.get(str(sup_loc.get("id") or ""))
            mapped_sup = id_remap.get(str(sup_loc.get("superseded_at_turn_id") or ""))
            if mapped_lid and mapped_sup:
                conn.execute(
                    "UPDATE location_nodes SET superseded_at_turn_id = ? WHERE id = ?",
                    (mapped_sup, mapped_lid),
                )

    for sup_edge in spatial_deltas.get("superseded_base_edges") or []:
        if isinstance(sup_edge, dict):
            mapped_eid = id_remap.get(str(sup_edge.get("id") or ""))
            mapped_sup = id_remap.get(str(sup_edge.get("superseded_at_turn_id") or ""))
            if mapped_eid and mapped_sup:
                conn.execute(
                    "UPDATE location_edges SET superseded_at_turn_id = ? WHERE id = ?",
                    (mapped_sup, mapped_eid),
                )

    for ov in spatial_deltas.get("overrides") or []:
        if not isinstance(ov, dict):
            continue
        mapped_tid = id_remap.get(str(ov.get("turn_id") or ""))
        mapped_eid = id_remap.get(str(ov.get("entity_id") or ""))
        if not mapped_tid or not mapped_eid:
            continue
        old_pid = ov.get("parent_id")
        mapped_pid = id_remap.get(str(old_pid)) if old_pid else None
        raw_meta_json = ov.get("metadata_override_json")
        if isinstance(raw_meta_json, str) and raw_meta_json:
            try:
                parsed_meta = json.loads(raw_meta_json)
                if isinstance(parsed_meta, dict):
                    changed_meta = False
                    if ov.get("entity_type") == "container" and isinstance(parsed_meta.get("ghost_coords"), dict):
                        parsed_meta["ghost_coords"] = remap_ghost_coords_dict(
                            parsed_meta["ghost_coords"], id_remap
                        )
                        changed_meta = True
                    if ov.get("entity_type") == "location" and "anchor_location_id" in parsed_meta:
                        raw_anc = parsed_meta["anchor_location_id"]
                        parsed_meta["anchor_location_id"] = (
                            id_remap.get(str(raw_anc)) if raw_anc else None
                        )
                        changed_meta = True
                    if changed_meta:
                        raw_meta_json = json.dumps(parsed_meta)
            except Exception:
                pass
        conn.execute(
            """
            INSERT INTO campaign_spatial_overrides (
                turn_id, campaign_id, entity_type, entity_id, parent_id,
                is_entry_exit, ui_x, ui_y, icon, metadata_override_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mapped_tid,
                new_camp_id,
                str(ov.get("entity_type") or "location"),
                mapped_eid,
                mapped_pid,
                ov.get("is_entry_exit"),
                ov.get("ui_x"),
                ov.get("ui_y"),
                ov.get("icon"),
                raw_meta_json,
            ),
        )


def _insert_campaign_lore(
    conn: sqlite3.Connection,
    new_world_id: str,
    new_camp_id: str,
    lore_deltas: dict[str, Any],
    camp_lore_nodes: list[dict[str, Any]],
    id_remap: dict[str, str],
    now: str,
) -> None:
    for ln in camp_lore_nodes:
        new_ln_id = id_remap[str(ln["id"])]
        old_lid = ln.get("location_id")
        old_cid = ln.get("container_id")
        mapped_lid = id_remap.get(str(old_lid)) if old_lid else None
        mapped_cid = id_remap.get(str(old_cid)) if old_cid else None
        if old_lid and not mapped_lid:
            continue
        if old_cid and not mapped_cid:
            continue
        is_scoped = bool(mapped_lid or mapped_cid)
        clean_cat = normalize_lore_category(
            str(ln.get("category") or "rumor"),
            allow_secret=is_scoped,
            allow_artifact=not is_scoped,
            strict=False,
        )
        old_ct = ln.get("created_at_turn_id")
        mapped_ct = id_remap.get(str(old_ct)) if old_ct else None
        old_orig = ln.get("origin_lore_id")
        mapped_orig = str(_remap_id(str(old_orig), id_remap)) if old_orig else None
        camp_is_major = (
            1
            if (clean_cat == "history" and mapped_cid is None and bool(ln.get("is_major_event")))
            else 0
        )
        raw_ev_ts = str(ln.get("event_timestamp") or "").strip()[:64] or None
        camp_ev_ts = raw_ev_ts if clean_cat == "history" else None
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
                new_ln_id, new_world_id, mapped_lid, mapped_cid, new_camp_id,
                mapped_ct, mapped_orig, camp_is_major, camp_ev_ts,
                str(ln.get("title") or "Lore"), clean_cat,
                str(ln.get("content") or "Details"), str(ln.get("entity_tags_json") or '["lore"]'),
            ),
        )

    for tomb in lore_deltas.get("lore_tombstones") or []:
        if isinstance(tomb, dict):
            mapped_tid = id_remap.get(str(tomb.get("turn_id") or ""))
            raw_lore_id = str(tomb.get("lore_id") or "")
            mapped_lore_id = str(_remap_id(raw_lore_id, id_remap)) if raw_lore_id else ""
            if mapped_tid and mapped_lore_id:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO campaign_lore_tombstones (campaign_id, turn_id, lore_id)
                    VALUES (?, ?, ?)
                    """,
                    (new_camp_id, mapped_tid, mapped_lore_id),
                )

    for lo in lore_deltas.get("location_lore_overrides") or []:
        if isinstance(lo, dict):
            mapped_lid = id_remap.get(str(lo.get("location_id") or ""))
            if mapped_lid:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO campaign_location_lore_overrides (campaign_id, location_id, updated_at)
                    VALUES (?, ?, ?)
                    """,
                    (new_camp_id, mapped_lid, str(lo.get("updated_at") or now)),
                )

    for co in lore_deltas.get("container_lore_overrides") or []:
        if isinstance(co, dict):
            mapped_cid = id_remap.get(str(co.get("container_id") or ""))
            if mapped_cid:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO campaign_container_lore_overrides (campaign_id, container_id, updated_at)
                    VALUES (?, ?, ?)
                    """,
                    (new_camp_id, mapped_cid, str(co.get("updated_at") or now)),
                )
