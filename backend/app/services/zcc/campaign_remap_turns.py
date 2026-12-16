"""Turn JSON, GM proposal, affective state, and cognition ID remappers for .zcc campaigns."""

from __future__ import annotations

import json
import uuid
from typing import Any

from app.services.zcc.campaign_remap_core import (
    _remap_appointment_attendees_fields,
    _remap_id,
    _remap_keyed_dict_and_field,
    _remap_list_items_field,
    _remap_party_dict,
)


def _remap_pre_turn_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    if isinstance(raw_json, str):
        if not raw_json.strip():
            return "{}"
        try:
            parsed = json.loads(raw_json)
        except Exception:
            return raw_json
    elif isinstance(raw_json, dict):
        parsed = dict(raw_json)
    else:
        return "{}"
    if not isinstance(parsed, dict):
        return json.dumps(parsed)

    out = dict(parsed)
    if isinstance(out.get("active_speaker_id"), str) and out["active_speaker_id"]:
        out["active_speaker_id"] = _remap_id(out["active_speaker_id"], id_remap)
    if isinstance(out.get("speaker_order"), list):
        out["speaker_order"] = [_remap_id(cid, id_remap) for cid in out["speaker_order"]]
    if isinstance(out.get("remote_comms_character_ids"), list):
        out["remote_comms_character_ids"] = [
            _remap_id(cid, id_remap) for cid in out["remote_comms_character_ids"]
        ]
    if isinstance(out.get("character_checks"), list):
        out["character_checks"] = _remap_list_items_field(
            out["character_checks"], "character_id", id_remap
        )
    if isinstance(out.get("character_rolls"), dict):
        out["character_rolls"] = _remap_keyed_dict_and_field(
            out["character_rolls"], "character_id", id_remap
        )
    if isinstance(out.get("resolved_roll"), dict):
        rr_copy = dict(out["resolved_roll"])
        if isinstance(rr_copy.get("character_id"), str) and rr_copy["character_id"]:
            rr_copy["character_id"] = _remap_id(rr_copy["character_id"], id_remap)
        out["resolved_roll"] = rr_copy
    if isinstance(out.get("character_choices"), dict):
        out["character_choices"] = {
            str(_remap_id(cid, id_remap)): v for cid, v in out["character_choices"].items()
        }
    if isinstance(out.get("choice_resolutions"), dict):
        out["choice_resolutions"] = _remap_keyed_dict_and_field(
            out["choice_resolutions"], "character_id", id_remap
        )
    if isinstance(out.get("party_action"), dict):
        pa_copy = dict(out["party_action"])
        if isinstance(pa_copy.get("target_character_ids"), list):
            pa_copy["target_character_ids"] = [
                _remap_id(cid, id_remap) for cid in pa_copy["target_character_ids"]
            ]
        out["party_action"] = pa_copy
    return json.dumps(out)


def _remap_character_delta_dict(delta: dict[str, Any], id_remap: dict[str, str]) -> dict[str, Any]:
    d_copy = dict(delta)
    if isinstance(d_copy.get("target_location_id"), str) and d_copy["target_location_id"]:
        d_copy["target_location_id"] = _remap_id(d_copy["target_location_id"], id_remap)
    if isinstance(d_copy.get("relational_events"), list):
        d_copy["relational_events"] = _remap_list_items_field(
            d_copy["relational_events"], "target", id_remap
        )
    if isinstance(d_copy.get("stance_updates"), dict):
        d_copy["stance_updates"] = {
            str(_remap_id(k, id_remap)): v for k, v in d_copy["stance_updates"].items()
        }
    if isinstance(d_copy.get("new_memories"), list):
        d_copy["new_memories"] = _remap_list_items_field(
            d_copy["new_memories"], "character_id", id_remap
        )
    if isinstance(d_copy.get("persona_secrets_disclosed_to"), dict):
        d_copy["persona_secrets_disclosed_to"] = {
            str(_remap_id(k, id_remap)): v
            for k, v in d_copy["persona_secrets_disclosed_to"].items()
        }
    return d_copy


def _remap_party_event_delta_dict(
    ped: dict[str, Any], id_remap: dict[str, str]
) -> dict[str, Any]:
    ped_copy = dict(ped)
    if isinstance(ped_copy.get("invite_outcomes"), list):
        ped_copy["invite_outcomes"] = _remap_list_items_field(
            ped_copy["invite_outcomes"], "character_id", id_remap
        )
    for list_key in (
        "departed_member_ids",
        "stayed_behind_ids",
        "followed_player_ids",
        "member_ids",
        "joined_character_ids",
        "left_character_ids",
        "character_ids",
    ):
        if isinstance(ped_copy.get(list_key), list):
            ped_copy[list_key] = [_remap_id(cid, id_remap) for cid in ped_copy[list_key]]
    for scalar_key in ("leader_id", "location_id"):
        if isinstance(ped_copy.get(scalar_key), str) and ped_copy[scalar_key]:
            ped_copy[scalar_key] = _remap_id(ped_copy[scalar_key], id_remap)
    if isinstance(ped_copy.get("parties"), list):
        ped_copy["parties"] = [
            _remap_party_dict(p, id_remap) if isinstance(p, dict) else p
            for p in ped_copy["parties"]
        ]
    if isinstance(ped_copy.get("movement_events"), list):
        remapped_evs: list[Any] = []
        for ev in ped_copy["movement_events"]:
            if not isinstance(ev, dict):
                remapped_evs.append(ev)
                continue
            ev_copy = dict(ev)
            if (
                ev_copy.get("unit_kind") == "solo"
                and isinstance(ev_copy.get("unit_id"), str)
                and ev_copy["unit_id"]
            ):
                ev_copy["unit_id"] = _remap_id(ev_copy["unit_id"], id_remap)
            if isinstance(ev_copy.get("character_id"), str) and ev_copy["character_id"]:
                ev_copy["character_id"] = _remap_id(ev_copy["character_id"], id_remap)
            for loc_key in ("from_location_id", "to_location_id", "next_waypoint_id"):
                if isinstance(ev_copy.get(loc_key), str) and ev_copy[loc_key]:
                    ev_copy[loc_key] = _remap_id(ev_copy[loc_key], id_remap)
            remapped_evs.append(ev_copy)
        ped_copy["movement_events"] = remapped_evs
    return ped_copy


def _remap_post_turn_json(raw_json: Any, id_remap: dict[str, str]) -> Any:
    if not raw_json or not isinstance(raw_json, str):
        return raw_json
    try:
        parsed = json.loads(raw_json)
    except Exception:
        return raw_json
    if not isinstance(parsed, dict):
        return raw_json

    out = dict(parsed)
    rev = out.get("revealed_secret_lore_ids")
    if isinstance(rev, list) and rev:
        out["revealed_secret_lore_ids"] = [str(_remap_id(str(x), id_remap)) for x in rev]
    me = out.get("major_event")
    if isinstance(me, dict):
        me_copy = dict(me)
        for key in ("turn_id", "lore_node_id", "location_id"):
            if me_copy.get(key):
                me_copy[key] = str(_remap_id(str(me_copy[key]), id_remap))
        if me_copy.get("turn_id"):
            me_copy["id"] = f"me_{me_copy['turn_id']}"
        out["major_event"] = me_copy
    if isinstance(out.get("target_location_id"), str) and out["target_location_id"]:
        out["target_location_id"] = _remap_id(out["target_location_id"], id_remap)
    if isinstance(out.get("character_names"), dict):
        out["character_names"] = {
            str(_remap_id(k, id_remap)): v for k, v in out["character_names"].items()
        }
    if isinstance(out.get("remote_comms_recaps"), dict):
        out["remote_comms_recaps"] = {
            str(_remap_id(k, id_remap)): v for k, v in out["remote_comms_recaps"].items()
        }
    if isinstance(out.get("compacted_character_ids"), list):
        out["compacted_character_ids"] = [
            _remap_id(cid, id_remap) for cid in out["compacted_character_ids"]
        ]
    if isinstance(out.get("character_memories"), list):
        out["character_memories"] = _remap_list_items_field(
            out["character_memories"], "character_id", id_remap
        )
    if isinstance(out.get("character_deltas"), dict):
        out["character_deltas"] = {
            str(_remap_id(cid, id_remap)): (
                _remap_character_delta_dict(delta, id_remap)
                if isinstance(delta, dict)
                else delta
            )
            for cid, delta in out["character_deltas"].items()
        }
    if isinstance(out.get("arbitration_rulings"), list):
        remapped_rulings: list[Any] = []
        for ruling in out["arbitration_rulings"]:
            if isinstance(ruling, dict):
                r_copy = dict(ruling)
                for key in ("prior_holder_id", "winner_id"):
                    if isinstance(r_copy.get(key), str) and r_copy[key]:
                        r_copy[key] = _remap_id(r_copy[key], id_remap)
                if isinstance(r_copy.get("claimant_ids"), list):
                    r_copy["claimant_ids"] = [
                        _remap_id(cid, id_remap) for cid in r_copy["claimant_ids"]
                    ]
                remapped_rulings.append(r_copy)
            else:
                remapped_rulings.append(ruling)
        out["arbitration_rulings"] = remapped_rulings
    if isinstance(out.get("party_event_delta"), dict):
        out["party_event_delta"] = _remap_party_event_delta_dict(
            out["party_event_delta"], id_remap
        )
    for visit_key in ("first_visit_cards", "first_visit_media"):
        if isinstance(out.get(visit_key), list):
            out[visit_key] = _remap_list_items_field(out[visit_key], "entity_id", id_remap)
    if isinstance(out.get("spatial_access_changes"), list):
        remapped_sac: list[Any] = []
        for ch in out["spatial_access_changes"]:
            if not isinstance(ch, dict):
                remapped_sac.append(ch)
                continue
            ch_copy = dict(ch)
            for loc_key in ("from_location_id", "to_location_id"):
                if isinstance(ch_copy.get(loc_key), str) and ch_copy[loc_key]:
                    ch_copy[loc_key] = _remap_id(ch_copy[loc_key], id_remap)
            if (
                isinstance(ch_copy.get("actor_id"), str)
                and ch_copy["actor_id"]
                and ch_copy["actor_id"] not in ("player", "user")
            ):
                ch_copy["actor_id"] = _remap_id(ch_copy["actor_id"], id_remap)
            if isinstance(ch_copy.get("item_id"), str) and ch_copy["item_id"]:
                ch_copy["item_id"] = _remap_id(ch_copy["item_id"], id_remap)
            remapped_sac.append(ch_copy)
        out["spatial_access_changes"] = remapped_sac
    ft = out.get("fast_travel")
    if isinstance(ft, dict):
        ft_copy = dict(ft)
        for ft_key in ("from_location_id", "to_location_id", "edge_id"):
            if isinstance(ft_copy.get(ft_key), str) and ft_copy[ft_key]:
                ft_copy[ft_key] = _remap_id(ft_copy[ft_key], id_remap)
        if isinstance(ft_copy.get("companion_ids"), list):
            ft_copy["companion_ids"] = [
                _remap_id(cid, id_remap) for cid in ft_copy["companion_ids"]
            ]
        out["fast_travel"] = ft_copy

    return raw_json if out == parsed else json.dumps(out)


def _remap_gm_refs_json(raw_json: Any, id_remap: dict[str, str]) -> str:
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
    remapped: list[Any] = []
    for item in parsed:
        if isinstance(item, dict) and item.get("id"):
            copy_item = dict(item)
            copy_item["id"] = str(_remap_id(str(item["id"]), id_remap))
            remapped.append(copy_item)
        else:
            remapped.append(item)
    return json.dumps(remapped)


def _remap_gm_proposals_json(raw_json: Any, id_remap: dict[str, str]) -> str:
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
    for item in parsed:
        if not isinstance(item, dict):
            continue
        copy_item = dict(item)
        copy_item["id"] = f"prop_{uuid.uuid4().hex[:12]}"
        if copy_item.get("replace_lore_id"):
            copy_item["replace_lore_id"] = _remap_id(str(copy_item["replace_lore_id"]), id_remap)
        if copy_item.get("saved_lore_id"):
            copy_item["saved_lore_id"] = _remap_id(str(copy_item["saved_lore_id"]), id_remap)
        draft_obj = copy_item.get("draft")
        if isinstance(draft_obj, dict) and draft_obj.get("id"):
            draft_copy = dict(draft_obj)
            draft_copy["id"] = _remap_id(str(draft_obj["id"]), id_remap)
            copy_item["draft"] = draft_copy
        dupes = copy_item.get("duplicate_matches")
        if isinstance(dupes, list):
            new_dupes: list[Any] = []
            for d in dupes:
                if isinstance(d, dict) and d.get("id"):
                    d_copy = dict(d)
                    d_copy["id"] = str(_remap_id(str(d["id"]), id_remap))
                    new_dupes.append(d_copy)
                else:
                    new_dupes.append(d)
            copy_item["duplicate_matches"] = new_dupes
        remapped.append(copy_item)
    return json.dumps(remapped)


def _remap_gm_movement_proposals_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    """Remap GmMovementProposal entries across ``.zcc`` import."""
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
    for item in parsed:
        if not isinstance(item, dict):
            continue
        draft_obj = item.get("draft")
        if not isinstance(draft_obj, dict):
            continue
        copy_item = dict(item)
        copy_item["id"] = f"mprop_{uuid.uuid4().hex[:12]}"
        draft_copy = dict(draft_obj)
        unit_kind = draft_copy.get("unit_kind")
        raw_unit_id = str(draft_copy.get("unit_id") or "")
        if unit_kind == "character":
            if not raw_unit_id:
                continue
            mapped_unit_id = id_remap.get(raw_unit_id)
            if not mapped_unit_id:
                continue
            draft_copy["unit_id"] = str(mapped_unit_id)
        raw_targets = draft_copy.get("target_location_ids")
        if isinstance(raw_targets, list):
            new_targets: list[str] = []
            for tid in raw_targets:
                raw_tid = str(tid)
                mapped_tid = "__secret__" if raw_tid == "__secret__" else id_remap.get(raw_tid)
                if mapped_tid:
                    new_targets.append(str(mapped_tid))
            draft_copy["target_location_ids"] = new_targets
        raw_stops = draft_copy.get("route_stops")
        if isinstance(raw_stops, list):
            new_stops: list[Any] = []
            for st_item in raw_stops:
                if not isinstance(st_item, dict):
                    continue
                st_copy = dict(st_item)
                raw_loc = str(st_copy.get("location_id") or "")
                mapped_loc = "__secret__" if raw_loc == "__secret__" else id_remap.get(raw_loc)
                if mapped_loc:
                    st_copy["location_id"] = str(mapped_loc)
                    new_stops.append(st_copy)
            draft_copy["route_stops"] = new_stops
        raw_entries = draft_copy.get("routine_entries")
        if isinstance(raw_entries, list):
            new_entries: list[Any] = []
            for re_item in raw_entries:
                if not isinstance(re_item, dict):
                    continue
                re_copy = dict(re_item)
                raw_loc = str(re_copy.get("location_id") or "")
                mapped_loc = "__secret__" if raw_loc == "__secret__" else id_remap.get(raw_loc)
                if mapped_loc:
                    re_copy["location_id"] = str(mapped_loc)
                    new_entries.append(re_copy)
            draft_copy["routine_entries"] = new_entries
        raw_appts = draft_copy.get("appointments")
        if isinstance(raw_appts, list):
            new_appts: list[Any] = []
            for ap_item in raw_appts:
                if not isinstance(ap_item, dict):
                    continue
                ap_copy = dict(ap_item)
                raw_loc = str(ap_copy.get("location_id") or "")
                mapped_loc = "__secret__" if raw_loc == "__secret__" else id_remap.get(raw_loc)
                if mapped_loc:
                    ap_copy["location_id"] = str(mapped_loc)
                    new_appts.append(_remap_appointment_attendees_fields(ap_copy, id_remap))
            draft_copy["appointments"] = new_appts
        copy_item["draft"] = draft_copy
        remapped.append(copy_item)
    return json.dumps(remapped)


def _remap_gm_chapter_proposals_json(raw_json: Any, id_remap: dict[str, str]) -> str:
    """Remap GmChapterProposal entries across ``.zcc`` import."""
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
    for item in parsed:
        if not isinstance(item, dict):
            continue
        raw_cid = str(item.get("chapter_id") or "")
        mapped_cid = id_remap.get(raw_cid) if raw_cid else None
        if not mapped_cid:
            continue
        copy_item = dict(item)
        copy_item["id"] = f"chprop_{uuid.uuid4().hex[:12]}"
        copy_item["chapter_id"] = str(mapped_cid)
        remapped.append(copy_item)
    return json.dumps(remapped)


def _remap_affective_state_json(raw_json: Any, id_remap: dict[str, str]) -> str:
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
    out = dict(parsed)
    if isinstance(out.get("relations"), dict):
        out["relations"] = _remap_keyed_dict_and_field(out["relations"], "target_id", id_remap)
    if isinstance(out.get("relationships"), dict):
        out["relationships"] = {
            str(_remap_id(k, id_remap)): v for k, v in out["relationships"].items()
        }
    if isinstance(out.get("edges"), dict):
        out["edges"] = {
            str(_remap_id(k, id_remap)): v for k, v in out["edges"].items()
        }
    return json.dumps(out)


def _remap_recalled_items_json(raw_json: Any, id_remap: dict[str, str]) -> str:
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
            for key in (
                "id",
                "chunk_id",
                "character_id",
                "location_id",
                "container_id",
                "world_id",
                "anchor_turn_id",
            ):
                if isinstance(it_copy.get(key), str):
                    it_copy[key] = _remap_id(it_copy[key], id_remap)
            out.append(it_copy)
        else:
            out.append(item)
    return json.dumps(out)


def _remap_gm_spatial_access_proposals_json(
    raw_json: Any, id_remap: dict[str, str]
) -> str:
    """Remap GmSpatialAccessProposal entries across `.zcc` import."""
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
    for item in parsed:
        if not isinstance(item, dict):
            continue
        draft_obj = item.get("draft")
        if not isinstance(draft_obj, dict):
            continue
        copy_item = dict(item)
        copy_item["id"] = f"saprop_{uuid.uuid4().hex[:12]}"
        draft_copy = dict(draft_obj)
        raw_changes = draft_copy.get("changes")
        new_changes: list[Any] = []
        if isinstance(raw_changes, list):
            for idx, ch in enumerate(raw_changes):
                if not isinstance(ch, dict):
                    continue
                rf = str(ch.get("from_location_id") or "")
                rt = str(ch.get("to_location_id") or "")
                if rf not in id_remap or rt not in id_remap:
                    continue
                raw_aid = ch.get("actor_id")
                mapped_aid = raw_aid
                if isinstance(raw_aid, str) and raw_aid and raw_aid not in ("player", "user"):
                    if raw_aid not in id_remap:
                        continue
                    mapped_aid = id_remap[raw_aid]
                ch_copy = dict(ch)
                ch_copy["id"] = f"sachg_{idx}_{uuid.uuid4().hex[:8]}"
                ch_copy["from_location_id"] = id_remap[rf]
                ch_copy["to_location_id"] = id_remap[rt]
                ch_copy["actor_id"] = mapped_aid
                if isinstance(ch_copy.get("item_id"), str) and ch_copy["item_id"]:
                    ch_copy["item_id"] = _remap_id(ch_copy["item_id"], id_remap)
                new_changes.append(ch_copy)
        if isinstance(raw_changes, list) and len(raw_changes) > 0 and not new_changes and not copy_item.get("masked_secret"):
            continue
        draft_copy["changes"] = new_changes
        copy_item["draft"] = draft_copy
        remapped.append(copy_item)
    return json.dumps(remapped)


def _remap_gm_character_proposals_json(
    raw_json: Any, id_remap: dict[str, str]
) -> str:
    """Remap GmCharacterProposal entries across `.zcc` import."""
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
    for item in parsed:
        if not isinstance(item, dict):
            continue
        draft_obj = item.get("draft")
        if not isinstance(draft_obj, dict):
            continue
        copy_item = dict(item)
        copy_item["id"] = f"cprop_{uuid.uuid4().hex[:12]}"
        if isinstance(copy_item.get("created_character_id"), str) and copy_item["created_character_id"]:
            copy_item["created_character_id"] = _remap_id(copy_item["created_character_id"], id_remap)
        draft_copy = dict(draft_obj)
        raw_loc = str(draft_copy.get("location_id") or "")
        if raw_loc:
            draft_copy["location_id"] = id_remap.get(raw_loc, "")
        copy_item["draft"] = draft_copy
        remapped.append(copy_item)
    return json.dumps(remapped)


def _remap_cognitions_json(raw_json: Any, id_remap: dict[str, str]) -> str | None:
    if raw_json is None:
        return None
    if isinstance(raw_json, str):
        try:
            parsed = json.loads(raw_json)
        except Exception:
            return raw_json
    elif isinstance(raw_json, dict):
        parsed = raw_json
    else:
        return None
    if not isinstance(parsed, dict):
        return json.dumps(parsed)
    if isinstance(parsed.get("cognitions"), dict):
        out = dict(parsed)
        out["cognitions"] = {
            str(_remap_id(k, id_remap)): v for k, v in parsed["cognitions"].items()
        }
        if isinstance(out.get("character_names"), dict):
            out["character_names"] = {
                str(_remap_id(k, id_remap)): v for k, v in out["character_names"].items()
            }
        return json.dumps(out)
    return json.dumps({str(_remap_id(k, id_remap)): v for k, v in parsed.items()})


def _remap_whispers_json(
    raw_json: Any, id_remap: dict[str, str], persona_char_id: str | None = None
) -> Any:
    if raw_json is None:
        return None
    try:
        parsed = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
    except Exception:
        return raw_json
    if not isinstance(parsed, list):
        return raw_json
    out: list[Any] = []
    for item in parsed:
        if not isinstance(item, dict):
            out.append(item)
            continue
        w_copy = dict(item)
        raw_cid = str(w_copy.get("character_id") or "").strip()
        if raw_cid.lower() in ("player", "user"):
            w_copy["character_id"] = persona_char_id or raw_cid
        elif raw_cid:
            w_copy["character_id"] = str(_remap_id(raw_cid, id_remap))
        out.append(w_copy)
    return json.dumps(out)
