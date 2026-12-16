"""Campaign bundle extraction helpers for .zcc v2 archive export."""

from __future__ import annotations

import base64
import json
import sqlite3
from pathlib import Path
from typing import Any, Literal

from app.db.repository import CantinaRepository
from app.schemas.routing import TurnRoutingDecision
from app.services.zcc.campaign_remap_core import (
    ExtractedCampaignBundle,
    _compute_active_turn_chain,
    _topological_sort_turns,
)
from app.services.zcc.media_and_serialization import _serialize_character_for_zcc


def _extract_turns(
    conn: sqlite3.Connection,
    campaign_id: str,
    active_leaf_turn_id: str | None,
    timeline_scope: Literal["full", "active"],
    strip_bookmark_comments: bool,
) -> tuple[list[dict[str, Any]], set[str]]:
    all_turn_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM turn_nodes WHERE campaign_id = ? ORDER BY depth_index ASC, created_at ASC, id ASC",
            (campaign_id,),
        ).fetchall()
    ]
    if timeline_scope == "active":
        exported_turn_ids = _compute_active_turn_chain(all_turn_rows, active_leaf_turn_id)
        exported_turns = [t for t in all_turn_rows if str(t["id"]) in exported_turn_ids]
    else:
        exported_turns = all_turn_rows
        exported_turn_ids = {str(t["id"]) for t in exported_turns}

    exported_turns = _topological_sort_turns(exported_turns)
    for t in exported_turns:
        if strip_bookmark_comments:
            t["user_note"] = None
        raw_routing = t.get("routing_json")
        if raw_routing:
            try:
                parsed_rt = TurnRoutingDecision.model_validate_json(str(raw_routing))
                sanitized_rt = parsed_rt.model_copy(
                    update={
                        "rule_id": None,
                        "warning": None,
                        "sticky_cooldown_remaining": 0,
                        "classification_scores": [],
                        "classifier_mode": None,
                        "classifier_model": None,
                        "classifier_latency_ms": None,
                        "sticky_preemption_blocked_rule_name": None,
                    }
                )
                t["routing_json"] = sanitized_rt.model_dump_json()
            except Exception:
                t["routing_json"] = None
    return exported_turns, exported_turn_ids


def _extract_characters_and_memories(
    conn: sqlite3.Connection,
    campaign_id: str,
    primary_char_id: str | None,
    exported_turn_ids: set[str],
    timeline_scope: Literal["full", "active"],
    *,
    state_only_char_ids: tuple[str | None, ...] = (),
) -> tuple[list[dict[str, Any]], list[str], set[str], list[dict[str, Any]]]:
    cc_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM campaign_characters WHERE campaign_id = ? ORDER BY created_at ASC",
            (campaign_id,),
        ).fetchall()
    ]
    filtered_cc: list[dict[str, Any]] = []
    included_char_ids: list[str] = []
    for row in cc_rows:
        cid = str(row["character_id"])
        joined_turn = row.get("joined_at_turn_id")
        if (
            timeline_scope == "active"
            and cid != (primary_char_id or "")
            and joined_turn
            and str(joined_turn) not in exported_turn_ids
        ):
            continue
        filtered_cc.append(row)
        if cid not in included_char_ids:
            included_char_ids.append(cid)
    if primary_char_id and primary_char_id not in included_char_ids:
        included_char_ids.insert(0, primary_char_id)

    included_char_set = set(included_char_ids) | {
        cid for cid in state_only_char_ids if cid
    }
    char_mem_rows: list[dict[str, Any]] = []
    for r in conn.execute(
        "SELECT * FROM campaign_character_memories WHERE campaign_id = ?",
        (campaign_id,),
    ).fetchall():
        if str(r["character_id"]) not in included_char_set:
            continue
        row_dict = dict(r)
        try:
            raw_shards = json.loads(row_dict.get("memory_shards_json") or "[]")
        except Exception:
            raw_shards = []
        if isinstance(raw_shards, list):
            filtered_shards: list[Any] = []
            for shard in raw_shards:
                if not isinstance(shard, dict):
                    continue
                anchor = shard.get("anchor_turn_id")
                if anchor and str(anchor) not in exported_turn_ids:
                    continue
                shard_copy = dict(shard)
                sup = shard_copy.get("superseded_at_turn_id")
                if sup and str(sup) not in exported_turn_ids:
                    shard_copy["superseded_at_turn_id"] = None
                sup_list = shard_copy.get("superseded_at_turn_ids")
                if isinstance(sup_list, list):
                    shard_copy["superseded_at_turn_ids"] = [
                        str(tid) for tid in sup_list if str(tid) in exported_turn_ids
                    ]
                filtered_shards.append(shard_copy)
            row_dict["memory_shards_json"] = json.dumps(filtered_shards)
        char_mem_rows.append(row_dict)

    return filtered_cc, included_char_ids, included_char_set, char_mem_rows


def _extract_turn_state_tables(
    conn: sqlite3.Connection,
    campaign_id: str,
    included_char_set: set[str],
    placeholders: str,
    turn_params: tuple[str, ...],
) -> dict[str, Any]:
    world_snapshots = [
        dict(r)
        for r in conn.execute(
            f"SELECT * FROM world_state_snapshots WHERE turn_id IN ({placeholders})",
            turn_params,
        ).fetchall()
    ]
    char_states = [
        dict(r)
        for r in conn.execute(
            f"SELECT * FROM character_states WHERE turn_id IN ({placeholders})",
            turn_params,
        ).fetchall()
        if str(r["character_id"]) in included_char_set
    ]
    persona_turn_states = [
        dict(r)
        for r in conn.execute(
            f"SELECT * FROM persona_turn_states WHERE turn_id IN ({placeholders})",
            turn_params,
        ).fetchall()
    ]
    spatial_overrides = [
        dict(r)
        for r in conn.execute(
            f"SELECT * FROM campaign_spatial_overrides WHERE campaign_id = ? AND turn_id IN ({placeholders})",
            (campaign_id, *turn_params),
        ).fetchall()
    ]
    episodic_chunks = [
        dict(r)
        for r in conn.execute(
            f"""
            SELECT * FROM episodic_chunks
            WHERE campaign_id = ? AND leaf_turn_id IN ({placeholders})
            ORDER BY start_turn_depth ASC, created_at ASC
            """,
            (campaign_id, *turn_params),
        ).fetchall()
    ]
    campaign_chapters = [
        dict(r)
        for r in conn.execute(
            f"""
            SELECT * FROM campaign_chapters
            WHERE campaign_id = ?
              AND start_turn_id IN ({placeholders})
              AND end_turn_id IN ({placeholders})
            ORDER BY created_at ASC, rowid ASC
            """,
            (campaign_id, *turn_params, *turn_params),
        ).fetchall()
    ]
    try:
        appointment_history = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT * FROM campaign_appointment_history
                WHERE campaign_id = ? AND created_at_turn_id IN ({placeholders})
                ORDER BY created_at ASC, rowid ASC
                """,
                (campaign_id, *turn_params),
            ).fetchall()
        ]
    except Exception:
        appointment_history = []
    try:
        turn_pov_views = [
            dict(r)
            for r in conn.execute(
                f"SELECT * FROM turn_pov_views WHERE turn_id IN ({placeholders})",
                turn_params,
            ).fetchall()
            if str(r["viewer_actor_id"]) in included_char_set
        ]
    except Exception:
        turn_pov_views = []
    return {
        "world_snapshots": world_snapshots,
        "char_states": char_states,
        "persona_turn_states": persona_turn_states,
        "spatial_overrides": spatial_overrides,
        "episodic_chunks": episodic_chunks,
        "campaign_chapters": campaign_chapters,
        "appointment_history": appointment_history,
        "turn_pov_views": turn_pov_views,
    }


def _extract_improvised_spatial(
    conn: sqlite3.Connection,
    campaign_id: str,
    world_id: str,
    exported_turn_ids: set[str],
    placeholders: str,
    turn_params: tuple[str, ...],
) -> dict[str, Any]:
    imp_containers = [
        dict(r)
        for r in conn.execute(
            f"""
            SELECT * FROM location_containers
            WHERE world_id = ? AND created_at_turn_id IN ({placeholders})
            ORDER BY depth DESC, id ASC
            """,
            (world_id, *turn_params),
        ).fetchall()
    ]
    imp_locations = [
        dict(r)
        for r in conn.execute(
            f"""
            SELECT * FROM location_nodes
            WHERE world_id = ? AND created_at_turn_id IN ({placeholders})
            """,
            (world_id, *turn_params),
        ).fetchall()
    ]
    for loc in imp_locations:
        sup = loc.get("superseded_at_turn_id")
        if sup and str(sup) not in exported_turn_ids:
            loc["superseded_at_turn_id"] = None

    imp_edges = [
        dict(r)
        for r in conn.execute(
            f"""
            SELECT * FROM location_edges
            WHERE world_id = ? AND created_at_turn_id IN ({placeholders})
            """,
            (world_id, *turn_params),
        ).fetchall()
    ]
    for edge in imp_edges:
        sup = edge.get("superseded_at_turn_id")
        if sup and str(sup) not in exported_turn_ids:
            edge["superseded_at_turn_id"] = None

    try:
        camp_props = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM location_props WHERE campaign_id = ? ORDER BY sort_order ASC, rowid ASC",
                (campaign_id,),
            ).fetchall()
        ]
    except Exception:
        camp_props = []

    superseded_base_locations = [
        {"id": r["id"], "superseded_at_turn_id": r["superseded_at_turn_id"]}
        for r in conn.execute(
            f"""
            SELECT id, superseded_at_turn_id FROM location_nodes
            WHERE world_id = ? AND created_at_turn_id IS NULL
              AND superseded_at_turn_id IN ({placeholders})
            """,
            (world_id, *turn_params),
        ).fetchall()
    ]
    superseded_base_edges = [
        {"id": r["id"], "superseded_at_turn_id": r["superseded_at_turn_id"]}
        for r in conn.execute(
            f"""
            SELECT id, superseded_at_turn_id FROM location_edges
            WHERE world_id = ? AND created_at_turn_id IS NULL
              AND superseded_at_turn_id IN ({placeholders})
            """,
            (world_id, *turn_params),
        ).fetchall()
    ]
    return {
        "imp_containers": imp_containers,
        "imp_locations": imp_locations,
        "imp_edges": imp_edges,
        "camp_props": camp_props,
        "superseded_base_locations": superseded_base_locations,
        "superseded_base_edges": superseded_base_edges,
    }


def _extract_turn_scoped_states_and_spatial(
    conn: sqlite3.Connection,
    campaign_id: str,
    world_id: str,
    included_char_set: set[str],
    exported_turn_ids: set[str],
) -> dict[str, Any]:
    if not exported_turn_ids:
        return {
            "world_snapshots": [],
            "char_states": [],
            "persona_turn_states": [],
            "spatial_overrides": [],
            "episodic_chunks": [],
            "campaign_chapters": [],
            "appointment_history": [],
            "imp_containers": [],
            "imp_locations": [],
            "imp_edges": [],
            "camp_props": [],
            "superseded_base_locations": [],
            "superseded_base_edges": [],
        }

    placeholders = ",".join("?" for _ in exported_turn_ids)
    turn_params = tuple(exported_turn_ids)
    state_part = _extract_turn_state_tables(
        conn, campaign_id, included_char_set, placeholders, turn_params
    )
    spatial_part = _extract_improvised_spatial(
        conn, campaign_id, world_id, exported_turn_ids, placeholders, turn_params
    )
    return {**state_part, **spatial_part}


def _extract_lore_and_vectors(
    conn: sqlite3.Connection,
    campaign_id: str,
    exported_turn_ids: set[str],
    timeline_scope: Literal["full", "active"],
    include_gm_chat: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    raw_campaign_lore = conn.execute(
        "SELECT * FROM lore_nodes WHERE campaign_id = ?",
        (campaign_id,),
    ).fetchall()
    campaign_lore_nodes = [
        dict(r)
        for r in raw_campaign_lore
        if not (
            "created_at_turn_id" in r.keys()
            and r["created_at_turn_id"]
            and str(r["created_at_turn_id"]) not in exported_turn_ids
        )
    ]
    try:
        if exported_turn_ids:
            placeholders = ",".join("?" for _ in exported_turn_ids)
            lore_tombstones = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM campaign_lore_tombstones WHERE campaign_id = ? AND turn_id IN ({placeholders})",
                    (campaign_id, *exported_turn_ids),
                ).fetchall()
            ]
        else:
            lore_tombstones = []
    except Exception:
        lore_tombstones = []

    loc_lore_overrides = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM campaign_location_lore_overrides WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchall()
    ]
    cont_lore_overrides = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM campaign_container_lore_overrides WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchall()
    ]

    raw_vectors = conn.execute(
        "SELECT * FROM vector_entries WHERE campaign_id = ?",
        (campaign_id,),
    ).fetchall()
    exported_vectors: list[dict[str, Any]] = []
    for vr in raw_vectors:
        if vr["source_type"] == "turn_verbatim":
            continue
        anchor = vr["anchor_turn_id"]
        if anchor and str(anchor) not in exported_turn_ids:
            continue
        sup = vr["superseded_at_turn_id"]
        if sup and str(sup) not in exported_turn_ids:
            sup = None
        raw_sup_ids_json = (
            vr["superseded_at_turn_ids_json"] if "superseded_at_turn_ids_json" in vr.keys() else None
        )
        sup_ids_filtered: list[str] = []
        if raw_sup_ids_json:
            try:
                parsed_sup = json.loads(raw_sup_ids_json)
                if isinstance(parsed_sup, list):
                    sup_ids_filtered = [
                        str(tid) for tid in parsed_sup if str(tid) in exported_turn_ids
                    ]
            except Exception:
                sup_ids_filtered = []
        blob = vr["embedding_blob"]
        blob_b64 = (
            base64.b64encode(bytes(blob)).decode("ascii")
            if blob is not None and len(blob) > 0
            else None
        )
        exported_vectors.append(
            {
                "id": vr["id"],
                "source_type": vr["source_type"],
                "world_id": vr["world_id"],
                "location_id": vr["location_id"],
                "container_id": vr["container_id"],
                "character_id": vr["character_id"],
                "anchor_turn_id": anchor,
                "superseded_at_turn_id": sup,
                "superseded_at_turn_ids_json": json.dumps(sup_ids_filtered) if sup_ids_filtered else None,
                "title": vr["title"],
                "content": vr["content"],
                "keywords_json": vr["keywords_json"],
                "embedding_blob_b64": blob_b64,
                "embedding_fingerprint": vr["embedding_fingerprint"],
                "emotional_weight": vr["emotional_weight"] if "emotional_weight" in vr.keys() else None,
            }
        )

    gm_chat_messages: list[dict[str, Any]] = []
    if include_gm_chat:
        raw_gm = conn.execute(
            """
            SELECT id, campaign_id, anchor_turn_id, role, content, mentions_json, sources_json, proposals_json, movement_proposals_json, chapter_proposals_json, spatial_access_proposals_json, character_proposals_json, created_at
            FROM gm_chat_messages
            WHERE campaign_id = ?
            ORDER BY created_at ASC, rowid ASC
            """,
            (campaign_id,),
        ).fetchall()
        for gr in raw_gm:
            anchor = gr["anchor_turn_id"]
            if timeline_scope == "active" and anchor and str(anchor) not in exported_turn_ids:
                continue
            gm_chat_messages.append(dict(gr))

    lore_deltas = {
        "lore_nodes": campaign_lore_nodes,
        "lore_tombstones": lore_tombstones,
        "location_lore_overrides": loc_lore_overrides,
        "container_lore_overrides": cont_lore_overrides,
    }
    return lore_deltas, exported_vectors, gm_chat_messages


def extract_campaign_export_bundle(
    repo: CantinaRepository,
    campaign_id: str,
    owner_id: str,
    *,
    timeline_scope: Literal["full", "active"] = "full",
    strip_bookmark_comments: bool = False,
    include_gm_chat: bool = False,
    include_videos: bool = False,
    selected_video_ids: list[str] | set[str] | None = None,
) -> ExtractedCampaignBundle:
    """Extract a running campaign and all branch-consistent runtime tables for .zcc v2 export."""
    campaign = repo.get_campaign(campaign_id, owner_id=owner_id)
    video_filter = set(selected_video_ids) if selected_video_ids is not None else None
    persona_media_sources: dict[str, Path] = {}

    conn = repo._connect()
    try:
        camp_row = conn.execute(
            "SELECT * FROM campaigns WHERE id = ? AND owner_id = ?",
            (campaign_id, owner_id),
        ).fetchone()
        if not camp_row:
            raise KeyError(f"Campaign '{campaign_id}' not found")

        exported_turns, exported_turn_ids = _extract_turns(
            conn, campaign_id, camp_row["active_leaf_turn_id"], timeline_scope, strip_bookmark_comments
        )
        camp_keys = camp_row.keys()
        primary_char_id = str(camp_row["character_id"]) if camp_row["character_id"] else None
        persona_char_id = (
            str(camp_row["persona_character_id"])
            if "persona_character_id" in camp_keys and camp_row["persona_character_id"]
            else None
        )
        active_pov_actor_id = (
            str(camp_row["active_pov_actor_id"])
            if "active_pov_actor_id" in camp_keys and camp_row["active_pov_actor_id"]
            else None
        )
        turn_pov_ids = tuple(
            str(t["pov_actor_id"])
            for t in exported_turns
            if t.get("pov_actor_id")
        )
        filtered_cc, included_char_ids, included_char_set, char_mem_rows = _extract_characters_and_memories(
            conn,
            campaign_id,
            primary_char_id,
            exported_turn_ids,
            timeline_scope,
            state_only_char_ids=(persona_char_id, active_pov_actor_id, *turn_pov_ids),
        )
        persona_char_dump: dict[str, Any] | None = None
        if persona_char_id:
            try:
                persona_char_rec = repo.get_character(
                    persona_char_id, campaign_id=campaign_id, owner_id=owner_id
                )
                persona_char_dump = _serialize_character_for_zcc(
                    repo,
                    persona_char_rec,
                    exported_world_ids={str(camp_row["world_id"])},
                    media_sources=persona_media_sources,
                    include_videos=include_videos,
                    video_filter=video_filter,
                    owner_id=owner_id,
                )
            except KeyError:
                persona_char_dump = None
        scoped = _extract_turn_scoped_states_and_spatial(
            conn, campaign_id, str(camp_row["world_id"]), included_char_set, exported_turn_ids
        )
        lore_deltas, exported_vectors, gm_chat_messages = _extract_lore_and_vectors(
            conn, campaign_id, exported_turn_ids, timeline_scope, include_gm_chat
        )
    finally:
        conn.close()

    persona_id = str(camp_row["persona_id"]) if camp_row["persona_id"] else None
    if persona_id:
        try:
            if not repo.get_persona(persona_id, owner_id=owner_id):
                persona_id = None
        except Exception:
            persona_id = None

    campaign_payload: dict[str, Any] = {
        "id": str(camp_row["id"]),
        "name": str(camp_row["name"]),
        "world_id": str(camp_row["world_id"]),
        "world_name": campaign.world_name,
        "character_id": primary_char_id,
        "character_name": campaign.character_name,
        "persona_id": persona_id,
        "persona_character_id": persona_char_id,
        "active_pov_actor_id": active_pov_actor_id,
        "campaign_persona_character": persona_char_dump,
        "persona_snapshot_json": camp_row["persona_snapshot_json"],
        "active_leaf_turn_id": camp_row["active_leaf_turn_id"],
        "pov_replay_mode": (
            str(camp_row["pov_replay_mode"])
            if "pov_replay_mode" in camp_row.keys() and camp_row["pov_replay_mode"]
            else "replay"
        ),
        "pov_cut_anchor_turn_id": (
            str(camp_row["pov_cut_anchor_turn_id"])
            if "pov_cut_anchor_turn_id" in camp_row.keys() and camp_row["pov_cut_anchor_turn_id"]
            else None
        ),
        "world_settings_json": camp_row["world_settings_json"],
        "created_at": camp_row["created_at"],
        "timeline_scope": timeline_scope,
        "strip_bookmark_comments": strip_bookmark_comments,
        "campaign_characters": filtered_cc,
        "campaign_character_memories": char_mem_rows,
        "turns": exported_turns,
        "world_state_snapshots": scoped["world_snapshots"],
        "character_states": scoped["char_states"],
        "persona_turn_states": scoped["persona_turn_states"],
        "spatial_deltas": {
            "containers": scoped["imp_containers"],
            "locations": scoped["imp_locations"],
            "edges": scoped["imp_edges"],
            "location_props": scoped["camp_props"],
            "overrides": scoped["spatial_overrides"],
            "superseded_base_locations": scoped["superseded_base_locations"],
            "superseded_base_edges": scoped["superseded_base_edges"],
        },
        "lore_deltas": lore_deltas,
        "episodic_chunks": scoped["episodic_chunks"],
        "campaign_chapters": scoped["campaign_chapters"],
        "campaign_appointment_history": scoped["appointment_history"],
        "turn_pov_views": scoped.get("turn_pov_views") or [],
        "vector_entries": exported_vectors,
        "gm_chat_messages": gm_chat_messages,
    }

    return ExtractedCampaignBundle(
        campaign_payload=campaign_payload,
        world_id=str(camp_row["world_id"]),
        character_ids=included_char_ids,
        persona_id=persona_id,
        media_sources=persona_media_sources,
    )
