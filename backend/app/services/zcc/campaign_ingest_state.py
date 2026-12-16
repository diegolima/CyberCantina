"""Campaign runtime snapshot, state, vector, and atomic orchestrator for .zcc import."""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
import zipfile
from pathlib import Path
from typing import Any

import numpy as np

from app.db.repository import CantinaRepository, utc_now_iso
from app.db.turn_verbatim import collect_missing_turn_verbatim_rows
from app.db.vector_math import (
    combine_entry_text,
    current_embedding_fingerprint,
    embed_texts_with_fingerprint_sync,
)
from app.schemas.auth import UserProfile
from app.schemas.physical import normalize_physical_stance, sanitize_physical_context
from app.schemas.pov import (
    POV_REWRITE_PROMPT_VERSION,
    TurnWitnessMode,
    compute_pov_view_source_hash,
)
from app.security.log_sanitize import sanitize_log_value
from app.services.zcc.ingest_media_prep import PreparedImportMedia
from app.services.zcc.campaign_ingest_structure import (
    _insert_campaign_header_and_cast,
    _insert_campaign_lore,
    _insert_improvised_containers_and_locations,
    _insert_improvised_edges_and_props,
    _insert_spatial_supersedures_and_overrides,
    _insert_turn_nodes,
    _prepare_campaign_ids,
)
from app.services.zcc.campaign_remap_core import (
    _remap_actor_disclosure_provenance_json,
    _remap_actor_disclosures_json,
    _remap_appointment_json_str,
    _remap_attendance_keys_json,
    _remap_dict_keys_json,
    _remap_discovered_state_json,
    _remap_edge_block_overrides_json,
    _remap_id,
    _remap_id_list_json,
    _remap_items_json,
    _remap_join_meta_json,
    _remap_link_overrides_json,
    _remap_link_overrides_list,
    _remap_movement_plan_json,
    _remap_parties_json,
    _resolve_embedding_blob,
)
from app.services.zcc.campaign_remap_turns import (
    _remap_affective_state_json,
    _remap_gm_chapter_proposals_json,
    _remap_gm_character_proposals_json,
    _remap_gm_movement_proposals_json,
    _remap_gm_proposals_json,
    _remap_gm_refs_json,
    _remap_gm_spatial_access_proposals_json,
)

logger = logging.getLogger("cybercantina.import_export.campaign")


def _insert_world_state_snapshots(
    conn: sqlite3.Connection,
    camp: dict[str, Any],
    id_remap: dict[str, str],
) -> None:
    for snap in camp.get("world_state_snapshots") or []:
        if not isinstance(snap, dict):
            continue
        mapped_tid = id_remap.get(str(snap.get("turn_id") or ""))
        mapped_loc = id_remap.get(str(snap.get("active_location_id") or ""))
        if not mapped_tid or not mapped_loc:
            continue
        remapped_spawned_props: list[dict[str, Any]] = []
        try:
            raw_sp_list = json.loads(snap.get("spawned_props_json") or "[]")
            if isinstance(raw_sp_list, list):
                for sp in raw_sp_list:
                    if not isinstance(sp, dict):
                        continue
                    sp_copy = dict(sp)
                    old_sp_id = str(sp_copy.get("id") or "")
                    if old_sp_id:
                        if old_sp_id not in id_remap:
                            id_remap[old_sp_id] = f"prop_{uuid.uuid4().hex[:10]}"
                        sp_copy["id"] = id_remap[old_sp_id]
                    sp_copy["location_id"] = _remap_id(sp_copy.get("location_id"), id_remap)
                    if sp_copy.get("lore_id"):
                        sp_copy["lore_id"] = id_remap.get(str(sp_copy["lore_id"]))
                    if isinstance(sp_copy.get("unlocks_links"), list):
                        sp_copy["unlocks_links"] = _remap_link_overrides_list(
                            sp_copy.get("unlocks_links"), id_remap
                        )
                    remapped_spawned_props.append(sp_copy)
        except Exception:
            remapped_spawned_props = []

        remapped_search_depths: dict[str, int] = {}
        try:
            raw_sd_map = json.loads(snap.get("location_search_last_turn_depth_json") or "{}")
            if isinstance(raw_sd_map, dict):
                for k, v in raw_sd_map.items():
                    remapped_search_depths[str(_remap_id(str(k), id_remap))] = int(v)
        except Exception:
            remapped_search_depths = {}

        conn.execute(
            """
            INSERT INTO world_state_snapshots (
                turn_id, world_timestamp, active_location_id, scene_flags_json,
                campaign_elapsed_minutes, visited_location_ids_json,
                visited_container_ids_json, revealed_lore_ids_json,
                revealed_edge_ids_json, revealed_prop_ids_json,
                claimed_prop_ids_json, spawned_props_json,
                location_search_last_turn_depth_json, auto_spawned_prop_location_ids_json,
                parties_json, met_character_ids_json, edge_block_overrides_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mapped_tid,
                str(snap.get("world_timestamp") or ""),
                mapped_loc,
                str(snap.get("scene_flags_json") or "[]"),
                int(snap.get("campaign_elapsed_minutes") or 0),
                _remap_id_list_json(snap.get("visited_location_ids_json"), id_remap),
                _remap_id_list_json(snap.get("visited_container_ids_json"), id_remap),
                _remap_id_list_json(snap.get("revealed_lore_ids_json") or "[]", id_remap),
                _remap_id_list_json(snap.get("revealed_edge_ids_json") or "[]", id_remap),
                _remap_id_list_json(snap.get("revealed_prop_ids_json") or "[]", id_remap),
                _remap_id_list_json(snap.get("claimed_prop_ids_json") or "[]", id_remap),
                json.dumps(remapped_spawned_props),
                json.dumps(remapped_search_depths),
                _remap_id_list_json(snap.get("auto_spawned_prop_location_ids_json") or "[]", id_remap),
                _remap_parties_json(snap.get("parties_json"), id_remap),
                _remap_id_list_json(snap.get("met_character_ids_json") or "[]", id_remap),
                _remap_edge_block_overrides_json(snap.get("edge_block_overrides_json"), id_remap),
            ),
        )


def _insert_character_and_persona_states(
    conn: sqlite3.Connection,
    repo: CantinaRepository,
    new_camp_id: str,
    camp: dict[str, Any],
    id_remap: dict[str, str],
) -> None:
    for cs in camp.get("character_states") or []:
        if not isinstance(cs, dict):
            continue
        mapped_tid = id_remap.get(str(cs.get("turn_id") or ""))
        mapped_cid = id_remap.get(str(cs.get("character_id") or ""))
        mapped_loc = id_remap.get(str(cs.get("current_location_id") or ""))
        if not mapped_tid or not mapped_cid or not mapped_loc:
            continue
        raw_stance = str(cs.get("autonomy_stance") or "autonomous").strip().lower()
        stance = raw_stance if raw_stance in ("autonomous", "cautious") else "autonomous"
        raw_handover_tid = str(cs.get("handover_seeded_at_turn_id") or "").strip()
        mapped_handover_tid = id_remap.get(raw_handover_tid) if raw_handover_tid else None
        raw_paused_from = str(cs.get("paused_transit_from_location_id") or "").strip()
        mapped_paused_from = id_remap.get(raw_paused_from) if raw_paused_from else None
        conn.execute(
            """
            INSERT INTO character_states (
                turn_id, character_id, current_location_id, mood_label,
                valence, arousal, active_want, active_plan,
                relationship_notes_json, equipped_json, inventory_json,
                unlocked_persona_keys_json, persona_knowledge_provenance_json,
                affective_state_json, physical_stance, physical_context,
                arc_objective_json, movement_plan_json, join_meta_json,
                bypass_blocked_links_json, discovered_state_json,
                actor_disclosures_json, actor_disclosure_provenance_json,
                autonomy_stance, handover_seeded_at_turn_id, paused_transit_from_location_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mapped_tid,
                mapped_cid,
                mapped_loc,
                str(cs.get("mood_label") or "Neutral"),
                float(cs.get("valence") or 0.0),
                float(cs.get("arousal") or 0.4),
                str(cs.get("active_want") or ""),
                str(cs.get("active_plan") or ""),
                _remap_dict_keys_json(cs.get("relationship_notes_json"), id_remap),
                _remap_items_json(cs.get("equipped_json"), id_remap),
                _remap_items_json(cs.get("inventory_json"), id_remap),
                str(cs.get("unlocked_persona_keys_json") or "[]"),
                str(cs.get("persona_knowledge_provenance_json") or "{}"),
                _remap_affective_state_json(cs.get("affective_state_json"), id_remap),
                normalize_physical_stance(cs.get("physical_stance")),
                sanitize_physical_context(cs.get("physical_context")),
                cs.get("arc_objective_json"),
                _remap_movement_plan_json(cs.get("movement_plan_json"), id_remap),
                _remap_join_meta_json(cs.get("join_meta_json"), id_remap),
                _remap_link_overrides_json(cs.get("bypass_blocked_links_json"), id_remap),
                _remap_discovered_state_json(cs.get("discovered_state_json"), id_remap),
                _remap_actor_disclosures_json(cs.get("actor_disclosures_json"), id_remap),
                _remap_actor_disclosure_provenance_json(
                    cs.get("actor_disclosure_provenance_json"), id_remap
                ),
                stance,
                mapped_handover_tid,
                mapped_paused_from,
            ),
        )

    for pts in camp.get("persona_turn_states") or []:
        if not isinstance(pts, dict):
            continue
        mapped_tid = id_remap.get(str(pts.get("turn_id") or ""))
        if not mapped_tid:
            continue
        conn.execute(
            """
            INSERT INTO persona_turn_states (
                turn_id, equipped_json, inventory_json, physical_stance, physical_context,
                player_bypass_blocked_links_json
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                mapped_tid,
                _remap_items_json(pts.get("equipped_json"), id_remap),
                _remap_items_json(pts.get("inventory_json"), id_remap),
                normalize_physical_stance(pts.get("physical_stance")),
                sanitize_physical_context(pts.get("physical_context")),
                _remap_link_overrides_json(pts.get("player_bypass_blocked_links_json"), id_remap),
            ),
        )
    _insert_turn_pov_views(conn, repo, new_camp_id, camp, id_remap)


def _insert_turn_pov_views(
    conn: sqlite3.Connection,
    repo: CantinaRepository,
    new_camp_id: str,
    camp: dict[str, Any],
    id_remap: dict[str, str],
) -> None:
    raw_pov_views = [pv for pv in (camp.get("turn_pov_views") or []) if isinstance(pv, dict)]
    if not raw_pov_views:
        return

    turn_rows = conn.execute(
        """
        SELECT t.*,
               ws.world_timestamp, ws.active_location_id, ws.scene_flags_json,
               ws.campaign_elapsed_minutes, ws.visited_location_ids_json,
               ws.visited_container_ids_json, ws.revealed_lore_ids_json,
               ws.revealed_edge_ids_json, ws.edge_block_overrides_json,
               ws.revealed_prop_ids_json, ws.claimed_prop_ids_json,
               ws.spawned_props_json, ws.location_search_last_turn_depth_json,
               ws.auto_spawned_prop_location_ids_json, ws.parties_json,
               ws.met_character_ids_json
        FROM turn_nodes t
        JOIN world_state_snapshots ws ON ws.turn_id = t.id
        WHERE t.campaign_id = ?
        ORDER BY t.depth_index ASC, t.created_at ASC, t.rowid ASC
        """,
        (new_camp_id,),
    ).fetchall()
    hydrated_turns = [repo._row_to_turn_node(r) for r in turn_rows]
    repo._populate_turn_character_states(conn, hydrated_turns)
    turns_by_id = {t.id: t for t in hydrated_turns}

    for pv in raw_pov_views:
        mapped_tid = id_remap.get(str(pv.get("turn_id") or ""))
        mapped_viewer = id_remap.get(str(pv.get("viewer_actor_id") or ""))
        raw_mode = str(pv.get("witness_mode") or "").strip()
        if (
            not mapped_tid
            or not mapped_viewer
            or raw_mode not in ("native", "witnessed", "unwitnessed")
        ):
            continue
        witness_mode: TurnWitnessMode = raw_mode  # type: ignore[assignment]
        eff_prose = None if witness_mode == "unwitnessed" else pv.get("pov_prose")
        prompt_ver = int(pv.get("prompt_version") or POV_REWRITE_PROMPT_VERSION)
        turn_obj = turns_by_id.get(mapped_tid)
        if turn_obj is not None:
            ancestors = []
            seen_anc: set[str] = {turn_obj.id}
            curr_pid = turn_obj.parent_turn_id
            while curr_pid and curr_pid not in seen_anc:
                seen_anc.add(curr_pid)
                anc = turns_by_id.get(curr_pid)
                if anc is None:
                    break
                ancestors.append(anc)
                curr_pid = anc.parent_turn_id
            ancestors.reverse()
            recomputed_hash = compute_pov_view_source_hash(
                turn_obj,
                mapped_viewer,
                witness_mode=witness_mode,
                ancestor_turns=ancestors,
                prompt_version=prompt_ver,
            )
        else:
            recomputed_hash = str(pv.get("source_hash") or "")
        conn.execute(
            """
            INSERT OR IGNORE INTO turn_pov_views (
                turn_id, viewer_actor_id, witness_mode, pov_prose, pov_action_summary,
                source_hash, prompt_version, model_name, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mapped_tid,
                mapped_viewer,
                witness_mode,
                eff_prose,
                pv.get("pov_action_summary"),
                recomputed_hash,
                prompt_ver,
                pv.get("model_name"),
                str(pv.get("created_at") or utc_now_iso()),
            ),
        )


