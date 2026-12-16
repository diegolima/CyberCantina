"""Turn-local spatial trace segments and interval queries for Pass 2 appointment lifecycle."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from app.engine.world_clock import format_world_timestamp, parse_world_timestamp
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import (
    APPOINTMENT_EARLY_START_MINUTES,
    AppointmentAttendee,
    AppointmentEndRequestReason,
    AppointmentEntry,
    MovementEvent,
    MovementEventKind,
    MovementPlan,
    MovementPlanStatus,
    PartyRecord,
)


@dataclass
class AppointmentUnitMeta:
    unit_kind: Literal["party", "solo"]
    unit_id: str
    unit_name: str
    party_id: str | None
    character_id: str | None


def format_appt_desc(appt: AppointmentEntry, location_names: Mapping[str, str]) -> str:
    loc_name = location_names.get(appt.location_id, appt.location_id)
    if appt.label:
        return f"'{appt.label}' at {loc_name} ({appt.scheduled_arrival_at})"
    return f"at {loc_name} ({appt.scheduled_arrival_at})"


def emit_appt_event(
    events: list[MovementEvent],
    meta: AppointmentUnitMeta,
    kind: MovementEventKind,
    from_loc: str,
    to_loc: str,
    note: str,
) -> None:
    events.append(
        MovementEvent(
            unit_kind=meta.unit_kind,
            unit_id=meta.unit_id,
            unit_name=meta.unit_name,
            party_id=meta.party_id,
            character_id=meta.character_id,
            kind=kind,
            from_location_id=from_loc,
            to_location_id=to_loc,
            note=note,
        )
    )


def emit_missed_appt(
    events: list[MovementEvent],
    meta: AppointmentUnitMeta,
    loc: str,
    appt: AppointmentEntry,
    location_names: Mapping[str, str],
    *,
    missing_location: bool = False,
) -> None:
    note = (
        f"{meta.unit_name} missed appointment ({appt.scheduled_arrival_at}): target location no longer exists."
        if missing_location
        else f"{meta.unit_name} missed appointment {format_appt_desc(appt, location_names)}."
    )
    emit_appt_event(events, meta, "appointment_missed", loc, appt.location_id, note)


@dataclass(frozen=True)
class TraceSegment:
    """Contiguous time interval [from_dt, to_dt] where a unit is at location_id or in transit (None)."""

    location_id: str | None
    travel_group: str | None
    from_dt: datetime
    to_dt: datetime


@dataclass
class TraceSink:
    """Mutable collector recording coalesced TraceSegments during Pass 1 ticks."""

    travel_group: str | None = None
    segments: list[TraceSegment] = field(default_factory=list)

    def record(self, location_id: str | None, from_dt: datetime, to_dt: datetime) -> None:
        if to_dt < from_dt:
            return
        if self.segments:
            prev = self.segments[-1]
            if (
                prev.location_id == location_id
                and prev.travel_group == self.travel_group
                and prev.to_dt == from_dt
                and (prev.from_dt < prev.to_dt or from_dt < to_dt)
            ):
                self.segments[-1] = TraceSegment(
                    location_id=location_id,
                    travel_group=self.travel_group,
                    from_dt=prev.from_dt,
                    to_dt=to_dt,
                )
                return
            if (
                prev.location_id == location_id
                and prev.travel_group == self.travel_group
                and prev.from_dt == from_dt
                and prev.to_dt == to_dt
            ):
                return
        self.segments.append(
            TraceSegment(
                location_id=location_id,
                travel_group=self.travel_group,
                from_dt=from_dt,
                to_dt=to_dt,
            )
        )


def appointment_scheduled_dt(appt: AppointmentEntry) -> datetime:
    parsed = parse_world_timestamp(appt.scheduled_arrival_at)
    if parsed is None:
        raise ValueError(f"Invalid appointment timestamp '{appt.scheduled_arrival_at}'.")
    return parsed


def appointment_start_window_dt(appt: AppointmentEntry) -> datetime:
    return appointment_scheduled_dt(appt) - timedelta(minutes=APPOINTMENT_EARLY_START_MINUTES)


def appointment_miss_dt(appt: AppointmentEntry) -> datetime:
    return appointment_scheduled_dt(appt) + timedelta(minutes=int(appt.grace_minutes))


def appointment_end_dt(appt: AppointmentEntry) -> datetime:
    return appointment_scheduled_dt(appt) + timedelta(minutes=int(appt.linger_minutes))


def first_provisionally_live_appt(
    appts: Sequence[AppointmentEntry],
    cur_clock: datetime,
    valid_location_ids: set[str],
    exclude_ids: Collection[str] = (),
    waiting_target_location_id: str | None = None,
) -> tuple[int | None, AppointmentEntry | None]:
    """Return (index, appt) of the earliest appointment not yet finished at cur_clock."""
    for idx, appt in enumerate(appts):
        if appt.id in exclude_ids or appt.end_requested_at is not None or appt.location_id not in valid_location_ids:
            continue
        if appt.status in ("ongoing_partial", "ongoing"):
            if cur_clock < appointment_end_dt(appt):
                return idx, appt
            continue
        if appt.arrived_at is not None:
            if cur_clock < appointment_end_dt(appt):
                return idx, appt
            continue
        if waiting_target_location_id and appt.location_id == waiting_target_location_id:
            if cur_clock < appointment_end_dt(appt):
                return idx, appt
            continue
        if cur_clock <= appointment_miss_dt(appt):
            return idx, appt
    return None, None


def build_constant_trace(
    location_id: str | None,
    from_dt: datetime,
    to_dt: datetime,
    *,
    travel_group: str | None = None,
) -> list[TraceSegment]:
    if to_dt < from_dt:
        to_dt = from_dt
    return [TraceSegment(location_id=location_id, travel_group=travel_group, from_dt=from_dt, to_dt=to_dt)]


def build_player_trace(
    start_location_id: str | None,
    new_location_id: str | None,
    prev_dt: datetime,
    new_dt: datetime,
) -> list[TraceSegment]:
    """Conservative player trace: at start_loc at prev_dt, in transit ('player') over (prev, new), at new_loc at new_dt."""
    eff_start = start_location_id or new_location_id
    eff_new = new_location_id or start_location_id
    if eff_start == eff_new or new_dt <= prev_dt:
        return build_constant_trace(eff_new, prev_dt, max(prev_dt, new_dt), travel_group="player")
    return [
        TraceSegment(location_id=eff_start, travel_group="player", from_dt=prev_dt, to_dt=prev_dt),
        TraceSegment(location_id=None, travel_group="player", from_dt=prev_dt, to_dt=new_dt),
        TraceSegment(location_id=eff_new, travel_group="player", from_dt=new_dt, to_dt=new_dt),
    ]


def segment_at(segments: Sequence[TraceSegment], t: datetime) -> TraceSegment | None:
    """Return the active TraceSegment at instant t."""
    if not segments:
        return None
    first = segments[0]
    if t == first.from_dt and first.from_dt == first.to_dt:
        return first
    for seg in reversed(segments):
        if seg.from_dt <= t <= seg.to_dt:
            return seg
    if t < first.from_dt:
        return TraceSegment(
            location_id=first.location_id,
            travel_group=first.travel_group,
            from_dt=t,
            to_dt=first.from_dt,
        )
    last = segments[-1]
    return TraceSegment(
        location_id=last.location_id,
        travel_group=last.travel_group,
        from_dt=last.to_dt,
        to_dt=t,
    )


def location_at(segments: Sequence[TraceSegment], t: datetime) -> str | None:
    seg = segment_at(segments, t)
    return seg.location_id if seg is not None else None


def is_co_located_at(seg_a: TraceSegment | None, seg_b: TraceSegment | None) -> bool:
    """Return True if both units are at the same room OR traveling in the same travel_group."""
    if seg_a is None or seg_b is None:
        return False
    if seg_a.location_id is not None and seg_b.location_id is not None:
        return seg_a.location_id == seg_b.location_id
    if (
        seg_a.location_id is None
        and seg_b.location_id is None
        and seg_a.travel_group is not None
        and seg_a.travel_group == seg_b.travel_group
    ):
        return True
    return False


def collect_trace_boundaries(
    traces: Sequence[Sequence[TraceSegment]],
    window_start: datetime,
    window_end: datetime,
) -> list[datetime]:
    """Return sorted unique boundary instants across traces clipped to [window_start, window_end]."""
    points: set[datetime] = {window_start, window_end}
    for tr in traces:
        for seg in tr:
            if window_start <= seg.from_dt <= window_end:
                points.add(seg.from_dt)
            if window_start <= seg.to_dt <= window_end:
                points.add(seg.to_dt)
    return sorted(points)


def co_located_intervals(
    trace_a: Sequence[TraceSegment],
    trace_b: Sequence[TraceSegment],
    window_start: datetime,
    window_end: datetime,
) -> list[tuple[datetime, datetime]]:
    """Return merged [start, end] intervals inside [window_start, window_end] where traces are co-located."""
    if window_end < window_start:
        return []
    pts = collect_trace_boundaries([trace_a, trace_b], window_start, window_end)
    spans: list[tuple[datetime, datetime]] = []

    def _push(s: datetime, e: datetime) -> None:
        if spans and spans[-1][1] == s:
            spans[-1] = (spans[-1][0], e)
        else:
            spans.append((s, e))

    for i, t0 in enumerate(pts):
        if is_co_located_at(segment_at(trace_a, t0), segment_at(trace_b, t0)):
            _push(t0, t0)
        if i + 1 < len(pts):
            t1 = pts[i + 1]
            mid = t0 + (t1 - t0) / 2
            if is_co_located_at(segment_at(trace_a, mid), segment_at(trace_b, mid)):
                _push(t0, t1)
    return spans


def first_presence_at(
    trace: Sequence[TraceSegment],
    target_location_id: str,
    window_start: datetime,
    window_end: datetime,
) -> datetime | None:
    """Return earliest timestamp in [window_start, window_end] when unit is stationary at target_location_id."""
    if window_end < window_start:
        return None
    pts = collect_trace_boundaries([trace], window_start, window_end)
    for t in pts:
        if location_at(trace, t) == target_location_id:
            return t
    return None


def resolve_direct_window_and_suspension(
    *,
    plan: MovementPlan,
    current_location_id: str,
    elapsed_minutes: float,
    prev_world_timestamp: str | None,
    new_world_timestamp: str | None,
    new_player_location_id: str | None,
    trace_sink: TraceSink | None,
    defer_lifecycle_to_pass2: bool,
) -> tuple[datetime | None, datetime | None, float, tuple[str, MovementPlan | None, list[MovementEvent]] | None]:
    """Parse direct tick timestamps and hold suspended Route until ongoing appointment end_at."""
    new_dt = parse_world_timestamp(new_world_timestamp)
    prev_dt = parse_world_timestamp(prev_world_timestamp)
    if prev_dt is None and new_dt is not None:
        prev_dt = new_dt - timedelta(minutes=max(0.0, float(elapsed_minutes)))
    elif new_dt is None and prev_dt is not None:
        new_dt = prev_dt + timedelta(minutes=max(0.0, float(elapsed_minutes)))
    if elapsed_minutes <= 0:
        if trace_sink is not None and prev_dt is not None:
            trace_sink.record(None if plan.in_transit else current_location_id, prev_dt, new_dt or prev_dt)
        return prev_dt, new_dt, elapsed_minutes, (current_location_id, plan, [])
    susp_id = plan.route_suspended_by_appointment_id if defer_lifecycle_to_pass2 else None
    if not susp_id or prev_dt is None or new_dt is None:
        return prev_dt, new_dt, elapsed_minutes, None
    susp_appt = next(
        (
            a
            for a in plan.appointments
            if a.id == susp_id and a.status in ("ongoing_partial", "ongoing") and a.end_requested_at is None
        ),
        None,
    )
    if susp_appt is None:
        return prev_dt, new_dt, elapsed_minutes, None
    end_dt = appointment_end_dt(susp_appt)
    if prev_dt >= end_dt:
        return prev_dt, new_dt, elapsed_minutes, None
    loc_or_none = None if plan.in_transit else current_location_id
    if new_dt <= end_dt:
        if trace_sink is not None:
            trace_sink.record(loc_or_none, prev_dt, new_dt)
        hold_status: MovementPlanStatus = (
            "paused_on_scene" if (new_player_location_id and current_location_id == new_player_location_id) else "dwelling"
        )
        held = plan.model_copy(
            update={"status": hold_status, "status_reason": None, "waypoints": plan.waypoints or [current_location_id]}
        )
        return prev_dt, new_dt, 0.0, (current_location_id, held, [])
    if trace_sink is not None:
        trace_sink.record(loc_or_none, prev_dt, end_dt)
    rem_tail = max(0.0, (new_dt - end_dt).total_seconds() / 60.0)
    return end_dt, new_dt, rem_tail, None


def collect_appointment_relevant_unit_keys(
    parties: Sequence[PartyRecord],
    character_states: Mapping[str, CharacterStateSnapshot],
    *,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> set[tuple[Literal["party", "solo"], str]]:
    """Return all (unit_kind, unit_id) pairs that own appointments or appear in meeting_with."""
    relevant: set[tuple[Literal["party", "solo"], str]] = set()
    char_to_party: dict[str, str] = {}
    for party in parties:
        for mid in party.member_ids:
            if not is_controlled_actor(
                mid,
                active_pov_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            ):
                char_to_party[mid] = party.id

    def _scan(okind: Literal["party", "solo"], oid: str, appts: Sequence[AppointmentEntry]) -> None:
        if not appts:
            return
        relevant.add((okind, oid))
        if okind == "solo" and oid in char_to_party:
            relevant.add(("party", char_to_party[oid]))
        for appt in appts:
            for att in appt.meeting_with:
                if att.kind == "party":
                    relevant.add(("party", att.id))
                    for fb in att.fallback_member_ids:
                        if not is_controlled_actor(
                            fb,
                            active_pov_actor_id=player_actor_id,
                            persona_character_id=persona_character_id,
                        ):
                            relevant.add(("solo", fb))
                            if fb in char_to_party:
                                relevant.add(("party", char_to_party[fb]))
                elif att.kind == "character" and not is_controlled_actor(
                    att.id,
                    active_pov_actor_id=player_actor_id,
                    persona_character_id=persona_character_id,
                ):
                    relevant.add(("solo", att.id))
                    if att.id in char_to_party:
                        relevant.add(("party", char_to_party[att.id]))

    for party in parties:
        if party.movement_plan and party.movement_plan.appointments:
            _scan("party", party.id, party.movement_plan.appointments)
    for cid, snap in character_states.items():
        if snap.movement_plan and snap.movement_plan.appointments:
            _scan("solo", cid, snap.movement_plan.appointments)
    return relevant


@dataclass
class LifecycleContext:
    """Shared trace & location lookup tables during Pass 2 lifecycle reconciliation."""

    parties_by_id: dict[str, PartyRecord]
    char_to_npc_party: dict[str, str]
    player_party_member_ids: set[str]
    player_follower_char_ids: set[str]
    active_character_ids: set[str]
    char_locations: Mapping[str, str]
    unit_traces: Mapping[tuple[Literal["party", "solo"], str], Sequence[TraceSegment]]
    player_trace: Sequence[TraceSegment]
    valid_location_ids: set[str]
    location_names: Mapping[str, str]
    prev_dt: datetime
    new_dt: datetime
    player_actor_id: str | None = None
    persona_character_id: str | None = None


def has_live_ongoing_appointment(plan: MovementPlan | None) -> bool:
    """Return True if plan has an active ongoing* appointment not already awaiting end."""
    if plan is None:
        return False
    return any(
        a.status in ("ongoing", "ongoing_partial") and a.end_requested_at is None
        for a in plan.appointments
    )


def normalize_plan_after_archive(plan: MovementPlan, archived_ids: set[str]) -> MovementPlan | None:
    """Clear stale appointment/suspension pointers and collapse empty plans."""
    remaining = list(plan.appointments)
    live_ids = {a.id for a in remaining if a.end_requested_at is None}
    active_id = plan.active_appointment_id
    if active_id and (active_id in archived_ids or active_id not in live_ids):
        active_id = None
    susp_id = plan.route_suspended_by_appointment_id
    if susp_id and (susp_id in archived_ids or susp_id not in live_ids):
        susp_id = None

    if not (plan.route_stops or plan.routine_entries or remaining):
        return None

    eff_status = plan.status
    eff_reason = plan.status_reason
    eff_blocked_target = plan.blocked_target_location_id
    if eff_status == "waiting_at_threshold":
        still_waiting_for_live = (
            bool(eff_blocked_target)
            and (
                any(a.end_requested_at is None and a.location_id == eff_blocked_target for a in remaining)
                or (
                    bool(plan.route_stops)
                    and 0 <= plan.target_index < len(plan.route_stops)
                    and plan.route_stops[plan.target_index].location_id == eff_blocked_target
                )
            )
        )
        if not still_waiting_for_live or (plan.active_appointment_id and plan.active_appointment_id in archived_ids):
            eff_status = "dwelling"
            eff_reason = None
            eff_blocked_target = None
    elif not remaining and not plan.route_stops and plan.routine_entries and eff_status == "blocked":
        eff_status = "dwelling"
        eff_reason = None
        eff_blocked_target = None
    else:
        eff_blocked_target = None
    return plan.model_copy(
        update={
            "appointments": remaining,
            "active_appointment_id": active_id,
            "route_suspended_by_appointment_id": susp_id,
            "status": eff_status,
            "status_reason": eff_reason,
            "blocked_target_location_id": eff_blocked_target,
        }
    )


def eval_waiting_threshold_pending_appt(
    *,
    cur_appt: AppointmentEntry,
    ctx: LifecycleContext,
    meta: AppointmentUnitMeta,
    owner_trace: Sequence[TraceSegment],
    is_route_active: bool,
    was_paused_in_party: bool,
    is_waiting_outside: bool,
    events: list[MovementEvent],
) -> tuple[bool, AppointmentEntry | None, str | None, datetime | None, datetime | None]:
    """Evaluate unstarted pending appointment expiry/hold across threshold-wait vs standard miss."""
    miss_dt = appointment_miss_dt(cur_appt)
    end_dt = appointment_end_dt(cur_appt)
    if is_waiting_outside:
        if ctx.new_dt <= end_dt:
            return False, cur_appt, None, None, None
        desc = format_appt_desc(cur_appt, ctx.location_names)
        cur_loc = location_at(owner_trace, min(end_dt, ctx.new_dt)) or cur_appt.location_id
        emit_appt_event(
            events,
            meta,
            "appointment_missed",
            cur_loc,
            cur_appt.location_id,
            f"{meta.unit_name} missed appointment {desc}: door stayed locked / nobody answered.",
        )
        held_past_end = not is_route_active and not was_paused_in_party and end_dt < ctx.new_dt
        return True, None, "missed_locked_out", end_dt, (end_dt if held_past_end else None)

    if ctx.new_dt <= miss_dt:
        return False, cur_appt, None, None, None
    subtype = "missed_stood_up" if cur_appt.arrived_at is not None else "missed_no_arrival"
    desc = format_appt_desc(cur_appt, ctx.location_names)
    cur_loc = location_at(owner_trace, min(miss_dt, ctx.new_dt)) or cur_appt.location_id
    emit_appt_event(
        events,
        meta,
        "appointment_missed",
        cur_loc,
        cur_appt.location_id,
        f"{meta.unit_name} missed appointment {desc}.",
    )
    held_past_miss = (
        not is_route_active
        and not was_paused_in_party
        and cur_appt.arrived_at is not None
        and miss_dt < min(ctx.new_dt, end_dt)
    )
    return True, None, subtype, miss_dt, (miss_dt if held_past_miss else None)


def resolve_character_trace(ctx: LifecycleContext, cid: str) -> Sequence[TraceSegment]:
    if cid not in ctx.active_character_ids:
        return ()
    if cid in ctx.player_follower_char_ids or cid in ctx.player_party_member_ids:
        return ctx.player_trace
    npc_pid = ctx.char_to_npc_party.get(cid)
    if npc_pid is not None:
        existing_p = ctx.unit_traces.get(("party", npc_pid))
        if existing_p is not None:
            return existing_p
        party = ctx.parties_by_id.get(npc_pid)
        loc = party.location_id if party is not None else ctx.char_locations.get(cid)
        return build_constant_trace(loc, ctx.prev_dt, ctx.new_dt, travel_group=f"party:{npc_pid}")
    existing_s = ctx.unit_traces.get(("solo", cid))
    if existing_s is not None:
        return existing_s
    return build_constant_trace(ctx.char_locations.get(cid), ctx.prev_dt, ctx.new_dt, travel_group=f"solo:{cid}")


def resolve_owner_trace(
    ctx: LifecycleContext,
    unit_kind: Literal["party", "solo"],
    unit_id: str,
) -> Sequence[TraceSegment]:
    if unit_kind == "party":
        party = ctx.parties_by_id.get(unit_id)
        if party is not None and party_contains_controlled_actor(
            party.member_ids,
            active_pov_actor_id=ctx.player_actor_id,
            persona_character_id=ctx.persona_character_id,
        ):
            return ctx.player_trace
        tr = ctx.unit_traces.get(("party", unit_id))
        if tr is not None:
            return tr
        loc = party.location_id if party is not None else None
        return build_constant_trace(loc, ctx.prev_dt, ctx.new_dt, travel_group=f"party:{unit_id}")
    if is_controlled_actor(
        unit_id,
        active_pov_actor_id=ctx.player_actor_id,
        persona_character_id=ctx.persona_character_id,
    ):
        return ctx.player_trace
    return resolve_character_trace(ctx, unit_id)


def resolve_attendee_traces(
    ctx: LifecycleContext,
    att: AppointmentAttendee,
    owner_char_ids: tuple[str, ...],
) -> list[Sequence[TraceSegment]]:
    if att.kind == "player":
        return [ctx.player_trace]
    if att.kind == "character":
        if is_controlled_actor(
            att.id,
            active_pov_actor_id=ctx.player_actor_id,
            persona_character_id=ctx.persona_character_id,
        ):
            return [ctx.player_trace]
        tr = resolve_character_trace(ctx, att.id)
        return [tr] if tr else []
    party = ctx.parties_by_id.get(att.id)
    if party is not None:
        if party_contains_controlled_actor(
            party.member_ids,
            active_pov_actor_id=ctx.player_actor_id,
            persona_character_id=ctx.persona_character_id,
        ):
            return [ctx.player_trace]
        return [resolve_owner_trace(ctx, "party", party.id)]
    # D1 fallback: disbanded party counts as present if ANY non-owner fallback member is present
    out: list[Sequence[TraceSegment]] = []
    owner_set = set(owner_char_ids)
    for fb_id in att.fallback_member_ids:
        if is_controlled_actor(
            fb_id,
            active_pov_actor_id=ctx.player_actor_id,
            persona_character_id=ctx.persona_character_id,
        ):
            out.append(ctx.player_trace)
        elif fb_id not in owner_set:
            tr = resolve_character_trace(ctx, fb_id)
            if tr:
                out.append(tr)
    return out


def attendee_at_venue(att_traces: Iterable[Sequence[TraceSegment]], loc_id: str, t: datetime) -> bool:
    return any((seg := segment_at(tr, t)) is not None and seg.location_id == loc_id for tr in att_traces)


def attendee_co_located(owner_seg: TraceSegment | None, att_traces: Iterable[Sequence[TraceSegment]], t: datetime) -> bool:
    return any(is_co_located_at(owner_seg, segment_at(tr, t)) for tr in att_traces)


def owner_arrived_before_miss(
    owner_trace: Sequence[TraceSegment],
    appt: AppointmentEntry,
    prev_dt: datetime,
    new_dt: datetime,
    miss_dt: datetime,
) -> str | None:
    if appt.arrived_at is not None:
        return appt.arrived_at
    win_start = max(prev_dt, appointment_start_window_dt(appt))
    win_end = min(new_dt, miss_dt)
    if win_end < win_start:
        return None
    arr_t = first_presence_at(owner_trace, appt.location_id, win_start, win_end)
    return format_world_timestamp(arr_t) if arr_t is not None else None


def propagate_group_end_requests(
    parties: list[PartyRecord],
    char_plans: dict[str, MovementPlan | None],
) -> dict[str, tuple[str, AppointmentEndRequestReason]]:
    """Share any active end_requested_at/reason across all entries sharing group_id before step 4."""
    group_ends: dict[str, tuple[str, AppointmentEndRequestReason]] = {}
    for p in parties:
        if p.movement_plan:
            for a in p.movement_plan.appointments:
                if a.group_id and a.end_requested_at is not None:
                    cur = group_ends.get(a.group_id)
                    reason: AppointmentEndRequestReason = a.end_request_reason or "manual_end"
                    if cur is None or a.end_requested_at < cur[0]:
                        group_ends[a.group_id] = (a.end_requested_at, reason)
    for pl in char_plans.values():
        if pl:
            for a in pl.appointments:
                if a.group_id and a.end_requested_at is not None:
                    cur = group_ends.get(a.group_id)
                    reason_c: AppointmentEndRequestReason = a.end_request_reason or "manual_end"
                    if cur is None or a.end_requested_at < cur[0]:
                        group_ends[a.group_id] = (a.end_requested_at, reason_c)

    if not group_ends:
        return group_ends

    def _apply(plan: MovementPlan) -> MovementPlan:
        changed = False
        updated: list[AppointmentEntry] = []
        for a in plan.appointments:
            if a.group_id and a.group_id in group_ends and a.end_requested_at is None:
                req_ts, req_reason = group_ends[a.group_id]
                updated.append(a.model_copy(update={"end_requested_at": req_ts, "end_request_reason": req_reason}))
                changed = True
            else:
                updated.append(a)
        return plan.model_copy(update={"appointments": updated}) if changed else plan

    for idx, p in enumerate(parties):
        if p.movement_plan:
            parties[idx] = p.model_copy(update={"movement_plan": _apply(p.movement_plan)})
    for cid, pl in list(char_plans.items()):
        if pl is not None:
            char_plans[cid] = _apply(pl)
    return group_ends
