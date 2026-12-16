"""Schedule, routine, and appointment cue-line formatting shared by Phase 3 Cognition and Zone 4."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import timedelta
import html

from app.engine.movement import (
    evaluate_appointment_schedule_state,
    evaluate_routine_schedule_state,
    has_live_ongoing_appointment,
    parse_routine_world_timestamp,
)
from app.schemas.actor_identity import is_controlled_actor
from app.schemas.party import (
    AppointmentAttendee,
    AppointmentEntry,
    MovementPlan,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    is_plan_paused_in_party,
)
from app.schemas.world import LocationEdge


def _format_cue_attendees(
    attendees: Sequence[AppointmentAttendee],
    *,
    is_secret: bool,
    character_name_map: Mapping[str, str] | None,
    party_name_map: Mapping[str, str] | None,
    player_label: str,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> str:
    if is_secret:
        return "someone"
    cmap = character_name_map or {}
    pmap = party_name_map or {}
    parts: list[str] = []
    for att in attendees:
        if att.kind == "player" or (
            att.kind == "character"
            and is_controlled_actor(att.id, persona_character_id, player_actor_id)
        ):
            raw = player_label or cmap.get(att.id) or "the player"
        elif att.kind == "party":
            raw = pmap.get(att.id) or "their squad"
        else:
            raw = cmap.get(att.id, att.id)
        escaped = html.escape(raw, quote=False)
        if escaped and escaped not in parts:
            parts.append(escaped)
    return ", ".join(parts) if parts else "attendees"


def format_active_appointment_cue_line(
    plan: MovementPlan | None,
    *,
    current_location_id: str,
    world_timestamp: str | None,
    location_names: Mapping[str, str] | None = None,
    non_secret_reachable_location_ids: set[str] | None = None,
    character_name_map: Mapping[str, str] | None = None,
    party_name_map: Mapping[str, str] | None = None,
    player_label: str = "the player",
    subject_prefix: str = "",
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> str | None:
    """Format waiting, ongoing, or ongoing_partial appointment cue lines with Trap 19 & secret guards."""
    if plan is None or not plan.appointments or not world_timestamp:
        return None
    now_dt = parse_routine_world_timestamp(world_timestamp)
    if now_dt is None:
        return None

    loc_names = location_names or {}
    safe_prefix = html.escape(subject_prefix, quote=False).strip()
    prefix_str = f"{safe_prefix} " if safe_prefix else ""

    def _venue_and_label(appt: AppointmentEntry) -> tuple[bool, str, str]:
        is_sec = bool(
            appt.location_id == SECRET_ROUTINE_LOCATION_SENTINEL
            or (non_secret_reachable_location_ids is not None and appt.location_id not in non_secret_reachable_location_ids)
        )
        if is_sec:
            return True, "a private venue", ""
        venue = html.escape(loc_names.get(appt.location_id, appt.location_id), quote=False)
        lbl = f" ({html.escape(appt.label, quote=False)})" if appt.label else ""
        return False, venue, lbl

    # 1. Live ongoing / ongoing_partial (only when end_requested_at is None per Trap 19)
    for appt in plan.appointments:
        if appt.end_requested_at is not None or appt.status not in ("ongoing", "ongoing_partial"):
            continue
        sched_dt = parse_routine_world_timestamp(appt.scheduled_arrival_at)
        if sched_dt is None:
            continue
        end_dt = sched_dt + timedelta(minutes=int(appt.linger_minutes))
        end_hhmm = f"{end_dt.hour:02d}:{end_dt.minute:02d}"
        is_sec, venue, lbl_clause = _venue_and_label(appt)
        where_clause = f"at {venue}" if current_location_id == appt.location_id else f"relocating together (scheduled at {venue})"
        if appt.status == "ongoing":
            who_str = _format_cue_attendees(
                appt.meeting_with,
                is_secret=is_sec,
                character_name_map=character_name_map,
                party_name_map=party_name_map,
                player_label=player_label,
                player_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
            with_part = f" with {who_str}" if appt.meeting_with else ""
            return f"{prefix_str}In ongoing meeting{lbl_clause}{with_part} {where_clause} (until {end_hhmm}; routines paused)."
        att_set = set(appt.attended_ids)
        present_atts = [a for a in appt.meeting_with if a.key in att_set]
        missing_atts = [a for a in appt.meeting_with if a.key not in att_set]
        present_str = _format_cue_attendees(
            present_atts, is_secret=is_sec, character_name_map=character_name_map, party_name_map=party_name_map, player_label=player_label, player_actor_id=player_actor_id, persona_character_id=persona_character_id
        )
        missing_str = "others" if is_sec else _format_cue_attendees(
            missing_atts, is_secret=False, character_name_map=character_name_map, party_name_map=party_name_map, player_label=player_label, player_actor_id=player_actor_id, persona_character_id=persona_character_id
        )
        return (
            f"{prefix_str}In partial meeting{lbl_clause} with {present_str} {where_clause} "
            f"(awaiting {missing_str}; until {end_hhmm})."
        )

    # 2. Pending & arrived at venue waiting for absent attendees
    for appt in plan.appointments:
        if appt.end_requested_at is not None or appt.status != "pending" or not appt.arrived_at or not appt.meeting_with:
            continue
        if current_location_id != appt.location_id:
            continue
        sched_dt = parse_routine_world_timestamp(appt.scheduled_arrival_at)
        if sched_dt is None:
            continue
        miss_dt = sched_dt + timedelta(minutes=int(appt.grace_minutes))
        if now_dt > miss_dt:
            continue
        is_sec, venue, lbl_clause = _venue_and_label(appt)
        wait_str = _format_cue_attendees(
            appt.meeting_with,
            is_secret=is_sec,
            character_name_map=character_name_map,
            party_name_map=party_name_map,
            player_label=player_label,
            player_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        )
        miss_hhmm = f"{miss_dt.hour:02d}:{miss_dt.minute:02d}"
        return f"{prefix_str}At {venue}{lbl_clause}, waiting for {wait_str} (missed after {miss_hhmm})."
    return None


def _format_routine_schedule_cue_line(
    plan: MovementPlan | None,
    *,
    current_location_id: str,
    world_timestamp: str | None,
    world_edges: Sequence[LocationEdge],
    location_names: Mapping[str, str] | None,
    non_secret_reachable_location_ids: set[str] | None,
    subject_prefix: str,
) -> str | None:
    """Format an upcoming or overdue Mode 2 schedule/appointment cue with strict secret redaction."""
    if (
        plan is None
        or bool(plan.route_stops)
        or plan.mode != "routine"
        or plan.in_transit
        or (not plan.routine_entries and not plan.appointments)
    ):
        return None
    if is_plan_paused_in_party(plan):
        return None

    loc_names = location_names or {}
    is_appt = False
    if world_timestamp:
        cue = evaluate_routine_schedule_state(
            plan,
            current_location_id=current_location_id,
            world_timestamp=world_timestamp,
            edges=world_edges,
            non_secret_reachable_ids=non_secret_reachable_location_ids,
        )
        if cue.cue_kind == "none" or cue.is_at_target_room:
            return None
        cue_kind = cue.cue_kind
        target_loc_id = cue.target_location_id
        target_time = cue.target_time or ""
        label = cue.label
        dep_hhmm = cue.intended_departure_time
        late_mins = cue.late_by_minutes
        approaching_mins = cue.approaching_minutes
        is_secret = cue.is_secret_target
        is_appt = cue.is_appointment
    elif plan.late_by_minutes > 0 and plan.delayed_target_time and not has_live_ongoing_appointment(plan):
        raw_loc = plan.delayed_target_location_id
        is_secret = bool(
            not raw_loc
            or raw_loc == SECRET_ROUTINE_LOCATION_SENTINEL
            or (
                non_secret_reachable_location_ids is not None
                and raw_loc not in non_secret_reachable_location_ids
            )
        )
        cue_kind = "overdue"
        target_loc_id = None if is_secret else raw_loc
        target_time = plan.delayed_target_time
        label = None if is_secret else plan.delayed_label
        dep_hhmm = plan.intended_departure_time
        late_mins = plan.late_by_minutes
        approaching_mins = None
    else:
        return None

    safe_prefix = html.escape(subject_prefix, quote=False)
    kind_tag = "Appointment — " if is_appt else ""
    if is_secret or not target_loc_id:
        dest_obj = f"{kind_tag}an urgent engagement — due by {target_time}"
        dest_late = f"{kind_tag}an urgent engagement"
    else:
        loc_label = html.escape(loc_names.get(target_loc_id, target_loc_id), quote=False)
        safe_label = html.escape(label, quote=False) if label else None
        if safe_label:
            dest_obj = f"{kind_tag}{safe_label} at {loc_label} — due by {target_time}"
            dest_late = f"{kind_tag}{safe_label} at {loc_label}"
        else:
            dest_obj = f"{kind_tag}Go to {loc_label} — due by {target_time}"
            dest_late = f"{kind_tag}{loc_label}"

    if cue_kind == "upcoming":
        dep_hint = (
            "departing now"
            if (approaching_mins is not None and approaching_mins <= 0)
            else f"depart in ~{approaching_mins}m"
        )
        dep_time_suffix = f" (leave by {dep_hhmm}, {dep_hint})" if dep_hhmm else f" ({dep_hint})"
        return f"{safe_prefix} {dest_obj}{dep_time_suffix}."

    dep_clause = f", intended departure {dep_hhmm}" if dep_hhmm else ""
    return (
        f"{safe_prefix} Running {late_mins}m late for {dest_late} "
        f"(due by {target_time}{dep_clause})."
    )


def _format_player_party_appointment_reminder(
    plan: MovementPlan | None,
    *,
    current_location_id: str,
    world_timestamp: str | None,
    world_edges: Sequence[LocationEdge],
    location_names: Mapping[str, str] | None,
    non_secret_reachable_location_ids: set[str] | None,
    subject_prefix: str,
    character_name_map: Mapping[str, str] | None = None,
    party_name_map: Mapping[str, str] | None = None,
    player_label: str = "the player",
) -> str | None:
    """Format a non-departing personal appointment reminder for a companion in the player's party."""
    if (
        plan is None
        or bool(plan.route_stops)
        or not plan.appointments
        or plan.status != "paused_in_player_party"
        or not world_timestamp
    ):
        return None
    active_line = format_active_appointment_cue_line(
        plan,
        current_location_id=current_location_id,
        world_timestamp=world_timestamp,
        location_names=location_names,
        non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        character_name_map=character_name_map,
        party_name_map=party_name_map,
        player_label=player_label,
        subject_prefix=subject_prefix,
    )
    if active_line is not None:
        return active_line
    now_dt = parse_routine_world_timestamp(world_timestamp)
    if now_dt is None:
        return None
    cue = evaluate_appointment_schedule_state(
        plan,
        current_location_id=current_location_id,
        now_dt=now_dt,
        edges=world_edges,
        non_secret_reachable_ids=non_secret_reachable_location_ids,
    )
    if cue is None or cue.cue_kind == "none" or cue.is_at_target_room or cue.blocked_reason:
        return None
    loc_names = location_names or {}
    safe_prefix = html.escape(subject_prefix, quote=False)
    if cue.is_secret_target or not cue.target_location_id:
        dest = "a personal engagement"
    else:
        loc_label = html.escape(loc_names.get(cue.target_location_id, cue.target_location_id), quote=False)
        safe_label = html.escape(cue.label, quote=False) if cue.label else None
        dest = f"{safe_label} at {loc_label}" if safe_label else loc_label
    if cue.cue_kind == "upcoming":
        dep_note = f", leave in ~{cue.approaching_minutes}m" if cue.approaching_minutes is not None else ""
        return f"{safe_prefix} {dest} — due by {cue.target_time}{dep_note}."
    return f"{safe_prefix} Running {cue.late_by_minutes}m overdue for {dest} (due by {cue.target_time})."