def _insert_episodic_and_chapters(
    conn: sqlite3.Connection,
    new_camp_id: str,
    camp: dict[str, Any],
    raw_chunks: list[dict[str, Any]],
    id_remap: dict[str, str],
    now: str,
) -> None:
    for ch in raw_chunks:
        new_ch_id = id_remap[str(ch["id"])]
        mapped_leaf = id_remap.get(str(ch.get("leaf_turn_id") or ""))
        if not mapped_leaf:
            continue
        conn.execute(
            """
            INSERT INTO episodic_chunks (
                id, campaign_id, start_turn_depth, end_turn_depth, leaf_turn_id,
                title, synopsis_text, summary_text, keywords_json,
                witness_character_ids_json, salience_score, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_ch_id,
                new_camp_id,
                int(ch.get("start_turn_depth") or 0),
                int(ch.get("end_turn_depth") or 0),
                mapped_leaf,
                str(ch.get("title") or ""),
                str(ch.get("synopsis_text") or ""),
                str(ch.get("summary_text") or ""),
                str(ch.get("keywords_json") or "[]"),
                _remap_id_list_json(ch.get("witness_character_ids_json"), id_remap),
                int(ch.get("salience_score") or 5),
                str(ch.get("created_at") or now),
            ),
        )

    for chap in camp.get("campaign_chapters") or []:
        if not isinstance(chap, dict):
            continue
        mapped_start = id_remap.get(str(chap.get("start_turn_id") or ""))
        mapped_end = id_remap.get(str(chap.get("end_turn_id") or ""))
        if not mapped_start or not mapped_end:
            continue
        raw_status = str(chap.get("status") or "draft")
        chap_status = (
            "draft"
            if raw_status == "generating"
            else (raw_status if raw_status in ("draft", "ready", "error") else "draft")
        )
        raw_pov = str(chap.get("pov_mode") or "third_person")
        chap_pov = raw_pov if raw_pov in ("third_person", "first_person", "second_person") else "third_person"
        raw_len = str(chap.get("length_preset") or "standard")
        chap_len = raw_len if raw_len in ("concise", "standard", "detailed") else "standard"
        old_chap_id = str(chap.get("id") or "")
        new_chap_id = f"chap_{uuid.uuid4().hex[:12]}"
        if old_chap_id:
            id_remap[old_chap_id] = new_chap_id
        conn.execute(
            """
            INSERT INTO campaign_chapters (
                id, campaign_id, start_turn_id, end_turn_id, title, summary,
                novel_prose, status, error_message, user_edited, pov_mode,
                length_preset, steering_note, prose_model_name, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_chap_id,
                new_camp_id,
                mapped_start,
                mapped_end,
                str(chap.get("title") or ""),
                str(chap.get("summary") or ""),
                str(chap.get("novel_prose") or ""),
                chap_status,
                chap.get("error_message"),
                1 if chap.get("user_edited") else 0,
                chap_pov,
                chap_len,
                str(chap.get("steering_note") or ""),
                chap.get("prose_model_name"),
                str(chap.get("created_at") or now),
                str(chap.get("updated_at") or now),
            ),
        )


def _insert_appointment_history(
    conn: sqlite3.Connection,
    new_camp_id: str,
    camp: dict[str, Any],
    id_remap: dict[str, str],
    now: str,
) -> None:
    for row in camp.get("campaign_appointment_history") or []:
        if not isinstance(row, dict):
            continue
        mapped_tid = id_remap.get(str(row.get("created_at_turn_id") or ""))
        if not mapped_tid:
            continue
        raw_uk = str(row.get("unit_kind") or "solo")
        u_kind = raw_uk if raw_uk in ("solo", "party") else "solo"
        raw_uid = str(row.get("unit_id") or "")
        u_id = _remap_id(raw_uid, id_remap) if u_kind == "solo" else raw_uid
        raw_out = str(row.get("outcome") or "completed")
        outcome = raw_out if raw_out in ("completed", "missed") else "completed"
        conn.execute(
            """
            INSERT INTO campaign_appointment_history (
                id, campaign_id, created_at_turn_id, unit_kind, unit_id,
                appointment_id, group_id, outcome, outcome_subtype, location_id,
                scheduled_arrival_at, terminal_at, started_at, appointment_json,
                attended_keys_json, no_show_keys_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"apphist_{uuid.uuid4().hex[:12]}",
                new_camp_id,
                mapped_tid,
                u_kind,
                u_id,
                str(row.get("appointment_id") or ""),
                row.get("group_id"),
                outcome,
                str(row.get("outcome_subtype") or "scheduled_end"),
                _remap_id(str(row.get("location_id") or ""), id_remap),
                str(row.get("scheduled_arrival_at") or ""),
                str(row.get("terminal_at") or ""),
                row.get("started_at"),
                _remap_appointment_json_str(row.get("appointment_json"), id_remap),
                _remap_attendance_keys_json(row.get("attended_keys_json"), id_remap),
                _remap_attendance_keys_json(row.get("no_show_keys_json"), id_remap),
                str(row.get("created_at") or now),
            ),
        )


def _insert_vector_entries_and_turn_verbatim(
    conn: sqlite3.Connection,
    new_camp_id: str,
    camp: dict[str, Any],
    id_remap: dict[str, str],
    current_fp: str,
) -> None:
    for ve in camp.get("vector_entries") or []:
        if not isinstance(ve, dict):
            continue
        new_ve_id = f"vec_{uuid.uuid4().hex[:12]}"
        old_wid = ve.get("world_id")
        old_lid = ve.get("location_id")
        old_cont = ve.get("container_id")
        old_cid = ve.get("character_id")
        old_anchor = ve.get("anchor_turn_id")
        old_sup = ve.get("superseded_at_turn_id")
        raw_sup_ids = ve.get("superseded_at_turn_ids_json")
        remapped_sup_ids: list[str] = []
        sup_source: Any = raw_sup_ids
        if isinstance(raw_sup_ids, str) and raw_sup_ids.strip():
            try:
                sup_source = json.loads(raw_sup_ids)
            except Exception:
                sup_source = []
        if isinstance(sup_source, list):
            for tid in sup_source:
                if isinstance(tid, str) and tid.strip():
                    mapped_tid = id_remap.get(tid.strip())
                    if mapped_tid and mapped_tid not in remapped_sup_ids:
                        remapped_sup_ids.append(mapped_tid)
        title = str(ve.get("title") or "")
        content = str(ve.get("content") or "")
        keywords_json = str(ve.get("keywords_json") or "[]")
        emb_blob, emb_fp = _resolve_embedding_blob(
            title=title,
            content=content,
            keywords_json=keywords_json,
            embedding_blob_b64=ve.get("embedding_blob_b64"),
            embedding_fingerprint=ve.get("embedding_fingerprint"),
            current_fp=current_fp,
        )
        conn.execute(
            """
            INSERT INTO vector_entries (
                id, source_type, world_id, location_id, container_id, character_id,
                campaign_id, anchor_turn_id, superseded_at_turn_id, superseded_at_turn_ids_json,
                title, content, keywords_json, embedding_blob, embedding_fingerprint,
                emotional_weight
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_ve_id,
                str(ve.get("source_type") or "episodic_chunk"),
                id_remap.get(str(old_wid)) if old_wid else None,
                id_remap.get(str(old_lid)) if old_lid else None,
                id_remap.get(str(old_cont)) if old_cont else None,
                id_remap.get(str(old_cid)) if old_cid else None,
                new_camp_id,
                id_remap.get(str(old_anchor)) if old_anchor else None,
                id_remap.get(str(old_sup)) if old_sup else None,
                json.dumps(remapped_sup_ids) if remapped_sup_ids else None,
                title,
                content,
                keywords_json,
                emb_blob,
                emb_fp,
                ve.get("emotional_weight"),
            ),
        )

    missing_tv = collect_missing_turn_verbatim_rows(conn, campaign_id=new_camp_id)
    if missing_tv:
        tv_texts = [
            combine_entry_text(spec.title, spec.content, spec.keywords)
            for _cid, _wid, spec in missing_tv
        ]
        tv_vecs, tv_fp = embed_texts_with_fingerprint_sync(tv_texts, is_query=False)
        for (tv_cid, tv_wid, spec), tv_vec in zip(missing_tv, tv_vecs, strict=True):
            conn.execute(
                """
                INSERT OR IGNORE INTO vector_entries (
                    id, source_type, world_id, character_id, campaign_id,
                    anchor_turn_id, title, content, keywords_json,
                    embedding_blob, embedding_fingerprint
                )
                VALUES (?, 'turn_verbatim', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    spec.entry_id,
                    tv_wid,
                    spec.character_id,
                    tv_cid,
                    spec.anchor_turn_id,
                    spec.title,
                    spec.content,
                    json.dumps(spec.keywords),
                    np.asarray(tv_vec, dtype=np.float32).tobytes(),
                    tv_fp,
                ),
            )


def _insert_gm_chat_messages(
    conn: sqlite3.Connection,
    new_camp_id: str,
    camp: dict[str, Any],
    id_remap: dict[str, str],
    now: str,
) -> None:
    for gm_row in camp.get("gm_chat_messages") or []:
        if not isinstance(gm_row, dict):
            continue
        old_anchor = gm_row.get("anchor_turn_id")
        mapped_anchor: str | None = None
        if old_anchor:
            mapped_anchor = id_remap.get(str(old_anchor))
            if not mapped_anchor:
                continue
        gm_role = str(gm_row.get("role") or "")
        if gm_role not in ("user", "assistant"):
            continue
        conn.execute(
            """
            INSERT INTO gm_chat_messages (
                id, campaign_id, anchor_turn_id, role, content, mentions_json, sources_json, proposals_json, movement_proposals_json, chapter_proposals_json, spatial_access_proposals_json, character_proposals_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"gm_{uuid.uuid4().hex[:12]}",
                new_camp_id,
                mapped_anchor,
                gm_role,
                str(gm_row.get("content") or ""),
                _remap_gm_refs_json(gm_row.get("mentions_json"), id_remap),
                _remap_gm_refs_json(gm_row.get("sources_json"), id_remap),
                _remap_gm_proposals_json(gm_row.get("proposals_json"), id_remap),
                _remap_gm_movement_proposals_json(gm_row.get("movement_proposals_json"), id_remap),
                _remap_gm_chapter_proposals_json(gm_row.get("chapter_proposals_json"), id_remap),
                _remap_gm_spatial_access_proposals_json(gm_row.get("spatial_access_proposals_json"), id_remap),
                _remap_gm_character_proposals_json(gm_row.get("character_proposals_json"), id_remap),
                str(gm_row.get("created_at") or now),
            ),
        )


def _cleanup_failed_campaign_private_entities(
    repo: CantinaRepository,
    user_id: str,
    campaign_private_world_ids: set[str],
    campaign_private_char_ids: set[str],
) -> None:
    for pc_id in campaign_private_char_ids:
        try:
            repo.mark_character_pending_deletion(pc_id, owner_id=user_id)
        except Exception:
            pass
    for pw_id in campaign_private_world_ids:
        try:
            repo.mark_world_pending_deletion(pw_id, owner_id=user_id)
        except Exception:
            pass
    try:
        repo.prune_pending_deletion_characters()
        repo.prune_pending_deletion_worlds()
    except Exception:
        pass


def ingest_campaigns_atomic(
    repo: CantinaRepository,
    *,
    campaigns_data: list[dict[str, Any]],
    user_id: str,
    id_remap: dict[str, str],
    import_as_standalone: bool,
    campaign_private_world_ids: set[str],
    campaign_private_char_ids: set[str],
    pending_origin_campaign_remaps: dict[str, str] | None = None,
    zf: zipfile.ZipFile | None = None,
    prep: PreparedImportMedia | None = None,
    eff_images: bool = False,
    actor_user: UserProfile | None = None,
) -> tuple[list[str], list[str]]:
    """Atomically insert imported campaigns, turn trees, states, vectors, and pending_deletion flags."""
    imported_campaigns: list[str] = []
    errors: list[str] = []
    current_fp = current_embedding_fingerprint()
    now = utc_now_iso()
    existing_camp_names = {
        c.name.strip().lower() for c in repo.list_campaigns(owner_id=user_id)
    }

    imported_old_campaign_ids: set[str] = set()
    zip_names = set(zf.namelist()) if zf is not None else set()
    written_files: list[Path] = []
    registered_asset_ids: list[str] = []
    conn = repo._connect()
    try:
        for camp_idx, camp in enumerate(campaigns_data):
            if not isinstance(camp, dict):
                continue
            old_camp_id = str(camp.get("id") or "").strip()
            ctx = _prepare_campaign_ids(
                repo, camp, user_id, id_remap, existing_camp_names, import_as_standalone
            )
            new_camp_id = ctx["new_camp_id"]
            new_world_id = ctx["new_world_id"]
            new_persona_char_id = _insert_campaign_header_and_cast(
                conn,
                camp,
                ctx,
                user_id,
                id_remap,
                now,
                pending_origin_campaign_remaps=pending_origin_campaign_remaps,
                repo=repo,
                camp_idx=camp_idx,
                zf=zf,
                prep=prep,
                eff_images=eff_images,
                actor_user=actor_user,
                zip_names=zip_names,
                written_files=written_files,
                registered_asset_ids=registered_asset_ids,
            )
            _insert_turn_nodes(
                conn,
                ctx["raw_turns"],
                new_camp_id,
                ctx["new_char_id"],
                id_remap,
                now,
                new_persona_char_id=new_persona_char_id,
            )
            _insert_improvised_containers_and_locations(
                conn, new_world_id, ctx["imp_containers"], ctx["imp_locations"], id_remap, now
            )
            _insert_improvised_edges_and_props(
                conn, new_world_id, new_camp_id, ctx["spatial_deltas"], ctx["imp_props"], id_remap
            )
            _insert_spatial_supersedures_and_overrides(conn, new_camp_id, ctx["spatial_deltas"], id_remap)
            _insert_campaign_lore(
                conn,
                new_world_id,
                new_camp_id,
                ctx["lore_deltas"],
                ctx["camp_lore_nodes"],
                id_remap,
                now,
            )
            _insert_world_state_snapshots(conn, camp, id_remap)
            _insert_character_and_persona_states(conn, repo, new_camp_id, camp, id_remap)
            _insert_episodic_and_chapters(
                conn, new_camp_id, camp, ctx["raw_chunks"], id_remap, now
            )
            _insert_appointment_history(conn, new_camp_id, camp, id_remap, now)
            _insert_vector_entries_and_turn_verbatim(
                conn, new_camp_id, camp, id_remap, current_fp
            )
            _insert_gm_chat_messages(conn, new_camp_id, camp, id_remap, now)
            imported_campaigns.append(ctx["final_name"])
            if old_camp_id:
                imported_old_campaign_ids.add(old_camp_id)

        for pw_id in campaign_private_world_ids:
            conn.execute("UPDATE worlds SET pending_deletion = 1 WHERE id = ?", (pw_id,))
        for pc_id in campaign_private_char_ids:
            conn.execute("UPDATE characters SET pending_deletion = 1 WHERE id = ?", (pc_id,))

        conn.commit()
    except Exception as exc:
        conn.rollback()
        for aid in registered_asset_ids:
            repo.delete_media_asset(aid)
        for wf in written_files:
            wf.unlink(missing_ok=True)
        logger.exception("Failed importing campaigns: %s", sanitize_log_value(exc))
        errors.append("Campaign import failed; all campaign changes were rolled back.")
        rollback_char_ids = set(campaign_private_char_ids) | set(
            (pending_origin_campaign_remaps or {}).keys()
        )
        _cleanup_failed_campaign_private_entities(
            repo, user_id, campaign_private_world_ids, rollback_char_ids
        )
    else:
        orphan_origin_char_ids = {
            remapped_cid
            for remapped_cid, old_origin_cid in (pending_origin_campaign_remaps or {}).items()
            if old_origin_cid not in imported_old_campaign_ids
        }
        if orphan_origin_char_ids:
            _cleanup_failed_campaign_private_entities(
                repo, user_id, set(), orphan_origin_char_ids
            )
    finally:
        conn.close()

    return imported_campaigns, errors
