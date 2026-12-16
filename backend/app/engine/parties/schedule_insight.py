"""Two-tier passive schedule insight formatting, redaction, and Zone 4 scoping."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, time, timedelta
import html
import re

from app.engine.movement import parse_routine_world_timestamp
from app.engine.parties.lifecycle import (
    find_member_party,
    is_character_mentioned_word_bounded,
)
from app.schemas.actor_identity import party_contains_controlled_actor
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, CognitionBlock
from app.schemas.party import (
    AppointmentEntry,
    MovementPlan,
    PartyRecord,
    RoutineEntry,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    format_routine_hhmm,
    parse_canonical_world_timestamp,
    parse_routine_hhmm,
)
from app.schemas.turn import PreTurnAnalysis

_MAX_ROUTE_STOPS_TIER2 = 4
_MAX_APPOINTMENTS_TIER2 = 4
_MAX_TODAY_ROUTINE_TIER2 = 6
_MAX_WEEKLY_GROUPS_TIER2 = 4
_WEEKDAY_ABBR = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_CLOCK_RE = re.compile(r"\b\d{1,2}:\d{2}\b")
_COG_SCHEDULE_PHRASES: tuple[str, ...] = (
    "schedule",
    "routine",
    "appointment",
    "my shift",
    "work shift",
    "on shift",
    "off work",
    "my plans",
    "later today",
    "tomorrow",
    "tonight",
    "private business",
    "undisclosed business",
    "itinerary",
    "timetable",
    "patrol",
)


def _is_secret_location(
    location_id: str | None,
    non_secret_reachable_ids: set[str] | None,
) -> bool:
    if not location_id or location_id == SECRET_ROUTINE_LOCATION_SENTINEL:
        return True
    return non_secret_reachable_ids is not None and location_id not in non_secret_reachable_ids


def _format_place(
    location_id: str | None,
    label: str | None,
    location_names: Mapping[str, str],
    non_secret_reachable_ids: set[str] | None,
) -> str:
    if _is_secret_location(location_id, non_secret_reachable_ids):
        return "private/undisclosed business"
    assert location_id is not None
    loc_str = html.escape(location_names.get(location_id, location_id), quote=False)
    safe_lbl = html.escape(" ".join(str(label).split()), quote=False) if label else None
    return f"{safe_lbl} at {loc_str}" if safe_lbl else loc_str


def _sanitize_blocked_reason(
    plan: MovementPlan,
    non_secret_reachable_ids: set[str] | None,
) -> str | None:
    if plan.status != "blocked":
        return None
    has_secret = (
        any(_is_secret_location(s.location_id, non_secret_reachable_ids) for s in plan.route_stops)
        or any(_is_secret_location(a.location_id, non_secret_reachable_ids) for a in plan.appointments)
        or any(_is_secret_location(r.location_id, non_secret_reachable_ids) for r in plan.routine_entries)
        or (
            bool(plan.delayed_target_location_id)
            and _is_secret_location(plan.delayed_target_location_id, non_secret_reachable_ids)
        )
    )
    raw = " ".join(str(plan.status_reason or "").replace("\r", " ").replace("\n", " ").split()).strip()
    if has_secret or "Target location '" in raw or not raw:
        return "Route currently blocked"
    return html.escape(raw[:120], quote=False)


def _parse_now(world_timestamp: str | None) -> datetime | None:
    return parse_routine_world_timestamp(world_timestamp) if world_timestamp else None


def _entry_matches_weekday(entry: RoutineEntry, weekday: int) -> bool:
    return entry.days_of_week is None or weekday in entry.days_of_week


def _find_current_routine_slot(
    entries: Sequence[RoutineEntry],
    now_dt: datetime,
) -> RoutineEntry | None:
    """Return the most recent matching routine entry at or before now_dt across a 7-day lookback."""
    today = now_dt.date()
    for day_offset in range(8):
        cand_date = today - timedelta(days=day_offset)
        weekday = cand_date.weekday()
        for entry in reversed(entries):
            if not _entry_matches_weekday(entry, weekday):
                continue
            hh, mm = parse_routine_hhmm(entry.target_time)
            if datetime.combine(cand_date, time(hh, mm)) <= now_dt:
                return entry
    return None


def _find_next_routine_occurrence(
    entries: Sequence[RoutineEntry],
    now_dt: datetime,
) -> tuple[datetime, RoutineEntry] | None:
    today = now_dt.date()
    for day_offset in range(8):
        cand_date = today + timedelta(days=day_offset)
        weekday = cand_date.weekday()
        for entry in entries:
            if not _entry_matches_weekday(entry, weekday):
                continue
            hh, mm = parse_routine_hhmm(entry.target_time)
            cand_dt = datetime.combine(cand_date, time(hh, mm))
            if cand_dt > now_dt:
                return cand_dt, entry
    return None


def _format_relative_dt(dt: datetime, now_dt: datetime) -> str:
    hhmm = format_routine_hhmm(dt.hour, dt.minute)
    if dt.date() == now_dt.date():
        return f"Today {hhmm}"
    if dt.date() == now_dt.date() + timedelta(days=1):
        return f"Tomorrow {hhmm}"
    return f"{dt.strftime('%Y-%m-%d')} ({_WEEKDAY_ABBR[dt.weekday()]}) {hhmm}"


def _active_route_stops(plan: MovementPlan) -> list:
    if not plan.route_stops or plan.status == "arrived":
        return []
    n = len(plan.route_stops)
    if plan.loop:
        idx = plan.target_index % n
        return list(plan.route_stops[idx:]) + list(plan.route_stops[:idx])
    if plan.target_index < 0 or plan.target_index >= n:
        return []
    return list(plan.route_stops[plan.target_index:])


def _classify_appointments(
    plan: MovementPlan,
    now_dt: datetime | None,
) -> tuple[list[tuple[AppointmentEntry, datetime, datetime]], list[tuple[str, AppointmentEntry, datetime]]]:
    """Return (lingering_active, upcoming_or_overdue) appointments relative to now_dt."""
    if now_dt is None or not plan.appointments:
        return [], []
    lingering: list[tuple[AppointmentEntry, datetime, datetime]] = []
    pending: list[tuple[str, AppointmentEntry, datetime]] = []
    for appt in plan.appointments:
        if appt.end_requested_at is not None:
            continue
        sched_dt = parse_canonical_world_timestamp(appt.scheduled_arrival_at)
        if sched_dt is None:
            continue
        miss_dt = sched_dt + timedelta(minutes=int(appt.grace_minutes))
        if appt.status in ("ongoing", "ongoing_partial") or appt.arrived_at:
            ref_str = appt.started_at or appt.arrived_at
            arr_dt = parse_canonical_world_timestamp(ref_str) if ref_str else None
            anchor = max(sched_dt, arr_dt) if arr_dt is not None else sched_dt
            complete_dt = anchor + timedelta(minutes=int(appt.linger_minutes))
            if now_dt < complete_dt or appt.status in ("ongoing", "ongoing_partial"):
                lingering.append((appt, sched_dt, complete_dt))
            continue
        if now_dt > miss_dt:
            continue
        kind = "overdue" if now_dt > sched_dt else "upcoming"
        pending.append((kind, appt, sched_dt))
    return lingering, pending


def _has_applicable_schedule(plan: MovementPlan | None, now_dt: datetime | None) -> bool:
    if plan is None:
        return False
    if _active_route_stops(plan):
        return True
    if now_dt is None:
        return False
    lingering, pending = _classify_appointments(plan, now_dt)
    return bool(lingering or pending or plan.routine_entries)


def _format_days_label(days: tuple[int, ...] | None) -> str:
    if days is None:
        return "Daily"
    if days == (0, 1, 2, 3, 4):
        return "Mon–Fri"
    if days == (5, 6):
        return "Sat–Sun"
    return "/".join(_WEEKDAY_ABBR[d] for d in days)


def _build_status_tags(
    plan: MovementPlan,
    *,
    paused_note: str | None,
    non_secret_reachable_ids: set[str] | None,
) -> str:
    tags: list[str] = []
    if paused_note:
        tags.append(html.escape(paused_note, quote=False))
    if plan.in_transit:
        tags.append("in transit")
    blocked_reason = _sanitize_blocked_reason(plan, non_secret_reachable_ids)
    if blocked_reason:
        tags.append(f"Blocked: {blocked_reason}")
    return f" [{' | '.join(tags)}]" if tags else ""


def _format_tier1_plan(
    plan: MovementPlan,
    *,
    heading: str,
    current_location_id: str,
    now_dt: datetime | None,
    location_names: Mapping[str, str],
    non_secret_reachable_ids: set[str] | None,
    paused_note: str | None = None,
) -> list[str]:
    tag_suffix = _build_status_tags(
        plan, paused_note=paused_note, non_secret_reachable_ids=non_secret_reachable_ids
    )
    route_stops = _active_route_stops(plan)
    lingering, pending_appts = _classify_appointments(plan, now_dt)

    current_part = ""
    if route_stops:
        first_place = _format_place(
            route_stops[0].location_id, route_stops[0].label, location_names, non_secret_reachable_ids
        )
        extra = f" (+{len(route_stops) - 1} more)" if len(route_stops) > 1 else ""
        loop_note = ", patrol loop" if plan.loop else ""
        current_part = f"Active route -> {first_place}{extra}{loop_note}"
    elif lingering:
        appt, _, complete_dt = lingering[0]
        place = _format_place(appt.location_id, appt.label, location_names, non_secret_reachable_ids)
        tag = "Ongoing (partial) meeting" if appt.status == "ongoing_partial" else ("Ongoing meeting" if appt.status == "ongoing" else "At appointment")
        current_part = f"{tag}: {place} (until {format_routine_hhmm(complete_dt.hour, complete_dt.minute)})"
    elif now_dt is not None and plan.routine_entries and not plan.in_transit and not paused_note:
        cur_entry = _find_current_routine_slot(plan.routine_entries, now_dt)
        if cur_entry is not None and cur_entry.location_id == current_location_id:
            place = _format_place(
                cur_entry.location_id, cur_entry.label, location_names, non_secret_reachable_ids
            )
            current_part = f"Current slot: {place} (since {cur_entry.target_time})"

    next_items: list[str] = []
    if pending_appts and now_dt is not None:
        kind, appt, sched_dt = pending_appts[0]
        place = _format_place(appt.location_id, appt.label, location_names, non_secret_reachable_ids)
        overdue_tag = " (overdue)" if kind == "overdue" else ""
        next_items.append(f"Appointment {_format_relative_dt(sched_dt, now_dt)}: {place}{overdue_tag}")
    if now_dt is not None and plan.routine_entries:
        nxt = _find_next_routine_occurrence(plan.routine_entries, now_dt)
        if nxt is not None:
            nxt_dt, nxt_entry = nxt
            place = _format_place(
                nxt_entry.location_id, nxt_entry.label, location_names, non_secret_reachable_ids
            )
            next_items.append(f"Routine {_format_relative_dt(nxt_dt, now_dt)}: {place}")

    safe_heading = html.escape(heading, quote=False)
    lines: list[str] = []
    if current_part:
        lines.append(f"- {safe_heading}{tag_suffix}: {current_part}")
        if next_items:
            lines.append(f"  Next: {'; '.join(next_items[:2])}")
    elif next_items:
        lines.append(f"- {safe_heading}{tag_suffix}: Next — {'; '.join(next_items[:2])}")
    return lines


def _format_tier2_plan(
    plan: MovementPlan,
    *,
    heading: str,
    current_location_id: str,
    now_dt: datetime | None,
    location_names: Mapping[str, str],
    non_secret_reachable_ids: set[str] | None,
    paused_note: str | None = None,
    compact_weekly: bool = False,
) -> list[str]:
    tag_suffix = _build_status_tags(
        plan, paused_note=paused_note, non_secret_reachable_ids=non_secret_reachable_ids
    )
    body: list[str] = []
    route_stops = _active_route_stops(plan)
    if route_stops:
        shown = [
            f"{_format_place(s.location_id, s.label, location_names, non_secret_reachable_ids)}"
            f"{f' ({s.linger_minutes}m)' if s.linger_minutes else ''}"
            for s in route_stops[:_MAX_ROUTE_STOPS_TIER2]
        ]
        overflow = (
            f" (+{len(route_stops) - _MAX_ROUTE_STOPS_TIER2} more stops)"
            if len(route_stops) > _MAX_ROUTE_STOPS_TIER2
            else ""
        )
        loop_tag = " [patrol loop]" if plan.loop else ""
        body.append(f"  * Active Route{loop_tag}: {' -> '.join(shown)}{overflow}")

    lingering, pending_appts = _classify_appointments(plan, now_dt)
    if lingering and now_dt is not None:
        appt, _, complete_dt = lingering[0]
        place = _format_place(appt.location_id, appt.label, location_names, non_secret_reachable_ids)
        tag = "Ongoing (partial) meeting" if appt.status == "ongoing_partial" else ("Ongoing meeting" if appt.status == "ongoing" else "Current Appointment")
        body.append(
            f"  * {tag}: {place} (until {format_routine_hhmm(complete_dt.hour, complete_dt.minute)})"
        )
    if pending_appts and now_dt is not None:
        appt_parts = [
            f"{_format_relative_dt(sched_dt, now_dt)}: "
            f"{_format_place(a.location_id, a.label, location_names, non_secret_reachable_ids)}"
            f"{' (overdue)' if kind == 'overdue' else ''}"
            for kind, a, sched_dt in pending_appts[:_MAX_APPOINTMENTS_TIER2]
        ]
        if len(pending_appts) > _MAX_APPOINTMENTS_TIER2:
            appt_parts.append(f"(+{len(pending_appts) - _MAX_APPOINTMENTS_TIER2} more)")
        body.append(f"  * Upcoming Appointments: {'; '.join(appt_parts)}")

    if now_dt is not None and plan.routine_entries:
        cur_entry = (
            _find_current_routine_slot(plan.routine_entries, now_dt)
            if not plan.in_transit and not paused_note
            else None
        )
        today_wd = now_dt.weekday()
        now_hm = (now_dt.hour, now_dt.minute)
        today_parts: list[str] = []
        if cur_entry is not None and cur_entry.location_id == current_location_id:
            place = _format_place(
                cur_entry.location_id, cur_entry.label, location_names, non_secret_reachable_ids
            )
            today_parts.append(f"Now ({cur_entry.target_time}): {place}")
        remaining_today = [
            e
            for e in plan.routine_entries
            if _entry_matches_weekday(e, today_wd) and parse_routine_hhmm(e.target_time) > now_hm
        ]
        for e in remaining_today[:_MAX_TODAY_ROUTINE_TIER2]:
            place = _format_place(e.location_id, e.label, location_names, non_secret_reachable_ids)
            today_parts.append(f"{e.target_time} {place}")
        if len(remaining_today) > _MAX_TODAY_ROUTINE_TIER2:
            today_parts.append(f"(+{len(remaining_today) - _MAX_TODAY_ROUTINE_TIER2} more)")
        if today_parts:
            body.append(f"  * Today ({_WEEKDAY_ABBR[today_wd]}): {'; '.join(today_parts)}")

        grouped: dict[tuple[int, ...] | None, list[str]] = {}
        for e in plan.routine_entries:
            key = tuple(e.days_of_week) if e.days_of_week is not None else None
            place = _format_place(e.location_id, e.label, location_names, non_secret_reachable_ids)
            grouped.setdefault(key, []).append(f"{e.target_time} {place}")
        # Skip pure Daily group when all entries were already listed as remaining today.
        all_daily_shown = (
            list(grouped.keys()) == [None]
            and len(remaining_today) == len(plan.routine_entries)
            and len(remaining_today) <= _MAX_TODAY_ROUTINE_TIER2
        )
        if not all_daily_shown and not (compact_weekly and today_parts):
            max_groups = 2 if compact_weekly else _MAX_WEEKLY_GROUPS_TIER2
            grp_items = list(grouped.items())
            for days_key, stops in grp_items[:max_groups]:
                shown_stops = "; ".join(stops[:4])
                more = f" (+{len(stops) - 4} more)" if len(stops) > 4 else ""
                body.append(f"  * {_format_days_label(days_key)}: {shown_stops}{more}")
            if len(grp_items) > max_groups:
                body.append(f"  * (+{len(grp_items) - max_groups} more weekday schedules)")

    if not body:
        return []
    safe_heading = html.escape(heading, quote=False)
    return [f"- {safe_heading}{tag_suffix}:", *body]


def render_cognition_schedule_awareness(
    *,
    character_id: str,
    char_party: PartyRecord | None,
    character_state: CharacterStateSnapshot | None,
    active_location_id: str,
    player_label: str,
    world_timestamp: str | None,
    location_names: Mapping[str, str] | None,
    non_secret_reachable_location_ids: set[str] | None,
    expanded: bool,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> str | None:
    """Render Tier 1 (compact) or Tier 2 (expanded bounded) passive schedule awareness for Phase 3."""
    now_dt = _parse_now(world_timestamp)
    loc_names = location_names or {}
    lines: list[str] = []

    if char_party is not None and char_party.location_id == active_location_id:
        if party_contains_controlled_actor(
            char_party.member_ids,
            active_pov_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        ):
            p_plan = character_state.movement_plan if character_state is not None else None
            if _has_applicable_schedule(p_plan, now_dt):
                assert p_plan is not None
                paused = f"Paused while traveling with {player_label}"
                fmt = _format_tier2_plan if expanded else _format_tier1_plan
                lines.extend(
                    fmt(
                        p_plan,
                        heading="Personal Schedule",
                        current_location_id=active_location_id,
                        now_dt=now_dt,
                        location_names=loc_names,
                        non_secret_reachable_ids=non_secret_reachable_location_ids,
                        paused_note=paused,
                    )
                )
        else:
            g_plan = char_party.movement_plan
            if _has_applicable_schedule(g_plan, now_dt):
                assert g_plan is not None
                fmt = _format_tier2_plan if expanded else _format_tier1_plan
                lines.extend(
                    fmt(
                        g_plan,
                        heading=f"Group '{char_party.name or 'Group'}' Schedule",
                        current_location_id=char_party.location_id,
                        now_dt=now_dt,
                        location_names=loc_names,
                        non_secret_reachable_ids=non_secret_reachable_location_ids,
                    )
                )
            if expanded and character_state is not None:
                p_plan = character_state.movement_plan
                if _has_applicable_schedule(p_plan, now_dt):
                    assert p_plan is not None
                    lines.extend(
                        _format_tier2_plan(
                            p_plan,
                            heading="Personal Schedule",
                            current_location_id=active_location_id,
                            now_dt=now_dt,
                            location_names=loc_names,
                            non_secret_reachable_ids=non_secret_reachable_location_ids,
                            paused_note="Paused while traveling with group",
                            compact_weekly=True,
                        )
                    )
    elif character_state is not None:
        p_plan = character_state.movement_plan
        if _has_applicable_schedule(p_plan, now_dt):
            assert p_plan is not None
            fmt = _format_tier2_plan if expanded else _format_tier1_plan
            lines.extend(
                fmt(
                    p_plan,
                    heading="Personal Schedule",
                    current_location_id=character_state.current_location_id,
                    now_dt=now_dt,
                    location_names=loc_names,
                    non_secret_reachable_ids=non_secret_reachable_location_ids,
                )
            )

    if not lines:
        return None
    if expanded:
        return (
            '<schedule_awareness tier="expanded">\n'
            + "\n".join(lines)
            + "\n*(Express times and plans in natural in-world speech suited to the setting rather than reciting a raw timetable; honor your scene goals and privacy.)*\n"
            "</schedule_awareness>"
        )
    return (
        "<schedule_awareness>\n"
        + "\n".join(lines)
        + "\n*(Passive background awareness only; do not bring up timetables or leave the scene unless urgency cues or the scene require it.)*\n"
        "</schedule_awareness>"
    )


def cognition_references_schedule(
    cog: CognitionBlock | None,
    plans: Sequence[MovementPlan | None],
    location_names: Mapping[str, str] | None = None,
    *,
    active_location_id: str | None = None,
    non_secret_reachable_location_ids: set[str] | None = None,
) -> bool:
    """Return True if a character's Phase 3 Cognition explicitly touches schedules, clock times, or non-local stops."""
    if cog is None or cog.skipped:
        return False
    combined = f"{cog.recall or ''}\n{cog.want or ''}\n{cog.plan or ''}".strip().lower()
    if not combined:
        return False
    if any(phrase in combined for phrase in _COG_SCHEDULE_PHRASES) or _CLOCK_RE.search(combined):
        return True
    loc_names = location_names or {}
    for plan in plans:
        if plan is None:
            continue
        stops: list[tuple[str, str | None]] = [
            *((s.location_id, s.label) for s in _active_route_stops(plan)),
            *((a.location_id, a.label) for a in plan.appointments),
            *((r.location_id, r.label) for r in plan.routine_entries),
        ]
        for loc_id, lbl in stops:
            if loc_id == active_location_id or _is_secret_location(
                loc_id, non_secret_reachable_location_ids
            ):
                continue
            for raw_term in (lbl, loc_names.get(loc_id, "")):
                needle = (raw_term or "").strip().lower()
                if len(needle) >= 4 and re.search(
                    rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", combined
                ):
                    return True
    return False


