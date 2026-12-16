"""Pass 2 multi-unit appointment lifecycle reconciliation, traces, and group end finalization."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from app.engine.movement.appointment_trace import (
    AppointmentUnitMeta,
    LifecycleContext,
    TraceSegment,
    appointment_end_dt,
    appointment_miss_dt,
    appointment_start_window_dt,
    attendee_at_venue,
    attendee_co_located,
    build_constant_trace,
    collect_trace_boundaries,
    emit_appt_event,
    eval_waiting_threshold_pending_appt,
    format_appt_desc,
    has_live_ongoing_appointment,
    location_at,
    normalize_plan_after_archive,
    owner_arrived_before_miss,
    propagate_group_end_requests,
    resolve_attendee_traces,
    resolve_owner_trace,
    segment_at,
)
from app.engine.world_clock import format_world_timestamp, parse_world_timestamp
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.party import (
    APPOINTMENT_SEPARATION_GRACE_MINUTES,
    AppointmentEntry,
    AppointmentStatus,
    MovementEvent,
    MovementPlan,
    PartyRecord,
    is_plan_paused_in_party,
)

__all__ = [
    "AppointmentOutcome",
    "Pass2ReconcileResult",
    "ReleaseRequest",
    "finalize_requested_appointment_ends",
    "has_live_ongoing_appointment",
    "reconcile_appointment_lifecycles",
]

OutcomeKind = Literal["completed", "missed"]
OutcomeSubtype = Literal[
    "scheduled_end",
    "separation",
    "explicit_end",
    "manual_end",
    "route_override",
    "missed_no_arrival",
    "missed_stood_up",
    "missed_locked_out",
    "missed_location_deleted",
]


@dataclass(frozen=True)
class AppointmentOutcome:
    """Terminal lifecycle record produced by Pass 2 for persistence, memories, and CARE."""

    unit_kind: Literal["party", "solo"]
    unit_id: str
    unit_name: str
    owner_char_ids: tuple[str, ...]
    appointment: AppointmentEntry
    outcome: OutcomeKind
    subtype: OutcomeSubtype
    terminal_at: str
    present_owner_char_ids: tuple[str, ...]
    attended_keys: tuple[str, ...]
    no_show_keys: tuple[str, ...]


@dataclass(frozen=True)
class ReleaseRequest:
    """Request to replay Pass 1 from release_dt to turn end after an optimistic hold ended early."""

    unit_kind: Literal["party", "solo"]
    unit_id: str
    release_dt: datetime
    release_location_id: str


@dataclass(frozen=True)
class Pass2ReconcileResult:
    """Result returned by reconcile_appointment_lifecycles and finalize_requested_appointment_ends."""

    parties: list[PartyRecord]
    char_plans: dict[str, MovementPlan | None]
    events: list[MovementEvent]
    outcomes: list[AppointmentOutcome]
    release_requests: list[ReleaseRequest]


@dataclass
class _EntryEvalResult:
    kept_entry: AppointmentEntry | None
    outcome: AppointmentOutcome | None = None
    release_dt: datetime | None = None
    started_as_ongoing: bool = False


def _build_outcome(
    *,
    meta: AppointmentUnitMeta,
    owner_char_ids: tuple[str, ...],
    appt: AppointmentEntry,
    outcome: OutcomeKind,
    subtype: OutcomeSubtype,
    terminal_dt: datetime,
) -> AppointmentOutcome:
    present_owners = (
        owner_char_ids
        if (outcome == "completed" and appt.status in ("ongoing", "ongoing_partial"))
        or subtype in ("missed_stood_up", "missed_locked_out")
        else ()
    )
    attended_set = set(appt.attended_ids)
    attended = tuple(appt.attended_ids)
    no_shows = tuple(att.key for att in appt.meeting_with if att.key not in attended_set)
    return AppointmentOutcome(
        unit_kind=meta.unit_kind,
        unit_id=meta.unit_id,
        unit_name=meta.unit_name,
        owner_char_ids=owner_char_ids,
        appointment=appt,
        outcome=outcome,
        subtype=subtype,
        terminal_at=format_world_timestamp(terminal_dt),
        present_owner_char_ids=present_owners,
        attended_keys=attended,
        no_show_keys=no_shows,
    )


def _try_start_pending_appointment(
    *,
    appt: AppointmentEntry,
    ctx: LifecycleContext,
    meta: AppointmentUnitMeta,
    owner_trace: Sequence[TraceSegment],
    owner_char_ids: tuple[str, ...],
    att_traces_by_key: dict[str, list[Sequence[TraceSegment]]],
    is_route_active: bool,
    events: list[MovementEvent],
    held_at_threshold: bool = False,
) -> tuple[AppointmentEntry, datetime | None]:
    """Check if pending appt starts inside [max(prev, start_window), min(new, end if held else miss, end)]."""
    start_win = appointment_start_window_dt(appt)
    miss_dt = appointment_miss_dt(appt)
    end_dt = appointment_end_dt(appt)
    win_start = max(ctx.prev_dt, start_win)
    win_end = min(ctx.new_dt, end_dt) if held_at_threshold else min(ctx.new_dt, miss_dt, end_dt)
    if win_end < win_start:
        return appt, None

    if is_route_active:
        candidates = [ctx.new_dt] if win_start <= ctx.new_dt <= win_end else []
    else:
        all_traces = [owner_trace, *(tr for trs in att_traces_by_key.values() for tr in trs)]
        candidates = collect_trace_boundaries(all_traces, win_start, win_end)

    for t in candidates:
        seg = segment_at(owner_trace, t)
        if seg is None or seg.location_id != appt.location_id:
            continue
        present_keys = [
            att.key
            for att in appt.meeting_with
            if attendee_at_venue(att_traces_by_key.get(att.key, ()), appt.location_id, t)
        ]
        if appt.meeting_with and not present_keys:
            continue
        all_keys = [att.key for att in appt.meeting_with]
        is_full = not appt.meeting_with or all(k in present_keys for k in all_keys)
        new_status: AppointmentStatus = "ongoing" if is_full else "ongoing_partial"
        t_str = format_world_timestamp(t)
        updated = appt.model_copy(
            update={
                "status": new_status,
                "arrived_at": appt.arrived_at or t_str,
                "started_at": t_str,
                "attended_ids": present_keys,
                "separated_since_at": None,
            }
        )
        desc = format_appt_desc(updated, ctx.location_names)
        if new_status == "ongoing":
            emit_appt_event(
                events, meta, "appointment_started", appt.location_id, appt.location_id,
                f"{meta.unit_name} started meeting {desc}.",
            )
        else:
            emit_appt_event(
                events, meta, "appointment_partial_started", appt.location_id, appt.location_id,
                f"{meta.unit_name} started meeting {desc} (waiting on remaining attendees).",
            )
        return updated, t
    return appt, None


def _credit_ongoing_at(
    *,
    appt: AppointmentEntry,
    ctx: LifecycleContext,
    meta: AppointmentUnitMeta,
    owner_trace: Sequence[TraceSegment],
    att_traces_by_key: dict[str, list[Sequence[TraceSegment]]],
    t: datetime,
    attended: list[str],
    attended_set: set[str],
    cur_status: AppointmentStatus,
    all_keys: Sequence[str],
    events: list[MovementEvent],
) -> tuple[bool, AppointmentStatus]:
    owner_seg = segment_at(owner_trace, t)
    any_co = False
    for att in appt.meeting_with:
        trs = att_traces_by_key.get(att.key, ())
        co = attendee_co_located(owner_seg, trs, t)
        if co:
            any_co = True
        if (co or attendee_at_venue(trs, appt.location_id, t)) and att.key not in attended_set:
            attended_set.add(att.key)
            attended.append(att.key)
    if cur_status == "ongoing_partial" and all(k in attended_set for k in all_keys):
        cur_status = "ongoing"
        cur_loc = owner_seg.location_id if owner_seg and owner_seg.location_id else appt.location_id
        desc = format_appt_desc(appt, ctx.location_names)
        emit_appt_event(
            events, meta, "appointment_promoted", cur_loc, cur_loc,
            f"All expected attendees joined {meta.unit_name} for {desc}.",
        )
    return any_co, cur_status


def _finish_ongoing_result(
    *,
    appt: AppointmentEntry,
    ctx: LifecycleContext,
    meta: AppointmentUnitMeta,
    owner_trace: Sequence[TraceSegment],
    owner_char_ids: tuple[str, ...],
    cur_status: AppointmentStatus,
    attended: list[str],
    sep_dt: datetime | None,
    terminal_dt: datetime,
    terminal_subtype: OutcomeSubtype,
    end_dt: datetime,
    had_preexisting_end_req: bool,
    was_paused_in_party: bool,
    events: list[MovementEvent],
) -> _EntryEvalResult:
    final_appt = appt.model_copy(
        update={
            "status": cur_status,
            "attended_ids": attended,
            "separated_since_at": format_world_timestamp(sep_dt) if sep_dt else None,
        }
    )
    desc = format_appt_desc(final_appt, ctx.location_names)
    ev_kind = (
        "appointment_ended_early"
        if terminal_subtype in ("explicit_end", "manual_end", "route_override")
        else "appointment_completed"
    )
    cur_loc = location_at(owner_trace, min(terminal_dt, ctx.new_dt)) or appt.location_id
    emit_appt_event(
        events, meta, ev_kind, cur_loc, cur_loc,
        f"{meta.unit_name} completed appointment {desc}."
        if ev_kind == "appointment_completed"
        else f"{meta.unit_name} ended appointment {desc} early.",
    )
    need_release = not had_preexisting_end_req and not was_paused_in_party and terminal_dt < min(ctx.new_dt, end_dt)
    return _EntryEvalResult(
        kept_entry=None,
        outcome=_build_outcome(
            meta=meta, owner_char_ids=owner_char_ids, appt=final_appt,
            outcome="completed", subtype=terminal_subtype, terminal_dt=terminal_dt,
        ),
        release_dt=terminal_dt if need_release else None,
    )


def _sweep_ongoing_appointment(
    *,
    appt: AppointmentEntry,
    ctx: LifecycleContext,
    meta: AppointmentUnitMeta,
    owner_trace: Sequence[TraceSegment],
    owner_char_ids: tuple[str, ...],
    att_traces_by_key: dict[str, list[Sequence[TraceSegment]]],
    had_preexisting_end_req: bool,
    was_paused_in_party: bool,
    sweep_from_dt: datetime,
    events: list[MovementEvent],
) -> _EntryEvalResult:
    """Sweep ongoing* attendance, promotions, separation grace, and early/scheduled end."""
    end_dt = appointment_end_dt(appt)
    req_dt = parse_world_timestamp(appt.end_requested_at) if appt.end_requested_at else None
    hard_cap_dt = min(ctx.new_dt, end_dt)
    if req_dt is not None:
        hard_cap_dt = min(hard_cap_dt, max(ctx.prev_dt, req_dt))

    all_traces = [owner_trace, *(tr for trs in att_traces_by_key.values() for tr in trs)]
    pts = collect_trace_boundaries(all_traces, min(sweep_from_dt, hard_cap_dt), hard_cap_dt)
    attended, attended_set = list(appt.attended_ids), set(appt.attended_ids)
    all_keys = [att.key for att in appt.meeting_with]
    cur_status: AppointmentStatus = appt.status
    sep_dt: datetime | None = parse_world_timestamp(appt.separated_since_at) if appt.separated_since_at else None
    sep_grace = timedelta(minutes=APPOINTMENT_SEPARATION_GRACE_MINUTES)
    terminal_dt: datetime | None = None
    terminal_subtype: OutcomeSubtype | None = None

    for idx, b0 in enumerate(pts):
        if sep_dt is not None and b0 > sep_dt + sep_grace:
            terminal_dt, terminal_subtype = sep_dt + sep_grace, "separation"
            break
        any_co_b0, cur_status = _credit_ongoing_at(
            appt=appt, ctx=ctx, meta=meta, owner_trace=owner_trace, att_traces_by_key=att_traces_by_key,
            t=b0, attended=attended, attended_set=attended_set, cur_status=cur_status, all_keys=all_keys, events=events,
        )
        if appt.meeting_with:
            if any_co_b0:
                sep_dt = None
            elif sep_dt is not None and b0 == sep_dt + sep_grace:
                terminal_dt, terminal_subtype = b0, "separation"
                break
            elif sep_dt is None:
                sep_dt = b0
        if idx + 1 < len(pts) and pts[idx + 1] > b0:
            b1 = pts[idx + 1]
            any_co_mid, cur_status = _credit_ongoing_at(
                appt=appt, ctx=ctx, meta=meta, owner_trace=owner_trace, att_traces_by_key=att_traces_by_key,
                t=b0 + (b1 - b0) / 2, attended=attended, attended_set=attended_set,
                cur_status=cur_status, all_keys=all_keys, events=events,
            )
            if sep_dt is not None and sep_dt + sep_grace < b1 and not any_co_mid:
                terminal_dt, terminal_subtype = sep_dt + sep_grace, "separation"
                break
            if appt.meeting_with:
                sep_dt = None if any_co_mid else (sep_dt or b0)

    if terminal_dt is None and sep_dt is not None and sep_dt + sep_grace <= hard_cap_dt:
        terminal_dt, terminal_subtype = sep_dt + sep_grace, "separation"

    req_hit = bool(req_dt is not None and req_dt <= ctx.new_dt and (terminal_dt is None or max(ctx.prev_dt, req_dt) <= terminal_dt))
    if req_hit and req_dt is not None:
        terminal_dt, terminal_subtype = req_dt, (appt.end_request_reason or "manual_end")
    elif end_dt <= ctx.new_dt and (terminal_dt is None or end_dt <= terminal_dt):
        terminal_dt, terminal_subtype = end_dt, "scheduled_end"

    if terminal_dt is not None and terminal_subtype is not None:
        return _finish_ongoing_result(
            appt=appt, ctx=ctx, meta=meta, owner_trace=owner_trace, owner_char_ids=owner_char_ids,
            cur_status=cur_status, attended=attended, sep_dt=sep_dt, terminal_dt=terminal_dt,
            terminal_subtype=terminal_subtype, end_dt=end_dt,
            had_preexisting_end_req=had_preexisting_end_req, was_paused_in_party=was_paused_in_party, events=events,
        )

    updated = appt.model_copy(
        update={
            "status": cur_status,
            "attended_ids": attended,
            "separated_since_at": format_world_timestamp(sep_dt) if sep_dt else None,
        }
    )
    return _EntryEvalResult(kept_entry=updated)


def _eval_unstarted_pending_appointment(
    *,
    cur_appt: AppointmentEntry,
    ctx: LifecycleContext,
    meta: AppointmentUnitMeta,
    owner_trace: Sequence[TraceSegment],
    owner_char_ids: tuple[str, ...],
    is_route_active: bool,
    was_paused_in_party: bool,
    events: list[MovementEvent],
    plan: MovementPlan | None,
) -> _EntryEvalResult:
    is_waiting_outside = bool(
        plan is not None
        and plan.status == "waiting_at_threshold"
        and plan.blocked_target_location_id == cur_appt.location_id
    )
    expired, kept_appt, subtype, term_dt, rel_dt = eval_waiting_threshold_pending_appt(
        cur_appt=cur_appt,
        ctx=ctx,
        meta=meta,
        owner_trace=owner_trace,
        is_route_active=is_route_active,
        was_paused_in_party=was_paused_in_party,
        is_waiting_outside=is_waiting_outside,
        events=events,
    )
    if not expired or subtype is None or term_dt is None:
        return _EntryEvalResult(kept_entry=kept_appt)
    return _EntryEvalResult(
        kept_entry=None,
        outcome=_build_outcome(
            meta=meta,
            owner_char_ids=owner_char_ids,
            appt=cur_appt,
            outcome="missed",
            subtype=subtype,  # type: ignore[arg-type]
            terminal_dt=term_dt,
        ),
        release_dt=rel_dt,
    )


def _evaluate_entry(
    *,
    appt: AppointmentEntry,
    ctx: LifecycleContext,
    meta: AppointmentUnitMeta,
    owner_trace: Sequence[TraceSegment],
    owner_char_ids: tuple[str, ...],
    is_route_active: bool,
    was_paused_in_party: bool,
    had_preexisting_end_req: bool,
    events: list[MovementEvent],
    plan: MovementPlan | None = None,
    was_waiting_target: str | None = None,
) -> _EntryEvalResult:
    if appt.location_id not in ctx.valid_location_ids:
        cur_loc = location_at(owner_trace, ctx.prev_dt) or appt.location_id
        emit_appt_event(
            events,
            meta,
            "appointment_missed",
            cur_loc,
            appt.location_id,
            f"{meta.unit_name} missed appointment ({appt.scheduled_arrival_at}): target location no longer exists.",
        )
        return _EntryEvalResult(
            kept_entry=None,
            outcome=_build_outcome(
                meta=meta,
                owner_char_ids=owner_char_ids,
                appt=appt,
                outcome="missed",
                subtype="missed_location_deleted",
                terminal_dt=ctx.prev_dt,
            ),
        )

    att_traces_by_key = {
        att.key: resolve_attendee_traces(ctx, att, owner_char_ids) for att in appt.meeting_with
    }
    started_now = False
    cur_appt = appt

    if cur_appt.status == "pending":
        if cur_appt.end_requested_at is not None:
            req_dt = parse_world_timestamp(cur_appt.end_requested_at)
            if req_dt is not None and req_dt <= ctx.new_dt:
                cur_loc = location_at(owner_trace, ctx.new_dt) or cur_appt.location_id
                desc = format_appt_desc(cur_appt, ctx.location_names)
                emit_appt_event(
                    events,
                    meta,
                    "appointment_ended_early",
                    cur_loc,
                    cur_loc,
                    f"{meta.unit_name} ended appointment {desc} early.",
                )
                return _EntryEvalResult(
                    kept_entry=None,
                    outcome=_build_outcome(
                        meta=meta,
                        owner_char_ids=owner_char_ids,
                        appt=cur_appt,
                        outcome="completed",
                        subtype=cur_appt.end_request_reason or "manual_end",
                        terminal_dt=req_dt,
                    ),
                    release_dt=None if (had_preexisting_end_req or was_paused_in_party or req_dt >= ctx.new_dt) else req_dt,
                )

        miss_dt = appointment_miss_dt(cur_appt)
        arr_str = owner_arrived_before_miss(
            owner_trace, cur_appt, ctx.prev_dt, ctx.new_dt, miss_dt
        )
        if arr_str != cur_appt.arrived_at:
            cur_appt = cur_appt.model_copy(update={"arrived_at": arr_str})
        arr_parsed = parse_world_timestamp(cur_appt.arrived_at) if cur_appt.arrived_at else None
        held_at_threshold = bool(
            (plan is not None and plan.status == "waiting_at_threshold" and plan.blocked_target_location_id == cur_appt.location_id)
            or (was_waiting_target and was_waiting_target == cur_appt.location_id)
            or (arr_parsed is not None and arr_parsed > miss_dt)
        )

        cur_appt, started_dt = _try_start_pending_appointment(
            appt=cur_appt,
            ctx=ctx,
            meta=meta,
            owner_trace=owner_trace,
            owner_char_ids=owner_char_ids,
            att_traces_by_key=att_traces_by_key,
            is_route_active=is_route_active,
            events=events,
            held_at_threshold=held_at_threshold,
        )
        if started_dt is None:
            return _eval_unstarted_pending_appointment(
                cur_appt=cur_appt,
                ctx=ctx,
                meta=meta,
                owner_trace=owner_trace,
                owner_char_ids=owner_char_ids,
                is_route_active=is_route_active,
                was_paused_in_party=was_paused_in_party,
                events=events,
                plan=plan,
            )

        started_now = True
        res = _sweep_ongoing_appointment(
            appt=cur_appt,
            ctx=ctx,
            meta=meta,
            owner_trace=owner_trace,
            owner_char_ids=owner_char_ids,
            att_traces_by_key=att_traces_by_key,
            had_preexisting_end_req=had_preexisting_end_req,
            was_paused_in_party=was_paused_in_party,
            sweep_from_dt=started_dt,
            events=events,
        )
        if res.kept_entry is not None and started_now:
            res.started_as_ongoing = True
        return res

    return _sweep_ongoing_appointment(
        appt=cur_appt,
        ctx=ctx,
        meta=meta,
        owner_trace=owner_trace,
        owner_char_ids=owner_char_ids,
        att_traces_by_key=att_traces_by_key,
        had_preexisting_end_req=had_preexisting_end_req,
        was_paused_in_party=was_paused_in_party,
        sweep_from_dt=ctx.prev_dt,
        events=events,
    )


def _reconcile_unit_plan(
    *,
    plan: MovementPlan,
    ctx: LifecycleContext,
    meta: AppointmentUnitMeta,
    owner_char_ids: tuple[str, ...],
    pre_end_req_ids: set[str],
    events: list[MovementEvent],
    outcomes: list[AppointmentOutcome],
    releases: list[ReleaseRequest],
    was_waiting_target: str | None = None,
) -> MovementPlan | None:
    if not plan.appointments:
        return plan
    owner_trace = resolve_owner_trace(ctx, meta.unit_kind, meta.unit_id)
    is_route_active = bool(plan.route_stops) and not bool(plan.route_suspended_by_appointment_id)
    was_paused = is_plan_paused_in_party(plan)

    kept: list[AppointmentEntry] = []
    archived_ids: set[str] = set()
    active_ongoing_id: str | None = None
    earliest_rel: datetime | None = None

    for appt in plan.appointments:
        res = _evaluate_entry(
            appt=appt,
            ctx=ctx,
            meta=meta,
            owner_trace=owner_trace,
            owner_char_ids=owner_char_ids,
            is_route_active=is_route_active,
            was_paused_in_party=was_paused,
            had_preexisting_end_req=appt.id in pre_end_req_ids,
            events=events,
            plan=plan,
            was_waiting_target=was_waiting_target,
        )
        if res.kept_entry is not None:
            kept.append(res.kept_entry)
            if res.kept_entry.status in ("ongoing", "ongoing_partial") and active_ongoing_id is None:
                active_ongoing_id = res.kept_entry.id
        else:
            archived_ids.add(appt.id)
        if res.outcome is not None:
            outcomes.append(res.outcome)
        if res.release_dt is not None and (earliest_rel is None or res.release_dt < earliest_rel):
            earliest_rel = res.release_dt

    updated_plan = plan.model_copy(update={"appointments": kept})
    if active_ongoing_id is not None:
        upd: dict[str, object] = {"active_appointment_id": active_ongoing_id}
        if plan.route_stops and updated_plan.route_suspended_by_appointment_id is None:
            upd["route_suspended_by_appointment_id"] = active_ongoing_id
        updated_plan = updated_plan.model_copy(update=upd)

    normalized = normalize_plan_after_archive(updated_plan, archived_ids)
    if earliest_rel is not None:
        rel_loc = location_at(owner_trace, earliest_rel) or ctx.char_locations.get(meta.unit_id, "")
        if meta.unit_kind == "party" and not rel_loc:
            p = ctx.parties_by_id.get(meta.unit_id)
            rel_loc = p.location_id if p else ""
        if rel_loc:
            releases.append(
                ReleaseRequest(
                    unit_kind=meta.unit_kind,
                    unit_id=meta.unit_id,
                    release_dt=earliest_rel,
                    release_location_id=rel_loc,
                )
            )
    return normalized


def reconcile_appointment_lifecycles(
    *,
    parties: Sequence[PartyRecord],
    char_plans: Mapping[str, MovementPlan | None],
    char_locations: Mapping[str, str],
    character_names: Mapping[str, str],
    unit_traces: Mapping[tuple[Literal["party", "solo"], str], Sequence[TraceSegment]],
    player_trace: Sequence[TraceSegment],
    player_follower_char_ids: Iterable[str] = (),
    active_character_ids: Iterable[str] | None = None,
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    prev_dt: datetime,
    new_dt: datetime,
    pre_waiting_targets: Mapping[tuple[Literal["party", "solo"], str], str | None] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> Pass2ReconcileResult:
    """Reconcile all pending/ongoing* appointments deterministically from turn traces."""
    parties_out = list(parties)
    plans_out: dict[str, MovementPlan | None] = dict(char_plans)

    pre_end_req_by_unit: dict[tuple[Literal["party", "solo"], str], set[str]] = {}
    for p in parties_out:
        if p.movement_plan:
            pre_end_req_by_unit[("party", p.id)] = {
                a.id for a in p.movement_plan.appointments if a.end_requested_at is not None
            }
    for cid, pl in plans_out.items():
        if pl is not None:
            pre_end_req_by_unit[("solo", cid)] = {
                a.id for a in pl.appointments if a.end_requested_at is not None
            }

    propagate_group_end_requests(parties_out, plans_out)

    parties_by_id = {p.id: p for p in parties_out}
    char_to_npc_party: dict[str, str] = {}
    player_party_members: set[str] = set()
    for p in parties_out:
        if party_contains_controlled_actor(
            p.member_ids, persona_character_id=persona_character_id, active_pov_actor_id=player_actor_id
        ):
            player_party_members.update(
                m for m in p.member_ids if not is_controlled_actor(m, persona_character_id, player_actor_id)
            )
        else:
            for mid in p.member_ids:
                char_to_npc_party[mid] = p.id

    eff_active = (
        set(active_character_ids) if active_character_ids is not None else (set(char_locations.keys()) | set(plans_out.keys()))
    )
    ctx = LifecycleContext(
        parties_by_id=parties_by_id, char_to_npc_party=char_to_npc_party,
        player_party_member_ids=player_party_members, player_follower_char_ids=set(player_follower_char_ids),
        active_character_ids=eff_active, char_locations=char_locations, unit_traces=unit_traces,
        player_trace=player_trace, valid_location_ids=valid_location_ids, location_names=location_names,
        prev_dt=prev_dt, new_dt=new_dt, player_actor_id=player_actor_id, persona_character_id=persona_character_id,
    )

    events: list[MovementEvent] = []
    outcomes: list[AppointmentOutcome] = []
    releases: list[ReleaseRequest] = []

    for idx, p in enumerate(parties_out):
        if (
            p.movement_plan is None or not p.movement_plan.appointments
            or party_contains_controlled_actor(
                p.member_ids, persona_character_id=persona_character_id, active_pov_actor_id=player_actor_id
            )
        ):
            continue
        meta = AppointmentUnitMeta("party", p.id, p.name or "NPC Group", p.id, None)
        owners = tuple(m for m in p.member_ids if not is_controlled_actor(m, persona_character_id, player_actor_id))
        next_plan = _reconcile_unit_plan(
            plan=p.movement_plan, ctx=ctx, meta=meta, owner_char_ids=owners,
            pre_end_req_ids=pre_end_req_by_unit.get(("party", p.id), set()),
            events=events, outcomes=outcomes, releases=releases,
            was_waiting_target=(pre_waiting_targets or {}).get(("party", p.id)),
        )
        if next_plan != p.movement_plan:
            parties_out[idx] = p.model_copy(update={"movement_plan": next_plan})

    for cid in sorted(plans_out.keys()):
        pl = plans_out[cid]
        if pl is None or not pl.appointments:
            continue
        meta = AppointmentUnitMeta("solo", cid, character_names.get(cid, cid), None, cid)
        plans_out[cid] = _reconcile_unit_plan(
            plan=pl, ctx=ctx, meta=meta, owner_char_ids=(cid,),
            pre_end_req_ids=pre_end_req_by_unit.get(("solo", cid), set()),
            events=events, outcomes=outcomes, releases=releases,
            was_waiting_target=(pre_waiting_targets or {}).get(("solo", cid)),
        )

    return Pass2ReconcileResult(
        parties=parties_out,
        char_plans=plans_out,
        events=events,
        outcomes=outcomes,
        release_requests=releases,
    )


def finalize_requested_appointment_ends(
    *,
    parties: Sequence[PartyRecord],
    char_plans: Mapping[str, MovementPlan | None],
    char_locations: Mapping[str, str],
    character_names: Mapping[str, str],
    player_location_id: str | None,
    player_follower_char_ids: Iterable[str] = (),
    active_character_ids: Iterable[str] | None = None,
    valid_location_ids: set[str],
    location_names: Mapping[str, str],
    world_timestamp: str,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> Pass2ReconcileResult:
    """Propagate end_requested_at across group_id and archive ended appointments on the current turn."""
    parsed_dt = parse_world_timestamp(world_timestamp)
    if parsed_dt is None:
        return Pass2ReconcileResult(
            parties=list(parties),
            char_plans=dict(char_plans),
            events=[],
            outcomes=[],
            release_requests=[],
        )
    unit_traces: dict[tuple[Literal["party", "solo"], str], Sequence[TraceSegment]] = {}
    for p in parties:
        unit_traces[("party", p.id)] = build_constant_trace(
            p.location_id, parsed_dt, parsed_dt, travel_group=f"party:{p.id}"
        )
    for cid, loc in char_locations.items():
        unit_traces[("solo", cid)] = build_constant_trace(
            loc, parsed_dt, parsed_dt, travel_group=f"solo:{cid}"
        )
    player_trace = build_constant_trace(player_location_id, parsed_dt, parsed_dt, travel_group="player")
    return reconcile_appointment_lifecycles(
        parties=parties,
        char_plans=char_plans,
        char_locations=char_locations,
        character_names=character_names,
        unit_traces=unit_traces,
        player_trace=player_trace,
        player_follower_char_ids=player_follower_char_ids,
        active_character_ids=active_character_ids,
        valid_location_ids=valid_location_ids,
        location_names=location_names,
        prev_dt=parsed_dt,
        new_dt=parsed_dt,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )
