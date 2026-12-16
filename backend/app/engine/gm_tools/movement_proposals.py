"""Validation and draft generation for the `propose_movement_plan` GM tool."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
import uuid

from app.db.repos.base import utc_now_iso
from app.db.repository import CantinaRepository
from app.engine.gm_talk import (
    _BranchVisibility,
    is_party_visible_to_gm,
    visible_party_member_ids,
)
from app.engine.gm_tools.definitions import MAX_GM_PROPOSALS_PER_TURN, _facade_attr
from app.engine.gm_tools.movement_queries import (
    _load_unmasked_world_and_leaf,
    _plan_has_secret_stops,
)
from app.engine.movement import compute_shortest_path, is_world_clock_parseable
from app.engine.parties import default_party_name, find_member_party
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.character import CharacterRecord
from app.schemas.gm import (
    GmChapterProposal,
    GmCodexProposal,
    GmMovementPlanAction,
    GmMovementPlanProposalDraft,
    GmMovementProposal,
    GmSourceRef,
)
from app.schemas.party import (
    AppointmentAttendee,
    AppointmentEntry,
    DEFAULT_APPOINTMENT_GRACE_MINUTES,
    DEFAULT_APPOINTMENT_LINGER_MINUTES,
    DEFAULT_DWELL_MINUTES,
    MAX_APPOINTMENT_ATTENDEES,
    MAX_APPOINTMENT_GRACE_MINUTES,
    MAX_APPOINTMENT_LINGER_MINUTES,
    MAX_DWELL_MINUTES,
    MAX_UNIT_SPEED_MODIFIER,
    MIN_APPOINTMENT_GRACE_MINUTES,
    MIN_APPOINTMENT_LINGER_MINUTES,
    MIN_UNIT_SPEED_MODIFIER,
    MovementPlan,
    MovementPlanMode,
    PartyRecord,
    RouteStop,
    RoutineEntry,
    USER_PARTY_MEMBER_ID,
    _collapse_consecutive_route_stops,
    _sort_and_validate_appointments,
    _sort_and_validate_routine_entries,
    format_canonical_world_timestamp,
    format_routine_hhmm,
    parse_canonical_world_timestamp,
    parse_routine_hhmm,
    validate_appointment_windows_no_overlap,
    validate_meeting_with_targets,
)
from app.schemas.turn import CampaignStateBundle
from app.schemas.world import LocationNode


def _curate_proposal_validation_msg(exc: ValueError, fallback: str) -> str:
    lowered = str(exc).lower()
    if "overlap" in lowered:
        return "Appointment windows cannot overlap on the same schedule."
    if "own character" in lowered or "own party" in lowered or "own owner" in lowered:
        return "An appointment cannot list its own owner in meeting_with."
    if "unknown" in lowered:
        return "Selected appointment attendee does not exist in this campaign."
    if "duplicate" in lowered:
        return "Schedule entries cannot contain duplicate times."
    if "grace" in lowered:
        return "Grace period cannot exceed appointment duration."
    if "day" in lowered or "weekday" in lowered:
        return "Routine days_of_week entries must be unique integers 0..6."
    return fallback


def _resolve_allowed_location(token: Any, allowed_locs: dict[str, LocationNode]) -> str | None:
    raw_t = str(token or "").strip()
    if not raw_t:
        return None
    if raw_t in allowed_locs:
        return raw_t
    low = raw_t.casefold()
    for lid in allowed_locs:
        if lid.casefold() == low:
            return lid
    name_hits = [lid for lid, loc in allowed_locs.items() if loc.name.strip().casefold() == low]
    return name_hits[0] if len(name_hits) == 1 else None


def _resolve_movement_unit(
    *,
    unit_kind: str,
    unit_q: str,
    vis: _BranchVisibility,
    raw_parties: list[PartyRecord],
    npc_parties: list[PartyRecord],
    char_records: dict[str, CharacterRecord],
    raw_states: dict[str, Any],
    active_loc_id: str,
    sources: list[GmSourceRef],
) -> tuple[str, str, MovementPlan | None, str | None, str | None, bool, dict[str, Any] | None]:
    if unit_kind == "party":
        ql = unit_q.lower()
        matched_party = next(
            (p for p in npc_parties if p.id.lower() == ql or (p.name and p.name.lower() == ql)),
            None,
        ) or next((p for p in npc_parties if p.name and ql in p.name.lower()), None)
        if matched_party is None:
            return "", "", None, None, None, False, {"status": "validation_error", "error": f"NPC party '{unit_q}' not found on current turn."}
        vis_member_ids = visible_party_member_ids(matched_party, vis)
        u_name = matched_party.name or default_party_name(
            vis_member_ids, {cid: c.name for cid, c in char_records.items()}
        )
        eff_leader_id = (
            matched_party.leader_id
            if matched_party.leader_id in vis_member_ids
            else (vis_member_ids[0] if vis_member_ids else matched_party.leader_id)
        )
        sources.append(GmSourceRef(kind="character", id=eff_leader_id, label=u_name))
        return matched_party.id, u_name, matched_party.movement_plan, None, matched_party.location_id, False, None

    ql = unit_q.lower()
    matched_char = next(
        (c for c in char_records.values() if c.id.lower() == ql or c.name.lower() == ql),
        None,
    ) or next((c for c in char_records.values() if ql in c.name.lower()), None)
    if matched_char is None:
        return "", "", None, None, None, False, {"status": "validation_error", "error": f"Character '{unit_q}' not found in campaign."}
    c_party = find_member_party(raw_parties, matched_char.id)
    party_warning: str | None = None
    if c_party is not None:
        is_player_party = party_contains_controlled_actor(
            c_party.member_ids,
            persona_character_id=vis.persona_character_id,
            active_pov_actor_id=vis.pov_actor_id,
        )
        p_label = "your party" if is_player_party else (c_party.name or "an NPC party")
        party_warning = (
            f"{matched_char.name} is currently in {p_label}; "
            "this personal schedule will remain paused until they leave."
        )
    st = raw_states.get(matched_char.id)
    existing = st.movement_plan if st is not None else None
    unit_loc_id = st.current_location_id if st is not None else active_loc_id
    sources.append(GmSourceRef(kind="character", id=matched_char.id, label=matched_char.name))
    return matched_char.id, matched_char.name, existing, party_warning, unit_loc_id, c_party is not None, None


def _parse_routine_entries_for_proposal(
    raw_entries: Any,
    *,
    allowed_locs: dict[str, LocationNode],
) -> tuple[list[RoutineEntry] | None, dict[str, Any] | None]:
    if not isinstance(raw_entries, list) or not raw_entries:
        return None, None
    parsed: list[RoutineEntry] = []
    rejected_locs: list[str] = []
    for item in raw_entries[:24]:
        if not isinstance(item, dict):
            continue
        raw_loc = item.get("location_id")
        resolved_loc = _resolve_allowed_location(raw_loc, allowed_locs)
        if not resolved_loc:
            rejected_locs.append(str(raw_loc or ""))
            continue
        try:
            hh, mm = parse_routine_hhmm(str(item.get("target_time") or ""))
        except ValueError:
            return None, {
                "status": "validation_error",
                "error": f"Invalid routine target_time '{item.get('target_time')}'; expected HH:MM.",
            }
        lbl = " ".join(str(item.get("label") or "").split())[:120] or None
        raw_days = item.get("days_of_week")
        days_list: list[int] | None = None
        if isinstance(raw_days, list):
            try:
                days_list = [int(d) for d in raw_days]
            except (TypeError, ValueError):
                return None, {"status": "validation_error", "error": "Invalid days_of_week entries; expected integers 0..6."}
        try:
            parsed.append(
                RoutineEntry(
                    target_time=format_routine_hhmm(hh, mm),
                    location_id=resolved_loc,
                    label=lbl,
                    days_of_week=days_list,
                )
            )
        except ValueError as exc:
            return None, {"status": "validation_error", "error": _curate_proposal_validation_msg(exc, "Invalid routine entry.")}
    if rejected_locs:
        return None, {
            "status": "validation_error",
            "error": "One or more routine locations are unknown or locked behind secret passages in Player Mode.",
            "rejected_locations": rejected_locs,
            "available_locations": [{"id": lid, "name": loc.name} for lid, loc in allowed_locs.items()],
        }
    if not parsed:
        return None, {"status": "validation_error", "error": "No valid routine_entries remained after validation."}
    try:
        return _sort_and_validate_routine_entries(parsed), None
    except ValueError as exc:
        return None, {"status": "validation_error", "error": _curate_proposal_validation_msg(exc, "Invalid routine entries schedule.")}


def _parse_meeting_with_for_proposal(
    raw_mw: Any,
    *,
    owner_kind: str,
    owner_id: str,
    char_records: dict[str, CharacterRecord],
    parties: Sequence[PartyRecord],
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[list[AppointmentAttendee], str | None]:
    if not isinstance(raw_mw, list) or not raw_mw:
        return [], None
    parties_by_id = {p.id: p for p in parties}
    owner_excl = (
        {owner_id}
        if owner_kind == "character"
        else (
            {
                m
                for m in parties_by_id[owner_id].member_ids
                if not is_controlled_actor(m, persona_character_id, player_actor_id)
            }
            if owner_id in parties_by_id
            else set()
        )
    )
    eff_player_id = (player_actor_id or "").strip() or (persona_character_id or "").strip() or None
    out: list[AppointmentAttendee] = []
    seen_keys: set[str] = set()
    for raw_item in raw_mw[:MAX_APPOINTMENT_ATTENDEES]:
        kind = ""
        tok = ""
        if isinstance(raw_item, dict):
            kind = str(raw_item.get("kind") or "").strip().lower()
            tok = str(raw_item.get("id") or "").strip()
        else:
            tok = str(raw_item or "").strip()
        if not tok and kind != "player":
            continue
        low = tok.casefold()
        att: AppointmentAttendee | None = None
        if kind == "player" or low in ("player", "user", USER_PARTY_MEMBER_ID.casefold()):
            if eff_player_id:
                att = AppointmentAttendee(kind="character", id=eff_player_id)
            else:
                att = AppointmentAttendee(kind="player", id=USER_PARTY_MEMBER_ID)
        elif kind == "party" or low.startswith("party:") or tok in parties_by_id:
            pid = tok[6:].strip() if low.startswith("party:") else tok
            if pid not in parties_by_id:
                pm = [p for p in parties if (p.name or "").strip().casefold() == pid.casefold()]
                pid = pm[0].id if len(pm) == 1 else pid
            if pid not in parties_by_id:
                return [], f"Unknown appointment attendee party '{tok}'."
            if owner_kind == "party" and pid == owner_id:
                return [], "An appointment cannot list its own party in meeting_with."
            fb = [
                m
                for m in parties_by_id[pid].member_ids
                if m not in owner_excl
                and not is_controlled_actor(m, persona_character_id, player_actor_id)
            ]
            att = AppointmentAttendee(kind="party", id=pid, fallback_member_ids=fb)
        else:
            cid = tok[10:].strip() if low.startswith("character:") else (tok[5:].strip() if low.startswith("char:") else tok)
            if cid not in char_records:
                cm = [c for c in char_records.values() if c.name.strip().casefold() == cid.casefold()]
                cid = cm[0].id if len(cm) == 1 else cid
            if cid not in char_records:
                return [], f"Unknown appointment attendee '{tok}'."
            if owner_kind == "character" and cid == owner_id:
                return [], "An appointment cannot list its own character in meeting_with."
            att = AppointmentAttendee(kind="character", id=cid)
        if att is not None and att.key not in seen_keys:
            seen_keys.add(att.key)
            out.append(att)
    return out, None


def _parse_appointments_for_proposal(
    raw_appts: Any,
    *,
    allowed_locs: dict[str, LocationNode],
    owner_kind: str = "character",
    owner_id: str = "",
    char_records: dict[str, CharacterRecord] | None = None,
    parties: Sequence[PartyRecord] = (),
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[list[AppointmentEntry] | None, dict[str, Any] | None]:
    if not isinstance(raw_appts, list) or not raw_appts:
        return None, None
    parsed: list[AppointmentEntry] = []
    rejected_locs: list[str] = []
    chars_map = char_records or {}
    for item in raw_appts[:24]:
        if not isinstance(item, dict):
            continue
        raw_loc = item.get("location_id")
        resolved_loc = _resolve_allowed_location(raw_loc, allowed_locs)
        if not resolved_loc:
            rejected_locs.append(str(raw_loc or ""))
            continue
        raw_ts = str(item.get("scheduled_arrival_at") or "").strip()
        ts_tuple = parse_canonical_world_timestamp(raw_ts)
        if ts_tuple is None:
            return None, {
                "status": "validation_error",
                "error": f"Invalid appointment scheduled_arrival_at '{raw_ts}'; expected 'YYYY-MM-DD HH:MM'.",
            }
        lbl = " ".join(str(item.get("label") or "").split())[:120] or None
        try:
            linger_val = item.get("linger_minutes")
            linger = max(
                MIN_APPOINTMENT_LINGER_MINUTES,
                min(
                    MAX_APPOINTMENT_LINGER_MINUTES,
                    int(round(float(linger_val if linger_val is not None else DEFAULT_APPOINTMENT_LINGER_MINUTES))),
                ),
            )
        except (TypeError, ValueError):
            linger = DEFAULT_APPOINTMENT_LINGER_MINUTES
        try:
            grace_val = item.get("grace_minutes")
            grace = max(
                MIN_APPOINTMENT_GRACE_MINUTES,
                min(
                    MAX_APPOINTMENT_GRACE_MINUTES,
                    min(linger, int(round(float(grace_val if grace_val is not None else DEFAULT_APPOINTMENT_GRACE_MINUTES)))),
                ),
            )
        except (TypeError, ValueError):
            grace = min(linger, DEFAULT_APPOINTMENT_GRACE_MINUTES)
        mw_list, mw_err = _parse_meeting_with_for_proposal(
            item.get("meeting_with"),
            owner_kind=owner_kind,
            owner_id=owner_id,
            char_records=chars_map,
            parties=parties,
            player_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        )
        if mw_err is not None:
            return None, {"status": "validation_error", "error": mw_err}
        appt_kwargs: dict[str, Any] = {
            "scheduled_arrival_at": format_canonical_world_timestamp(ts_tuple),
            "location_id": resolved_loc,
            "label": lbl,
            "linger_minutes": linger,
            "grace_minutes": grace,
            "meeting_with": mw_list,
        }
        if item.get("id"):
            appt_kwargs["id"] = str(item["id"]).strip()
        try:
            parsed.append(AppointmentEntry(**appt_kwargs))
        except ValueError as exc:
            return None, {"status": "validation_error", "error": _curate_proposal_validation_msg(exc, "Invalid appointment parameters.")}
    if rejected_locs:
        return None, {
            "status": "validation_error",
            "error": "One or more appointment locations are unknown or locked behind secret passages in Player Mode.",
            "rejected_locations": rejected_locs,
            "available_locations": [{"id": lid, "name": loc.name} for lid, loc in allowed_locs.items()],
        }
    if not parsed:
        return None, {"status": "validation_error", "error": "No valid appointments remained after validation."}
    try:
        sorted_appts = _sort_and_validate_appointments(parsed)
        validate_appointment_windows_no_overlap(sorted_appts)
        valid_cids = set(chars_map.keys()) | {
            cid for cid in (player_actor_id, persona_character_id) if cid and cid.strip()
        }
        validate_meeting_with_targets(
            sorted_appts,
            owner_kind="solo" if owner_kind == "character" else "party",
            owner_id=owner_id,
            valid_character_ids=valid_cids,
            valid_party_ids={p.id for p in parties},
        )
        return sorted_appts, None
    except ValueError as exc:
        return None, {"status": "validation_error", "error": _curate_proposal_validation_msg(exc, "Invalid appointment schedule parameters.")}


def _parse_route_stops_for_proposal(
    args: dict[str, Any],
    *,
    dwell: int,
    allowed_locs: dict[str, LocationNode],
    fallback_from_entries: bool = False,
) -> tuple[list[RouteStop] | None, dict[str, Any] | None]:
    raw_stops = args.get("route_stops")
    raw_targets = args.get("target_location_ids")
    parsed_stops: list[RouteStop] = []
    rejected_locs: list[str] = []

    if isinstance(raw_stops, list) and raw_stops:
        for item in raw_stops[:16]:
            if not isinstance(item, dict):
                continue
            raw_loc = item.get("location_id")
            rl = _resolve_allowed_location(raw_loc, allowed_locs)
            if not rl:
                rejected_locs.append(str(raw_loc or ""))
                continue
            try:
                linger = max(0, min(MAX_DWELL_MINUTES, int(round(float(item.get("linger_minutes") if item.get("linger_minutes") is not None else dwell)))))
            except (TypeError, ValueError):
                linger = dwell
            lbl = " ".join(str(item.get("label") or "").split())[:120] or None
            parsed_stops.append(RouteStop(location_id=rl, label=lbl, linger_minutes=linger))
    else:
        raw_entries = args.get("routine_entries")
        candidate_tokens: list[Any] = (
            list(raw_targets)
            if isinstance(raw_targets, list) and raw_targets
            else (
                [e.get("location_id") for e in raw_entries if isinstance(e, dict)]
                if fallback_from_entries and isinstance(raw_entries, list)
                else []
            )
        )
        for tok in candidate_tokens[:16]:
            rl = _resolve_allowed_location(tok, allowed_locs)
            if not rl:
                rejected_locs.append(str(tok or ""))
            else:
                parsed_stops.append(RouteStop(location_id=rl, linger_minutes=dwell))

    if rejected_locs:
        return None, {
            "status": "validation_error",
            "error": "One or more waypoints are unknown or locked behind secret passages in Player Mode.",
            "rejected_locations": rejected_locs,
            "available_locations": [{"id": lid, "name": loc.name} for lid, loc in allowed_locs.items()],
        }
    collapsed = _collapse_consecutive_route_stops(parsed_stops)
    return (collapsed or None), None


def _build_validated_set_draft(
    args: dict[str, Any],
    *,
    unit_kind: str,
    unit_id: str,
    unit_name: str,
    eff_mode: MovementPlanMode,
    clock_parseable: bool,
    speed: float,
    dwell: int,
    loop: bool,
    depart_next_turn: bool,
    rationale: str,
    allowed_locs: dict[str, LocationNode],
    edges: Sequence[Any],
    active_loc_id: str,
    unit_location_id: str | None,
    is_in_party: bool,
    is_in_transit: bool,
    char_records: dict[str, CharacterRecord] | None = None,
    parties: Sequence[PartyRecord] = (),
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[GmMovementPlanProposalDraft | None, dict[str, Any] | None]:
    has_raw_routine = isinstance(args.get("routine_entries"), list) and len(args.get("routine_entries") or []) > 0
    has_raw_appts = isinstance(args.get("appointments"), list) and len(args.get("appointments") or []) > 0
    has_raw_route = bool(args.get("route_stops")) or bool(args.get("target_location_ids"))
    if has_raw_appts and not clock_parseable:
        return None, {"status": "validation_error", "error": "One-time appointments require a parseable world clock (YYYY-MM-DD HH:MM)."}

    routine_entries: list[RoutineEntry] = []
    if has_raw_routine and clock_parseable:
        parsed_r, err_r = _parse_routine_entries_for_proposal(args.get("routine_entries"), allowed_locs=allowed_locs)
        if err_r is not None:
            return None, err_r
        routine_entries = parsed_r or []

    appointments: list[AppointmentEntry] = []
    if has_raw_appts and clock_parseable:
        parsed_a, err_a = _parse_appointments_for_proposal(
            args.get("appointments"),
            allowed_locs=allowed_locs,
            owner_kind=unit_kind,
            owner_id=unit_id,
            char_records=char_records,
            parties=parties,
            player_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        )
        if err_a is not None:
            return None, err_a
        appointments = parsed_a or []

    route_stops: list[RouteStop] = []
    if has_raw_route or (eff_mode == "manual" and has_raw_routine):
        parsed_s, err_s = _parse_route_stops_for_proposal(
            args, dwell=dwell, allowed_locs=allowed_locs, fallback_from_entries=(not has_raw_route and eff_mode == "manual"),
        )
        if err_s is not None:
            return None, err_s
        route_stops = parsed_s or []

    if not routine_entries and not appointments and not route_stops:
        if eff_mode == "routine":
            return None, {
                "status": "validation_error",
                "error": "Mode 2 clock schedule proposals require non-empty `routine_entries` or `appointments`.",
            }
        return None, {"status": "validation_error", "error": "Route proposals require non-empty `route_stops` or `target_location_ids`."}

    target_ids = [s.location_id for s in route_stops]
    eff_loop = bool(loop and len(set(target_ids)) >= 2)
    final_mode: MovementPlanMode = "manual" if route_stops else "routine"
    eff_depart_next_turn = False
    if (
        depart_next_turn
        and route_stops
        and not is_in_party
        and not is_in_transit
        and unit_location_id == active_loc_id
        and not (route_stops[0].location_id == unit_location_id and route_stops[0].linger_minutes > 0)
    ):
        next_target = (
            route_stops[0].location_id
            if route_stops[0].location_id != unit_location_id
            else next((s.location_id for s in route_stops if s.location_id != unit_location_id), None)
        )
        if next_target is not None:
            path_res = compute_shortest_path(
                unit_location_id,
                next_target,
                edges,
                unit_speed_modifier=speed,
            )
            eff_depart_next_turn = bool(path_res is not None and len(path_res[0]) >= 2)
    return (
        GmMovementPlanProposalDraft(
            unit_kind=unit_kind,  # type: ignore[arg-type]
            unit_id=unit_id,
            unit_name=unit_name,
            action="set",
            mode=final_mode,
            target_location_ids=target_ids,
            route_stops=route_stops,
            routine_entries=routine_entries,
            appointments=appointments,
            loop=eff_loop,
            dwell_minutes=dwell,
            unit_speed_modifier=speed,
            depart_next_turn=eff_depart_next_turn,
            mirror_to_attendees=bool(args.get("mirror_to_attendees", True)),
            rationale=rationale,
        ),
        None,
    )


def _build_clear_movement_draft(
    *,
    unit_kind: str,
    unit_id: str,
    unit_name: str,
    action: GmMovementPlanAction,
    existing_raw_plan: MovementPlan | None,
    clock_parseable: bool,
    rationale: str,
) -> GmMovementPlanProposalDraft:
    if action == "clear_route":
        has_clock_layer = bool(
            existing_raw_plan is not None
            and (existing_raw_plan.routine_entries or existing_raw_plan.appointments)
        )
        clear_mode: MovementPlanMode = (
            "routine" if has_clock_layer else ("routine" if clock_parseable else "manual")
        )
    elif action == "clear_routine":
        clear_mode = (
            "routine"
            if (existing_raw_plan is not None and existing_raw_plan.appointments and not existing_raw_plan.route_stops)
            else "manual"
        )
    else:
        clear_mode = (
            existing_raw_plan.mode
            if existing_raw_plan is not None
            else ("routine" if clock_parseable else "manual")
        )
    return GmMovementPlanProposalDraft(
        unit_kind=unit_kind,  # type: ignore[arg-type]
        unit_id=unit_id,
        unit_name=unit_name,
        action=action,
        mode=clear_mode,
        rationale=rationale,
    )


def _filter_visible_movement_context(
    bundle: CampaignStateBundle,
    raw_parties: list[PartyRecord],
    vis: _BranchVisibility,
) -> tuple[dict[str, CharacterRecord], list[PartyRecord], list[PartyRecord]]:
    visible_char_records = {cid: c for cid, c in bundle.character_records.items() if cid in vis.visible_character_ids}
    p_cid, pov_cid = vis.persona_character_id, vis.pov_actor_id
    visible_raw_parties = [
        p for p in raw_parties
        if party_contains_controlled_actor(p.member_ids, persona_character_id=p_cid, active_pov_actor_id=pov_cid) or is_party_visible_to_gm(p, vis)
    ]
    npc_parties = [
        p for p in visible_raw_parties
        if not party_contains_controlled_actor(p.member_ids, persona_character_id=p_cid, active_pov_actor_id=pov_cid)
    ]
    return visible_char_records, visible_raw_parties, npc_parties


def _coerce_set_mode_and_scalars(
    args: dict[str, Any],
    *,
    clock_parseable: bool,
    validation_warning: str | None,
) -> tuple[MovementPlanMode, float, int, str | None]:
    has_routine_arg = isinstance(args.get("routine_entries"), list) and len(args.get("routine_entries") or []) > 0
    has_appt_arg = isinstance(args.get("appointments"), list) and len(args.get("appointments") or []) > 0
    has_route_arg = (
        isinstance(args.get("route_stops"), list) and len(args.get("route_stops") or []) > 0
    ) or (
        isinstance(args.get("target_location_ids"), list) and len(args.get("target_location_ids") or []) > 0
    )
    default_mode: MovementPlanMode = (
        "manual" if has_route_arg and not has_routine_arg and not has_appt_arg else ("routine" if clock_parseable else "manual")
    )
    req_mode_raw = str(args.get("mode") or default_mode).strip().lower()
    eff_mode: MovementPlanMode = "manual" if req_mode_raw == "manual" else "routine"
    if eff_mode == "routine" and not clock_parseable:
        eff_mode = "manual"
        clock_warn = "Custom/unparseable calendar: converted clock routine proposal to ordered route stops."
        validation_warning = f"{validation_warning} {clock_warn}".strip() if validation_warning else clock_warn
    try:
        speed = round(
            max(MIN_UNIT_SPEED_MODIFIER, min(MAX_UNIT_SPEED_MODIFIER, float(args.get("unit_speed_modifier") or 1.0))),
            2,
        )
    except (TypeError, ValueError):
        speed = 1.0
    try:
        dwell = max(0, min(MAX_DWELL_MINUTES, int(round(float(args.get("dwell_minutes") or DEFAULT_DWELL_MINUTES)))))
    except (TypeError, ValueError):
        dwell = DEFAULT_DWELL_MINUTES
    return eff_mode, speed, dwell, validation_warning


def _tool_propose_movement_plan(
    repo: CantinaRepository,
    *,
    bundle: CampaignStateBundle,
    vis: _BranchVisibility,
    args: dict[str, Any],
    emitted_proposals: list[GmCodexProposal | GmMovementProposal | GmChapterProposal],
) -> tuple[dict[str, Any], list[GmSourceRef], GmMovementProposal | None]:
    sources: list[GmSourceRef] = []
    max_props = int(_facade_attr("MAX_GM_PROPOSALS_PER_TURN", MAX_GM_PROPOSALS_PER_TURN))
    if len(emitted_proposals) >= max_props:
        return (
            {"status": "limit_reached", "error": f"Maximum of {max_props} proposals per turn reached."},
            sources,
            None,
        )

    full_locs, edges, active_loc_id, raw_snap, raw_states, reachable_ids = (
        _load_unmasked_world_and_leaf(repo, bundle=bundle, vis=vis)
    )
    allowed_locs = {loc.id: loc for loc in full_locs if vis.unlock_lore or loc.id in reachable_ids}
    visible_char_records, visible_raw_parties, npc_parties = _filter_visible_movement_context(
        bundle, list(raw_snap.parties or []), vis
    )

    unit_kind = str(args.get("unit_kind") or "").strip().lower()
    unit_q = str(args.get("unit_id_or_name") or "").strip()
    action_raw = str(args.get("action") or "set").strip().lower()
    if unit_kind not in ("party", "character"):
        return {"status": "validation_error", "error": "unit_kind must be 'party' or 'character'."}, sources, None
    if not unit_q or is_controlled_actor(unit_q, vis.persona_character_id, vis.pov_actor_id):
        return {"status": "validation_error", "error": "Must name a valid NPC party or solo character."}, sources, None
    if action_raw not in ("set", "clear", "clear_route", "clear_routine", "clear_appointments"):
        action_raw = "set"
    action: GmMovementPlanAction = action_raw  # type: ignore[assignment]

    unit_id, unit_name, existing_raw_plan, party_warning, unit_location_id, is_in_party, unit_err = _resolve_movement_unit(
        unit_kind=unit_kind,
        unit_q=unit_q,
        vis=vis,
        raw_parties=visible_raw_parties,
        npc_parties=npc_parties,
        char_records=visible_char_records,
        raw_states=raw_states,
        active_loc_id=active_loc_id,
        sources=sources,
    )
    if unit_err is not None:
        return unit_err, sources, None

    has_hidden = (not vis.unlock_lore) and _plan_has_secret_stops(
        existing_raw_plan, non_secret_reachable_ids=reachable_ids
    )
    rationale = " ".join(str(args.get("rationale") or "").split())[:400]
    clock_parseable = is_world_clock_parseable(raw_snap.world_timestamp)
    validation_warning: str | None = party_warning

    if action in ("clear", "clear_route", "clear_routine", "clear_appointments"):
        draft = _build_clear_movement_draft(
            unit_kind=unit_kind,
            unit_id=unit_id,
            unit_name=unit_name,
            action=action,
            existing_raw_plan=existing_raw_plan,
            clock_parseable=clock_parseable,
            rationale=rationale,
        )
    else:
        eff_mode, speed, dwell, validation_warning = _coerce_set_mode_and_scalars(
            args,
            clock_parseable=clock_parseable,
            validation_warning=validation_warning,
        )
        loop = bool(args.get("loop", False))
        depart_next_turn = bool(args.get("depart_next_turn", False))

        maybe_draft, err_payload = _build_validated_set_draft(
            args,
            unit_kind=unit_kind,
            unit_id=unit_id,
            unit_name=unit_name,
            eff_mode=eff_mode,
            clock_parseable=clock_parseable,
            speed=speed,
            dwell=dwell,
            loop=loop,
            depart_next_turn=depart_next_turn,
            rationale=rationale,
            allowed_locs=allowed_locs,
            edges=edges,
            active_loc_id=active_loc_id,
            unit_location_id=unit_location_id,
            is_in_party=is_in_party,
            is_in_transit=bool(existing_raw_plan and existing_raw_plan.in_transit),
            char_records=visible_char_records,
            parties=visible_raw_parties,
            player_actor_id=vis.pov_actor_id,
            persona_character_id=vis.persona_character_id,
        )
        if err_payload is not None or maybe_draft is None:
            return err_payload or {"status": "validation_error", "error": "Invalid movement plan."}, sources, None
        draft = maybe_draft

    mprop = GmMovementProposal(
        id=f"mprop_{uuid.uuid4().hex[:12]}",
        status="pending",
        draft=draft,
        has_hidden_secret_stops=has_hidden,
        validation_warning=validation_warning,
        created_at=utc_now_iso(),
    )
    return (
        {
            "status": "proposal_ready",
            "proposal_id": mprop.id,
            "unit_kind": draft.unit_kind,
            "unit_id": draft.unit_id,
            "unit_name": draft.unit_name,
            "action": draft.action,
            "mode": draft.mode,
            "has_hidden_secret_stops": has_hidden,
            "validation_warning": validation_warning,
            "note": (
                "Editable movement plan confirmation card is ready for the player. "
                "It is NOT applied until they click Confirm."
            ),
        },
        sources,
        mprop,
    )
