"""Turn graph helpers, entity/spatial ID remappers, and embedding resolution for .zcc campaigns."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field as dataclass_field
from pathlib import Path
from typing import Any

import numpy as np

from app.db.vector_math import combine_entry_text, embed_text_sync
from app.schemas.spatial_links import directed_edge_key, parse_directed_edge_key

SPECIAL_ACTOR_IDS = frozenset({"__solo__", "__narrator__", "__arrival__", "__fast_travel__", "user"})


@dataclass
class ExtractedCampaignBundle:
    """Self-contained campaign payload plus referenced base entity IDs for .zcc v2 packaging."""

    campaign_payload: dict[str, Any]
    world_id: str
    character_ids: list[str]
    persona_id: str | None
    media_sources: dict[str, Path] = dataclass_field(default_factory=dict)


def _compute_active_turn_chain(
    turn_rows: list[dict[str, Any]],
    active_leaf_turn_id: str | None,
) -> set[str]:
    """Walk parent_turn_id from active_leaf_turn_id back to Turn #0."""
    by_id = {str(r["id"]): r for r in turn_rows}
    if not active_leaf_turn_id or active_leaf_turn_id not in by_id:
        if not turn_rows:
            return set()
        deepest = max(
            turn_rows,
            key=lambda r: (int(r.get("depth_index") or 0), str(r.get("created_at") or "")),
        )
        active_leaf_turn_id = str(deepest["id"])

    chain: set[str] = set()
    curr: str | None = active_leaf_turn_id
    while curr and curr in by_id and curr not in chain:
        chain.add(curr)
        parent = by_id[curr].get("parent_turn_id")
        curr = str(parent) if parent else None
    return chain