def _select_zone4_relevant_char_ids(
    *,
    present_characters: Sequence[CharacterRecord],
    active_parties: Sequence[PartyRecord],
    active_location_id: str,
    pre_turn: PreTurnAnalysis,
    cogs: Mapping[str, CognitionBlock],
    character_states: Mapping[str, CharacterStateSnapshot] | None,
    location_names: Mapping[str, str],
    non_secret_reachable_location_ids: set[str] | None,
    user_message: str | None,
    addressed_character_ids: set[str] | None,
    departing_party_ids: set[str],
    departing_solo_ids: set[str],
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> set[str]:
    present_ids = {c.id for c in present_characters}
    selected: set[str] = set()

    if pre_turn.party_action is not None and pre_turn.party_action.kind == "invite":
        selected.update(tid for tid in pre_turn.party_action.target_character_ids if tid in present_ids)

    if pre_turn.touches_schedule:
        explicit = {cid for cid in (addressed_character_ids or ()) if cid in present_ids}
        if user_message:
            for ch in present_characters:
                if is_character_mentioned_word_bounded(ch.name, user_message):
                    explicit.add(ch.id)
        if explicit:
            selected.update(explicit)
        else:
            fallback_speakers = list(
                dict.fromkeys(
                    sid
                    for sid in (pre_turn.active_speaker_id, *pre_turn.speaker_order)
                    if sid and sid in present_ids
                )
            )[:2]
            selected.update(fallback_speakers)

    for ch in present_characters:
        c_party = find_member_party(active_parties, ch.id)
        st = character_states.get(ch.id) if character_states else None
        plans: list[MovementPlan | None] = [st.movement_plan if st is not None else None]
        if (
            c_party is not None
            and c_party.location_id == active_location_id
            and not party_contains_controlled_actor(
                c_party.member_ids,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
        ):
            plans.append(c_party.movement_plan)
        if cognition_references_schedule(
            cogs.get(ch.id),
            plans,
            location_names,
            active_location_id=active_location_id,
            non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        ):
            selected.add(ch.id)

    if not pre_turn.touches_schedule:
        filtered: set[str] = set()
        for cid in selected:
            if cid in departing_solo_ids:
                continue
            c_party = find_member_party(active_parties, cid)
            if c_party is not None and c_party.id in departing_party_ids:
                continue
            filtered.add(cid)
        return filtered
    return selected


def render_zone4_schedule_context_block(
    *,
    active_parties: Sequence[PartyRecord],
    active_location_id: str,
    present_characters: Sequence[CharacterRecord],
    pre_turn: PreTurnAnalysis,
    cogs: Mapping[str, CognitionBlock],
    character_states: Mapping[str, CharacterStateSnapshot] | None,
    player_label: str,
    world_timestamp: str | None,
    location_names: Mapping[str, str] | None,
    non_secret_reachable_location_ids: set[str] | None,
    is_narrator: bool = False,
    is_solo: bool = False,
    user_message: str | None = None,
    addressed_character_ids: set[str] | None = None,
    departing_party_ids: set[str] | None = None,
    departing_solo_ids: set[str] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> str | None:
    """Render scoped Zone 4 Tier 2 schedule context strictly for relevant scene characters."""
    if (
        is_narrator
        or is_solo
        or pre_turn.active_speaker_id == "__narrator__"
        or not present_characters
    ):
        return None

    loc_names = location_names or {}
    now_dt = _parse_now(world_timestamp)
    selected_ids = _select_zone4_relevant_char_ids(
        present_characters=present_characters,
        active_parties=active_parties,
        active_location_id=active_location_id,
        pre_turn=pre_turn,
        cogs=cogs,
        character_states=character_states,
        location_names=loc_names,
        non_secret_reachable_location_ids=non_secret_reachable_location_ids,
        user_message=user_message,
        addressed_character_ids=addressed_character_ids,
        departing_party_ids=departing_party_ids or set(),
        departing_solo_ids=departing_solo_ids or set(),
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )
    if not selected_ids:
        return None

    entries_out: list[str] = []
    rendered_npc_party_ids: set[str] = set()
    selected_chars = [c for c in present_characters if c.id in selected_ids]

    for ch in selected_chars:
        st = character_states.get(ch.id) if character_states else None
        c_party = find_member_party(active_parties, ch.id)
        if (
            c_party is not None
            and c_party.location_id == active_location_id
            and not party_contains_controlled_actor(
                c_party.member_ids,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
        ):
            if c_party.id not in rendered_npc_party_ids and _has_applicable_schedule(
                c_party.movement_plan, now_dt
            ):
                assert c_party.movement_plan is not None
                rendered_npc_party_ids.add(c_party.id)
                members_str = ", ".join(
                    c.name for c in selected_chars if c.id in c_party.member_ids
                )
                entries_out.extend(
                    _format_tier2_plan(
                        c_party.movement_plan,
                        heading=f"Group '{c_party.name or 'Group'}' ({members_str})",
                        current_location_id=c_party.location_id,
                        now_dt=now_dt,
                        location_names=loc_names,
                        non_secret_reachable_ids=non_secret_reachable_location_ids,
                    )
                )
            p_plan = st.movement_plan if st is not None else None
            if _has_applicable_schedule(p_plan, now_dt):
                assert p_plan is not None
                entries_out.extend(
                    _format_tier2_plan(
                        p_plan,
                        heading=f"{ch.name}'s Paused Personal Schedule",
                        current_location_id=active_location_id,
                        now_dt=now_dt,
                        location_names=loc_names,
                        non_secret_reachable_ids=non_secret_reachable_location_ids,
                        paused_note="Paused while traveling with group",
                        compact_weekly=True,
                    )
                )
        elif st is not None and _has_applicable_schedule(st.movement_plan, now_dt):
            assert st.movement_plan is not None
            paused_note = (
                f"Paused while traveling with {player_label}"
                if (
                    c_party is not None
                    and c_party.location_id == active_location_id
                    and party_contains_controlled_actor(
                        c_party.member_ids,
                        active_pov_actor_id=player_actor_id,
                        persona_character_id=persona_character_id,
                    )
                )
                else None
            )
            entries_out.extend(
                _format_tier2_plan(
                    st.movement_plan,
                    heading=f"{ch.name}'s Schedule",
                    current_location_id=st.current_location_id,
                    now_dt=now_dt,
                    location_names=loc_names,
                    non_secret_reachable_ids=non_secret_reachable_location_ids,
                    paused_note=paused_note,
                )
            )

    if not entries_out:
        return None
    indented = "\n".join(f"    {ln}" for ln in entries_out)
    return (
        "  <character_schedule_context>\n"
        f"{indented}\n"
        "    PRIVACY & AGENCY: Each schedule is private to its owner/group—other characters do not know it unless spoken aloud.\n"
        "    Honor <character_active_cognition> first: if a character chose to withhold, deflect, or lie about their plans, follow Cognition rather than reciting raw entries. Express plans in natural in-world language.\n"
        "  </character_schedule_context>"
    )