def _topological_sort_turns(turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order turn rows so every parent_turn_id appears before its children."""
    by_id = {str(t["id"]): t for t in turns}
    ordered: list[dict[str, Any]] = []
    visited: set[str] = set()

    def visit(tid: str) -> None:
        if tid in visited:
            return
        row = by_id.get(tid)
        if row is None:
            return
        parent = row.get("parent_turn_id")
        if parent and str(parent) in by_id and str(parent) != tid:
            visit(str(parent))
        if tid not in visited:
            visited.add(tid)
            ordered.append(row)

    for t in sorted(
        turns,
        key=lambda r: (
            int(r.get("depth_index") or 0),
            str(r.get("created_at") or ""),
            str(r.get("id") or ""),
        ),
    ):
        visit(str(t["id"]))
    return ordered


def _remap_id(val: Any, id_remap: dict[str, str]) -> Any:
    if not isinstance(val, str) or not val:
        return val
    if val in SPECIAL_ACTOR_IDS:
        return val
    return id_remap.get(val, val)


def _remap_attendance_key_list(raw_keys: Any, id_remap: dict[str, str]) -> list[str]:
    if not isinstance(raw_keys, list):
        return []
    out: list[str] = []
    for k in raw_keys:
        if not isinstance(k, str) or not k:
            continue
        if k.startswith("character:"):
            raw_cid = k[len("character:") :]
            mapped = id_remap.get(raw_cid)
            if mapped:
                out.append(f"character:{mapped}")
        else:
            out.append(k)
    return out


def _remap_appointment_attendees_fields(a_copy: dict[str, Any], id_remap: dict[str, str]) -> dict[str, Any]:
    if isinstance(a_copy.get("meeting_with"), list):
        remapped_mw: list[dict[str, Any]] = []
        for att in a_copy["meeting_with"]:
            if not isinstance(att, dict):
                continue
            kind = att.get("kind")
            att_copy = dict(att)
            if kind == "player":
                att_copy["id"] = "user"
                att_copy["fallback_member_ids"] = []
                remapped_mw.append(att_copy)
            elif kind == "party":
                raw_fbs = att_copy.get("fallback_member_ids")
                if isinstance(raw_fbs, list):
                    att_copy["fallback_member_ids"] = [
                        fb if fb == "user" else id_remap[fb]
                        for fb in raw_fbs
                        if isinstance(fb, str) and (fb == "user" or fb in id_remap)
                    ]
                remapped_mw.append(att_copy)
            elif kind == "character":
                raw_cid = str(att_copy.get("id") or "")
                if raw_cid in id_remap:
                    att_copy["id"] = id_remap[raw_cid]
                    remapped_mw.append(att_copy)
        a_copy["meeting_with"] = remapped_mw
    if isinstance(a_copy.get("attended_ids"), list):
        a_copy["attended_ids"] = _remap_attendance_key_list(a_copy["attended_ids"], id_remap)
    return a_copy


def _remap_appointment_dict(appt: dict[str, Any], id_remap: dict[str, str]) -> dict[str, Any] | None:
    raw_loc = str(appt.get("location_id") or "").strip()
    if not raw_loc or raw_loc not in id_remap:
        return None
    a_copy = dict(appt)
    a_copy["location_id"] = id_remap[raw_loc]
    return _remap_appointment_attendees_fields(a_copy, id_remap)


def _remap_movement_plan_dict(
    plan: dict[str, Any], id_remap: dict[str, str]
) -> dict[str, Any] | None:
    mp_copy = dict(plan)
    remapped_stops: list[dict[str, Any]] = []
    route_index_map: dict[int, int] = {}
    has_route_stops = isinstance(mp_copy.get("route_stops"), list) and len(mp_copy["route_stops"]) > 0
    if has_route_stops:
        for orig_idx, stop in enumerate(mp_copy["route_stops"]):
            if not isinstance(stop, dict):
                continue
            raw_loc = str(stop.get("location_id") or "").strip()
            if not raw_loc or raw_loc not in id_remap:
                continue
            route_index_map[orig_idx] = len(remapped_stops)
            s_copy = dict(stop)
            s_copy["location_id"] = id_remap[raw_loc]
            remapped_stops.append(s_copy)
        mp_copy["route_stops"] = remapped_stops
        mp_copy["target_location_ids"] = [s["location_id"] for s in remapped_stops]
    elif isinstance(mp_copy.get("target_location_ids"), list):
        mp_copy["target_location_ids"] = [
            _remap_id(str(loc_id), id_remap)
            for loc_id in mp_copy["target_location_ids"]
            if str(loc_id) in id_remap
        ]

    remapped_entries: list[Any] = []
    routine_index_map: dict[int, int] = {}
    has_routine_entries = (
        isinstance(mp_copy.get("routine_entries"), list) and len(mp_copy["routine_entries"]) > 0
    )
    if has_routine_entries:
        for orig_idx, entry in enumerate(mp_copy["routine_entries"]):
            if not isinstance(entry, dict):
                continue
            raw_loc = str(entry.get("location_id") or "").strip()
            if not raw_loc or raw_loc not in id_remap:
                continue
            routine_index_map[orig_idx] = len(remapped_entries)
            e_copy = dict(entry)
            e_copy["location_id"] = id_remap[raw_loc]
            remapped_entries.append(e_copy)
        mp_copy["routine_entries"] = remapped_entries

    remapped_appointments: list[Any] = []
    valid_appointment_ids: set[str] = set()
    has_appointments = (
        isinstance(mp_copy.get("appointments"), list) and len(mp_copy["appointments"]) > 0
    )
    if has_appointments:
        for appt in mp_copy["appointments"]:
            if not isinstance(appt, dict):
                continue
            a_copy = _remap_appointment_dict(appt, id_remap)
            if a_copy is None:
                continue
            remapped_appointments.append(a_copy)
            if a_copy.get("id"):
                valid_appointment_ids.add(str(a_copy["id"]))
        mp_copy["appointments"] = remapped_appointments
    active_appt_id = mp_copy.get("active_appointment_id")
    active_appt_dropped = bool(active_appt_id and str(active_appt_id) not in valid_appointment_ids)
    if active_appt_dropped:
        mp_copy["active_appointment_id"] = None
        if not remapped_stops:
            dropped_active_stop = True
            mp_copy["scheduled_arrival_at"] = None
            mp_copy["scheduled_departure_at"] = None
            mp_copy["in_transit"] = False
            mp_copy["leg_elapsed_minutes"] = 0.0
            mp_copy["dwell_remaining_minutes"] = 0.0
            mp_copy["waypoints"] = []
    susp_appt_id = mp_copy.get("route_suspended_by_appointment_id")
    if susp_appt_id and str(susp_appt_id) not in valid_appointment_ids:
        mp_copy["route_suspended_by_appointment_id"] = None

    has_any_route = bool(remapped_stops or mp_copy.get("target_location_ids"))
    if not has_any_route and not remapped_entries and not remapped_appointments:
        if has_route_stops or has_routine_entries or has_appointments:
            return None

    dropped_active_stop = False
    try:
        raw_target_idx = int(mp_copy.get("target_index", 0) or 0)
    except (TypeError, ValueError):
        raw_target_idx = 0

    if remapped_stops:
        if raw_target_idx in route_index_map:
            mp_copy["target_index"] = route_index_map[raw_target_idx]
        else:
            dropped_active_stop = True
            mp_copy["target_index"] = 0
            mp_copy["in_transit"] = False
            mp_copy["leg_elapsed_minutes"] = 0.0
            mp_copy["dwell_remaining_minutes"] = 0.0
            mp_copy["waypoints"] = []
    elif remapped_entries:
        if raw_target_idx in routine_index_map:
            mp_copy["target_index"] = routine_index_map[raw_target_idx]
        else:
            dropped_active_stop = True
            mp_copy["target_index"] = 0
            mp_copy["scheduled_arrival_at"] = None
            mp_copy["scheduled_departure_at"] = None
            mp_copy["in_transit"] = False
            mp_copy["leg_elapsed_minutes"] = 0.0
            mp_copy["waypoints"] = []
    if mp_copy.get("delayed_target_location_id"):
        raw_delayed = str(mp_copy["delayed_target_location_id"]).strip()
        if raw_delayed in id_remap:
            mp_copy["delayed_target_location_id"] = id_remap[raw_delayed]
        else:
            mp_copy["delayed_target_location_id"] = None
            mp_copy["delayed_target_time"] = None
            mp_copy["delayed_label"] = None
            mp_copy["intended_departure_time"] = None
            mp_copy["late_by_minutes"] = 0
    if not dropped_active_stop and isinstance(mp_copy.get("waypoints"), list):
        raw_wps = [str(wp_id) for wp_id in mp_copy["waypoints"]]
        mapped_wps = [id_remap[wp] for wp in raw_wps if wp in id_remap]
        mp_copy["waypoints"] = mapped_wps
        if len(mapped_wps) < len(raw_wps):
            mp_copy["in_transit"] = False
            mp_copy["leg_elapsed_minutes"] = 0.0
    for ov_key in ("known_secret_links", "bypass_blocked_links"):
        if isinstance(mp_copy.get(ov_key), list):
            mp_copy[ov_key] = _remap_link_overrides_list(mp_copy.get(ov_key), id_remap)
    return mp_copy


def _remap_movement_plan_json(raw_json: Any, id_remap: dict[str, str]) -> str | None:
    if not raw_json or not isinstance(raw_json, str):
        return None
    stripped = raw_json.strip()
    if not stripped or stripped in ("null", "None", "{}"):
        return None
    try:
        parsed = json.loads(stripped)
    except Exception:
        return raw_json
    if not isinstance(parsed, dict):
        return raw_json
    remapped = _remap_movement_plan_dict(parsed, id_remap)
    return json.dumps(remapped) if remapped is not None else None


def _remap_join_meta_json(raw_json: Any, id_remap: dict[str, str]) -> str | None:
    if not raw_json or not isinstance(raw_json, str):
        return None
    stripped = raw_json.strip()
    if not stripped or stripped in ("null", "None", "{}"):
        return None
    try:
        parsed = json.loads(stripped)
    except Exception:
        return None
    if not isinstance(parsed, dict):
        return None
    out = dict(parsed)
    for key in ("joined_at_turn_id", "join_location_id", "witness_from_turn_id"):
        if isinstance(out.get(key), str) and out[key]:
            out[key] = _remap_id(out[key], id_remap)
    return json.dumps(out)


def _remap_party_dict(party: dict[str, Any], id_remap: dict[str, str]) -> dict[str, Any]:
    p_copy = dict(party)
    if isinstance(p_copy.get("member_ids"), list):
        p_copy["member_ids"] = [_remap_id(mid, id_remap) for mid in p_copy["member_ids"]]
    if isinstance(p_copy.get("leader_id"), str):
        p_copy["leader_id"] = _remap_id(p_copy["leader_id"], id_remap)
    if isinstance(p_copy.get("location_id"), str):
        p_copy["location_id"] = _remap_id(p_copy["location_id"], id_remap)
    if isinstance(p_copy.get("formed_at_turn_id"), str) and p_copy["formed_at_turn_id"]:
        p_copy["formed_at_turn_id"] = _remap_id(p_copy["formed_at_turn_id"], id_remap)
    if isinstance(p_copy.get("movement_plan"), dict):
        p_copy["movement_plan"] = _remap_movement_plan_dict(p_copy["movement_plan"], id_remap)
    return p_copy


def _remap_memory_shards_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    if isinstance(raw_json, str):
        try:
            parsed = json.loads(raw_json)
        except Exception:
            return "[]"
    elif isinstance(raw_json, list):
        parsed = raw_json
    else:
        return "[]"
    if not isinstance(parsed, list):
        return "[]"

    remapped: list[Any] = []
    for shard in parsed:
        if not isinstance(shard, dict):
            continue
        shard_copy = dict(shard)
        anchor = shard_copy.get("anchor_turn_id")
        if isinstance(anchor, str) and anchor.strip():
            mapped_anchor = id_remap.get(anchor.strip())
            if not mapped_anchor:
                continue
            shard_copy["anchor_turn_id"] = mapped_anchor
        sup = shard_copy.get("superseded_at_turn_id")
        if isinstance(sup, str) and sup.strip():
            shard_copy["superseded_at_turn_id"] = id_remap.get(sup.strip())
        sup_list = shard_copy.get("superseded_at_turn_ids")
        if isinstance(sup_list, list):
            remapped_sups: list[str] = []
            for tid in sup_list:
                if isinstance(tid, str) and tid.strip():
                    mapped_tid = id_remap.get(tid.strip())
                    if mapped_tid and mapped_tid not in remapped_sups:
                        remapped_sups.append(mapped_tid)
            shard_copy["superseded_at_turn_ids"] = remapped_sups
        remapped.append(shard_copy)
    return json.dumps(remapped)


def _remap_list_items_field(
    items: list[Any], field: str, id_remap: dict[str, str]
) -> list[Any]:
    out: list[Any] = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get(field), str) and item[field]:
            item_copy = dict(item)
            item_copy[field] = _remap_id(item_copy[field], id_remap)
            out.append(item_copy)
        else:
            out.append(item)
    return out


def _remap_keyed_dict_and_field(
    mapping: dict[str, Any], field: str, id_remap: dict[str, str]
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in mapping.items():
        mapped_k = str(_remap_id(key, id_remap))
        if isinstance(val, dict) and isinstance(val.get(field), str) and val[field]:
            val_copy = dict(val)
            val_copy[field] = _remap_id(val_copy[field], id_remap)
            out[mapped_k] = val_copy
        else:
            out[mapped_k] = val
    return out


def _remap_id_list_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    if isinstance(raw_json, str):
        try:
            parsed = json.loads(raw_json)
        except Exception:
            return raw_json
    elif isinstance(raw_json, list):
        parsed = raw_json
    else:
        return "[]"
    if not isinstance(parsed, list):
        return json.dumps(parsed)
    remapped = [_remap_id(item, id_remap) for item in parsed]
    return json.dumps(remapped)


def _remap_parties_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    if isinstance(raw_json, str):
        try:
            parsed = json.loads(raw_json)
        except Exception:
            return raw_json
    elif isinstance(raw_json, list):
        parsed = raw_json
    else:
        return "[]"
    if not isinstance(parsed, list):
        return json.dumps(parsed)
    out = [
        _remap_party_dict(party, id_remap) if isinstance(party, dict) else party
        for party in parsed
    ]
    return json.dumps(out)


def _remap_link_overrides_list(
    raw_links: Any, id_remap: dict[str, str]
) -> list[dict[str, Any]]:
    if not isinstance(raw_links, list):
        return []
    out: list[dict[str, Any]] = []
    seen_idx: dict[tuple[str, str], int] = {}
    for ov in raw_links:
        if not isinstance(ov, dict):
            continue
        raw_from = str(ov.get("from_location_id") or "").strip()
        raw_to = str(ov.get("to_location_id") or "").strip()
        if not raw_from or not raw_to or raw_from not in id_remap or raw_to not in id_remap:
            continue
        mapped_from = id_remap[raw_from]
        mapped_to = id_remap[raw_to]
        if mapped_from == mapped_to:
            continue
        ov_c = dict(ov)
        ov_c["from_location_id"] = mapped_from
        ov_c["to_location_id"] = mapped_to
        bidi = bool(ov_c.get("bidirectional", True))
        ov_c["bidirectional"] = bidi
        pair = (mapped_from, mapped_to)
        if pair in seen_idx:
            if bidi:
                out[seen_idx[pair]]["bidirectional"] = True
            continue
        seen_idx[pair] = len(out)
        out.append(ov_c)
    return out


def _remap_link_overrides_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    if isinstance(raw_json, str):
        stripped = raw_json.strip()
        if not stripped:
            return "[]"
        try:
            parsed = json.loads(stripped)
        except Exception:
            return "[]"
    elif isinstance(raw_json, list):
        parsed = raw_json
    else:
        return "[]"
    return json.dumps(_remap_link_overrides_list(parsed, id_remap))


def _remap_edge_block_overrides_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    if isinstance(raw_json, str):
        stripped = raw_json.strip()
        if not stripped:
            return "{}"
        try:
            parsed = json.loads(stripped)
        except Exception:
            return "{}"
    elif isinstance(raw_json, dict):
        parsed = raw_json
    else:
        return "{}"
    if not isinstance(parsed, dict):
        return "{}"
    out: dict[str, bool] = {}
    for key, val in parsed.items():
        if not isinstance(key, str):
            continue
        try:
            src, dst = parse_directed_edge_key(key)
        except ValueError:
            continue
        if src not in id_remap or dst not in id_remap:
            continue
        mapped_src = id_remap[src]
        mapped_dst = id_remap[dst]
        if mapped_src == mapped_dst:
            continue
        out[directed_edge_key(mapped_src, mapped_dst)] = bool(val)
    return json.dumps(out)


def _remap_items_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    if isinstance(raw_json, str):
        try:
            parsed = json.loads(raw_json)
        except Exception:
            return raw_json
    elif isinstance(raw_json, list):
        parsed = raw_json
    else:
        return "[]"
    if not isinstance(parsed, list):
        return json.dumps(parsed)
    out: list[Any] = []
    for item in parsed:
        if isinstance(item, dict):
            it_copy = dict(item)
            if it_copy.get("lore_id"):
                it_copy["lore_id"] = id_remap.get(str(it_copy["lore_id"]), it_copy["lore_id"])
            if "unlocks_links" in it_copy or it_copy.get("unlocks_links"):
                it_copy["unlocks_links"] = _remap_link_overrides_list(
                    it_copy.get("unlocks_links"), id_remap
                )
            out.append(it_copy)
        else:
            out.append(item)
    return json.dumps(out)


def _remap_dict_keys_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    if isinstance(raw_json, str):
        try:
            parsed = json.loads(raw_json)
        except Exception:
            return raw_json
    elif isinstance(raw_json, dict):
        parsed = raw_json
    else:
        return "{}"
    if not isinstance(parsed, dict):
        return json.dumps(parsed)
    remapped = {str(_remap_id(k, id_remap)): v for k, v in parsed.items()}
    return json.dumps(remapped)


def _remap_attendance_keys_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    if isinstance(raw_json, str):
        try:
            parsed = json.loads(raw_json)
        except Exception:
            return "[]"
    else:
        parsed = raw_json
    return json.dumps(_remap_attendance_key_list(parsed, id_remap))


def _remap_appointment_json_str(raw_json: Any, id_remap: dict[str, str]) -> str:
    if isinstance(raw_json, str):
        try:
            parsed = json.loads(raw_json)
        except Exception:
            return "{}"
    else:
        parsed = raw_json
    if not isinstance(parsed, dict):
        return "{}"
    remapped = _remap_appointment_dict(parsed, id_remap)
    if remapped is None:
        fallback = dict(parsed)
        if isinstance(fallback.get("location_id"), str) and fallback["location_id"]:
            fallback["location_id"] = _remap_id(fallback["location_id"], id_remap)
        return json.dumps(fallback)
    return json.dumps(remapped)


def _resolve_embedding_blob(
    *,
    title: str,
    content: str,
    keywords_json: str,
    embedding_blob_b64: str | None,
    embedding_fingerprint: str | None,
    current_fp: str,
) -> tuple[bytes, str]:
    """Reuse embedding_blob when fingerprint matches; otherwise re-embed with current embedder."""
    if embedding_blob_b64 and embedding_fingerprint == current_fp:
        try:
            decoded = base64.b64decode(embedding_blob_b64.encode("ascii"), validate=True)
            if decoded and len(decoded) % 4 == 0:
                return decoded, current_fp
        except Exception:
            pass

    try:
        kws = json.loads(keywords_json) if isinstance(keywords_json, str) else []
        if not isinstance(kws, list):
            kws = []
    except Exception:
        kws = []
    combined = combine_entry_text(title, content, [str(k) for k in kws])
    vec = embed_text_sync(combined)
    return np.asarray(vec, dtype=np.float32).tobytes(), current_fp


def _remap_discovered_state_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    """Remap all world/character IDs inside CharacterDiscoveredState JSON."""
    if not raw_json:
        return "{}"
    try:
        parsed = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
    except Exception:
        return "{}"
    if not isinstance(parsed, dict) or not parsed:
        return "{}"
    out: dict[str, list[str]] = {}
    for field in (
        "visited_location_ids",
        "visited_container_ids",
        "revealed_lore_ids",
        "revealed_edge_ids",
        "revealed_prop_ids",
        "met_character_ids",
    ):
        vals = parsed.get(field)
        if not isinstance(vals, list):
            out[field] = []
            continue
        remapped: list[str] = []
        seen: set[str] = set()
        for item in vals:
            m = str(_remap_id(str(item), id_remap))
            if m and m not in seen:
                seen.add(m)
                remapped.append(m)
        out[field] = remapped
    return json.dumps(out)


def _remap_actor_disclosures_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    """Remap subject actor keys inside actor_disclosures_json."""
    if not raw_json:
        return "{}"
    try:
        parsed = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
    except Exception:
        return "{}"
    if not isinstance(parsed, dict) or not parsed:
        return "{}"
    out: dict[str, list[str]] = {}
    for subject_id, keys in parsed.items():
        mapped_subject = str(_remap_id(str(subject_id), id_remap))
        if isinstance(keys, list):
            out[mapped_subject] = [str(k) for k in keys if str(k or "").strip()]
    return json.dumps(out)


def _remap_actor_disclosure_provenance_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    """Remap subject prefixes and learned_from actor IDs inside actor_disclosure_provenance_json."""
    if not raw_json:
        return "{}"
    try:
        parsed = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
    except Exception:
        return "{}"
    if not isinstance(parsed, dict) or not parsed:
        return "{}"
    out: dict[str, Any] = {}
    for raw_key, meta in parsed.items():
        key_str = str(raw_key)
        if ":" in key_str:
            prefix, rest = key_str.split(":", 1)
            new_key = f"{_remap_id(prefix, id_remap)}:{rest}"
        else:
            new_key = key_str
        if isinstance(meta, dict):
            meta_copy = dict(meta)
            if isinstance(meta_copy.get("learned_from"), str) and meta_copy["learned_from"]:
                meta_copy["learned_from"] = str(
                    _remap_id(meta_copy["learned_from"], id_remap)
                )
            out[new_key] = meta_copy
        else:
            out[new_key] = meta
    return json.dumps(out)
