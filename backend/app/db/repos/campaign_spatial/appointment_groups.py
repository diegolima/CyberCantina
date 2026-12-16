"""Repository helpers for appointment runtime restoration, D2 locks, D3 group ops, and mirroring."""

from __future__ import annotations

from collections.abc import Sequence, Set as AbstractSet
import json
import logging
import sqlite3
from typing import Any, Literal
import uuid

from app.db.repos.base import ForbiddenMovementPlanError, _dump_movement_plan_json
from app.engine.movement import build_movement_plan
from app.engine.movement.appointment_trace import normalize_plan_after_archive
from app.errors import DomainBadRequestError
from app.schemas.actor_identity import LEGACY_PLAYER_SENTINELS
from app.schemas.character import CharacterStateSnapshot
from app.schemas.party import (
    AppointmentAttendee,
    AppointmentEndRequestReason,
    AppointmentEntry,
    MovementPlan,
    PartyRecord,
    SECRET_ROUTINE_LOCATION_SENTINEL,
    is_plan_paused_in_party,
    pause_plan_in_party,
    validate_appointment_windows_no_overlap,
    validate_meeting_with_targets,
)
from app.schemas.world import WorldRecord
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger(__name__)

_CURATED_LOCKED_ERR = (
    "Cannot change time, location, duration, grace period, or attendees of an ongoing appointment."
)


def _curate_validation_error(exc: ValueError) -> DomainBadRequestError:
    msg = str(exc)
    lowered = msg.lower()
    if "overlap" in lowered:
        return DomainBadRequestError(
            "Appointment windows cannot overlap on the same schedule.",
            internal_detail=msg,
        )
    if "own character" in lowered or "own party" in lowered or "own owner" in lowered:
        return DomainBadRequestError(
            "An appointment cannot list its own owner in meeting_with.",
            internal_detail=msg,
        )
    if "unknown" in lowered:
        return DomainBadRequestError(
            "Selected appointment attendee does not exist in this campaign.",
            internal_detail=msg,
        )
    if "duplicate" in lowered:
        return DomainBadRequestError(
            "Each appointment must have a unique date and time.",
            internal_detail=msg,
        )
    return DomainBadRequestError(
        "Invalid appointment schedule parameters.",
        internal_detail=msg,
    )


def _populate_party_fallbacks(
    meeting_with: Sequence[AppointmentAttendee],
    *,
    parties: Sequence[PartyRecord],
    exclude_char_ids: set[str],
) -> list[AppointmentAttendee]:
    parties_by_id = {p.id: p for p in parties}
    out: list[AppointmentAttendee] = []
    for att in meeting_with:
        if att.kind == "party":
            p = parties_by_id.get(att.id)
            if p is not None:
                snap = [m for m in p.member_ids if m not in exclude_char_ids]
                out.append(att.model_copy(update={"fallback_member_ids": snap}))
            else:
                out.append(att)
        else:
            out.append(att)
    return out


def _apply_clear_on_existing_appts(
    existing_appointments: Sequence[AppointmentEntry],
    *,
    world_ts: str | None,
    unlock_lore: bool,
    reachable: set[str] | None,
) -> tuple[list[AppointmentEntry], set[str], dict[str, AppointmentEndRequestReason], set[str]]:
    kept: list[AppointmentEntry] = []
    ended_gids: set[str] = set()
    ended_reasons: dict[str, AppointmentEndRequestReason] = {}
    deleted_pending_gids: set[str] = set()
    for prev in existing_appointments:
        is_secret = not unlock_lore and reachable is not None and prev.location_id not in reachable
        if is_secret:
            kept.append(prev)
            continue
        if prev.status in ("ongoing", "ongoing_partial"):
            eff_ts = prev.end_requested_at or world_ts
            eff_reason: AppointmentEndRequestReason = prev.end_request_reason or "manual_end"
            kept.append(
                prev.model_copy(
                    update={"end_requested_at": eff_ts, "end_request_reason": eff_reason, "meeting_with_hidden": False}
                )
            )
            if prev.group_id:
                ended_gids.add(prev.group_id)
                ended_reasons[prev.group_id] = eff_reason
        elif prev.group_id:
            deleted_pending_gids.add(prev.group_id)
    return kept, ended_gids, ended_reasons, deleted_pending_gids


def _merge_single_incoming_entry(
    raw_inc: AppointmentEntry | Any,
    *,
    existing_by_id: dict[str, AppointmentEntry],
    parties: Sequence[PartyRecord],
    owner_excl: set[str],
    unlock_lore: bool,
    reachable: set[str] | None,
) -> AppointmentEntry:
    inc = raw_inc if isinstance(raw_inc, AppointmentEntry) else AppointmentEntry.model_validate(raw_inc)
    prev = existing_by_id.get(inc.id)
    if prev is not None:
        is_secret = not unlock_lore and reachable is not None and prev.location_id not in reachable
        if prev.status in ("ongoing", "ongoing_partial") and not is_secret:
            inc_keys = [a.key for a in inc.meeting_with]
            prev_keys = [a.key for a in prev.meeting_with]
            if (
                inc.scheduled_arrival_at != prev.scheduled_arrival_at
                or inc.location_id != prev.location_id
                or inc.linger_minutes != prev.linger_minutes
                or inc.grace_minutes != prev.grace_minutes
                or inc_keys != prev_keys
            ):
                raise DomainBadRequestError(_CURATED_LOCKED_ERR)
            return prev.model_copy(update={"label": inc.label, "meeting_with_hidden": False})
        if prev.status == "pending" and not is_secret:
            if inc.grace_minutes > inc.linger_minutes:
                raise DomainBadRequestError("Grace period cannot exceed appointment duration.")
            mw = _populate_party_fallbacks(inc.meeting_with, parties=parties, exclude_char_ids=owner_excl)
            resets_arrival = (
                inc.scheduled_arrival_at != prev.scheduled_arrival_at
                or inc.location_id != prev.location_id
                or inc.linger_minutes != prev.linger_minutes
            )
            return inc.model_copy(
                update={
                    "meeting_with": mw, "status": "pending", "group_id": prev.group_id,
                    "arrived_at": None if resets_arrival else prev.arrived_at,
                    "started_at": None, "attended_ids": [],
                    "separated_since_at": None, "end_requested_at": prev.end_requested_at,
                    "end_request_reason": prev.end_request_reason, "meeting_with_hidden": False,
                }
            )
        return prev.model_copy(update={"meeting_with_hidden": False})

    if not unlock_lore and reachable is not None and (
        inc.location_id == SECRET_ROUTINE_LOCATION_SENTINEL or inc.location_id not in reachable
    ):
        raise ForbiddenMovementPlanError(
            "Selected target location is gated behind an undiscovered secret passage."
        )
    if inc.grace_minutes > inc.linger_minutes:
        raise DomainBadRequestError("Grace period cannot exceed appointment duration.")
    mw = _populate_party_fallbacks(inc.meeting_with, parties=parties, exclude_char_ids=owner_excl)
    return inc.model_copy(
        update={
            "meeting_with": mw, "status": "pending", "group_id": None, "arrived_at": None,
            "started_at": None, "attended_ids": [], "separated_since_at": None,
            "end_requested_at": None, "end_request_reason": None, "meeting_with_hidden": False,
        }
    )


def reconcile_incoming_appointments_against_existing(
    *,
    owner_kind: Literal["party", "solo"],
    owner_id: str,
    existing_appointments: Sequence[AppointmentEntry],
    incoming_appointments: Sequence[AppointmentEntry] | None,
    clear_all: bool,
    clear_appointments: bool,
    has_new_edited_route: bool,
    world_ts: str | None,
    parties: Sequence[PartyRecord],
    valid_char_ids: set[str],
    valid_party_ids: set[str],
    unlock_lore: bool,
    reachable: set[str] | None,
    controlled_ids: AbstractSet[str] = LEGACY_PLAYER_SENTINELS,
) -> tuple[list[AppointmentEntry], set[str], dict[str, AppointmentEndRequestReason], set[str]]:
    """Restore server runtime fields, enforce D2 locks, reject invalid targets/overlaps, and track group ops."""
    owner_excl: set[str] = {owner_id} if owner_kind == "solo" else set()
    if owner_kind == "party":
        op = next((p for p in parties if p.id == owner_id), None)
        if op is not None:
            owner_excl.update(m for m in op.member_ids if m not in controlled_ids)

    if clear_all or clear_appointments:
        return _apply_clear_on_existing_appts(
            existing_appointments, world_ts=world_ts, unlock_lore=unlock_lore, reachable=reachable
        )

    existing_by_id = {a.id: a for a in existing_appointments}
    ended_gids: set[str] = set()
    ended_reasons: dict[str, AppointmentEndRequestReason] = {}
    deleted_pending_gids: set[str] = set()
    prepared: list[AppointmentEntry] = []

    if incoming_appointments is None:
        prepared = [a.model_copy(update={"meeting_with_hidden": False}) for a in existing_appointments]
    else:
        incoming_ids: set[str] = set()
        for raw_inc in incoming_appointments:
            merged = _merge_single_incoming_entry(
                raw_inc, existing_by_id=existing_by_id, parties=parties, owner_excl=owner_excl,
                unlock_lore=unlock_lore, reachable=reachable,
            )
            incoming_ids.add(merged.id)
            prepared.append(merged)

        for prev in existing_appointments:
            if prev.id in incoming_ids:
                continue
            is_secret = not unlock_lore and reachable is not None and prev.location_id not in reachable
            if is_secret:
                prepared.append(prev)
            elif prev.status in ("ongoing", "ongoing_partial"):
                eff_ts = prev.end_requested_at or world_ts
                eff_reason: AppointmentEndRequestReason = prev.end_request_reason or "manual_end"
                prepared.append(
                    prev.model_copy(
                        update={"end_requested_at": eff_ts, "end_request_reason": eff_reason, "meeting_with_hidden": False}
                    )
                )
                if prev.group_id:
                    ended_gids.add(prev.group_id)
                    ended_reasons[prev.group_id] = eff_reason
            elif prev.group_id:
                deleted_pending_gids.add(prev.group_id)

    if has_new_edited_route:
        next_prepared: list[AppointmentEntry] = []
        for a in prepared:
            if a.status in ("ongoing", "ongoing_partial") and a.end_requested_at is None:
                next_prepared.append(
                    a.model_copy(update={"end_requested_at": world_ts, "end_request_reason": "route_override"})
                )
                if a.group_id:
                    ended_gids.add(a.group_id)
                    ended_reasons[a.group_id] = "route_override"
            else:
                next_prepared.append(a)
        prepared = next_prepared

    try:
        validate_meeting_with_targets(
            prepared, owner_kind=owner_kind, owner_id=owner_id,
            valid_character_ids=valid_char_ids, valid_party_ids=valid_party_ids,
        )
        validate_appointment_windows_no_overlap(prepared)
    except ValueError as exc:
        raise _curate_validation_error(exc) from exc

    return prepared, ended_gids, ended_reasons, deleted_pending_gids


def apply_standalone_end_appointment(
    *,
    existing_plan: MovementPlan | None,
    end_appointment_id: str,
    world_ts: str | None,
) -> tuple[MovementPlan, set[str], dict[str, AppointmentEndRequestReason]]:
    """Mark an ongoing/pending appointment with manual_end without overwriting other layers."""
    if existing_plan is None:
        raise DomainBadRequestError("Appointment not found on this schedule.")
    if not world_ts:
        raise DomainBadRequestError("Ending an appointment requires a valid campaign world clock.")
    found = False
    ended_gids: set[str] = set()
    ended_reasons: dict[str, AppointmentEndRequestReason] = {}
    updated_appts: list[AppointmentEntry] = []
    for a in existing_plan.appointments:
        if a.id == end_appointment_id:
            found = True
            eff_ts = a.end_requested_at or world_ts
            eff_reason: AppointmentEndRequestReason = a.end_request_reason or "manual_end"
            updated_appts.append(a.model_copy(update={"end_requested_at": eff_ts, "end_request_reason": eff_reason}))
            if a.group_id:
                ended_gids.add(a.group_id)
                ended_reasons[a.group_id] = eff_reason
        else:
            updated_appts.append(a)
    if not found:
        raise DomainBadRequestError("Appointment not found on this schedule.")
    upd: dict[str, Any] = {"appointments": updated_appts}
    if existing_plan.route_suspended_by_appointment_id == end_appointment_id:
        upd["route_suspended_by_appointment_id"] = None
    if existing_plan.active_appointment_id == end_appointment_id:
        upd["active_appointment_id"] = None
    return existing_plan.model_copy(update=upd), ended_gids, ended_reasons


def _owner_attendee_for(
    owner_kind: Literal["party", "solo"],
    owner_id: str,
    parties: Sequence[PartyRecord],
    exclude_target_char_ids: set[str],
) -> AppointmentAttendee:
    if owner_kind == "party":
        op = next((p for p in parties if p.id == owner_id), None)
        snap = [m for m in (op.member_ids if op else []) if m not in exclude_target_char_ids]
        return AppointmentAttendee(kind="party", id=owner_id, fallback_member_ids=snap)
    return AppointmentAttendee(kind="character", id=owner_id)


def _rebuild_target_plan_with_appointments(
    *,
    existing_plan: MovementPlan | None,
    unit_location_id: str,
    next_appointments: list[AppointmentEntry],
    world: WorldRecord,
    valid_ids: set[str],
    active_loc_id: str | None,
    world_ts: str | None,
) -> MovementPlan | None:
    if existing_plan is None:
        if not next_appointments:
            return None
        return build_movement_plan(
            current_location_id=unit_location_id,
            route_stops=[],
            routine_entries=[],
            appointments=next_appointments,
            edges=world.edges,
            valid_location_ids=valid_ids,
            player_location_id=active_loc_id,
            mode="routine",
            world_timestamp=world_ts,
        )
    paused_status = existing_plan.status if is_plan_paused_in_party(existing_plan) else None
    temp = existing_plan.model_copy(update={"appointments": next_appointments})
    normalized = normalize_plan_after_archive(temp, archived_ids=set())
    if normalized is None:
        return None
    if not next_appointments or world_ts is None:
        return normalized
    if not existing_plan.route_stops:
        rebuilt = build_movement_plan(
            current_location_id=unit_location_id,
            route_stops=[],
            routine_entries=list(existing_plan.routine_entries),
            appointments=next_appointments,
            edges=world.edges,
            valid_location_ids=valid_ids,
            unit_speed_modifier=existing_plan.unit_speed_modifier,
            known_secret_links=list(existing_plan.known_secret_links),
            bypass_blocked_links=list(existing_plan.bypass_blocked_links),
            active_appointment_id=normalized.active_appointment_id,
            player_location_id=active_loc_id,
            mode="routine",
            world_timestamp=world_ts,
        )
        return pause_plan_in_party(rebuilt, paused_status) if paused_status else rebuilt  # type: ignore[arg-type]
    return normalized


def _unit_display_name(
    t_kind: Literal["party", "solo"],
    t_id: str,
    parties_by_id: dict[str, PartyRecord],
    character_names: dict[str, str],
) -> str:
    if t_kind == "party":
        p = parties_by_id.get(t_id)
        return (p.name or "NPC group") if p else "NPC group"
    return character_names.get(t_id, t_id)


def _apply_group_deletes_and_ends(
    target_appts: dict[tuple[Literal["party", "solo"], str], list[AppointmentEntry]],
    changed_keys: set[tuple[Literal["party", "solo"], str]],
    *,
    deleted_pending_gids: set[str],
    ended_gids: set[str],
    ended_reasons: dict[str, AppointmentEndRequestReason],
    world_ts: str | None,
) -> None:
    if not deleted_pending_gids and not ended_gids:
        return
    for ukey, appts in list(target_appts.items()):
        new_list: list[AppointmentEntry] = []
        mutated = False
        for a in appts:
            if a.group_id and a.group_id in deleted_pending_gids and a.status == "pending":
                mutated = True
                continue
            if a.group_id and a.group_id in ended_gids and a.end_requested_at is None:
                new_list.append(
                    a.model_copy(
                        update={
                            "end_requested_at": world_ts,
                            "end_request_reason": ended_reasons.get(a.group_id, "manual_end"),
                        }
                    )
                )
                mutated = True
            else:
                new_list.append(a)
        if mutated:
            target_appts[ukey] = new_list
            changed_keys.add(ukey)


def _mirror_single_appointment(
    a: AppointmentEntry,
    *,
    gid: str,
    owner_kind: Literal["party", "solo"],
    owner_id: str,
    npc_targets: list[tuple[Literal["party", "solo"], str]],
    mirror_to_attendees: bool,
    parties: Sequence[PartyRecord],
    parties_by_id: dict[str, PartyRecord],
    target_appts: dict[tuple[Literal["party", "solo"], str], list[AppointmentEntry]],
    changed_keys: set[tuple[Literal["party", "solo"], str]],
    controlled_ids: AbstractSet[str] = LEGACY_PLAYER_SENTINELS,
) -> None:
    target_set = set(npc_targets)
    for ukey, appts in list(target_appts.items()):
        if ukey not in target_set:
            kept_other = [x for x in appts if not (x.group_id == gid and x.status == "pending")]
            if len(kept_other) != len(appts):
                target_appts[ukey] = kept_other
                changed_keys.add(ukey)

    for t_kind, t_id in npc_targets:
        ukey = (t_kind, t_id)
        existing_list = target_appts.setdefault(ukey, [])
        excl: set[str] = (
            {t_id}
            if t_kind == "solo"
            else {m for m in parties_by_id[t_id].member_ids if m not in controlled_ids}
        )
        owner_att = _owner_attendee_for(owner_kind, owner_id, parties, excl)
        self_kind = "character" if t_kind == "solo" else "party"
        swapped_mw = [
            owner_att,
            *[att for att in a.meeting_with if not (att.kind == self_kind and att.id == t_id)],
        ]
        swapped_mw = _populate_party_fallbacks(swapped_mw, parties=parties, exclude_char_ids=excl)
        existing_mirror = next((x for x in existing_list if x.group_id == gid), None)
        if existing_mirror is not None:
            if existing_mirror.status == "pending":
                mirror_resets_arrival = (
                    a.scheduled_arrival_at != existing_mirror.scheduled_arrival_at
                    or a.location_id != existing_mirror.location_id
                    or a.linger_minutes != existing_mirror.linger_minutes
                )
                mirrored_entry = existing_mirror.model_copy(
                    update={
                        "scheduled_arrival_at": a.scheduled_arrival_at,
                        "location_id": a.location_id,
                        "label": a.label,
                        "linger_minutes": a.linger_minutes,
                        "grace_minutes": a.grace_minutes,
                        "meeting_with": swapped_mw,
                        "arrived_at": None if mirror_resets_arrival else existing_mirror.arrived_at,
                    }
                )
                target_appts[ukey] = [mirrored_entry if x.id == existing_mirror.id else x for x in existing_list]
                changed_keys.add(ukey)
        elif mirror_to_attendees:
            new_mirror = AppointmentEntry(
                id=f"appt_{uuid.uuid4().hex[:8]}",
                scheduled_arrival_at=a.scheduled_arrival_at,
                location_id=a.location_id,
                label=a.label,
                linger_minutes=a.linger_minutes,
                grace_minutes=a.grace_minutes,
                meeting_with=swapped_mw,
                group_id=gid,
                status="pending",
            )
            target_appts[ukey] = [*existing_list, new_mirror]
            changed_keys.add(ukey)


def sync_mirror_and_group_updates(
    *,
    owner_kind: Literal["party", "solo"],
    owner_id: str,
    next_owner_plan: MovementPlan | None,
    ended_gids: set[str],
    ended_reasons: dict[str, AppointmentEndRequestReason],
    deleted_pending_gids: set[str],
    mirror_to_attendees: bool,
    unlock_lore: bool,
    reachable: set[str] | None,
    parties: Sequence[PartyRecord],
    character_states: dict[str, CharacterStateSnapshot],
    character_names: dict[str, str],
    world: WorldRecord,
    valid_ids: set[str],
    active_loc_id: str | None,
    world_ts: str | None,
    controlled_ids: AbstractSet[str] = LEGACY_PLAYER_SENTINELS,
) -> tuple[MovementPlan | None, dict[str, PartyRecord], dict[str, MovementPlan | None]]:
    """Apply D3 group deletions/ends and atomic reciprocal mirroring across target units."""
    parties_by_id = {p.id: p for p in parties}
    owner_key = (owner_kind, owner_id)
    target_appts: dict[tuple[Literal["party", "solo"], str], list[AppointmentEntry]] = {}
    changed_keys: set[tuple[Literal["party", "solo"], str]] = set()

    for p in parties:
        if (p.id != owner_id or owner_kind != "party") and not any(m in controlled_ids for m in p.member_ids) and p.movement_plan:
            target_appts[("party", p.id)] = list(p.movement_plan.appointments)
    for cid, st in character_states.items():
        if (cid != owner_id or owner_kind != "solo") and cid not in controlled_ids and st.movement_plan:
            target_appts[("solo", cid)] = list(st.movement_plan.appointments)

    _apply_group_deletes_and_ends(
        target_appts, changed_keys,
        deleted_pending_gids=deleted_pending_gids, ended_gids=ended_gids,
        ended_reasons=ended_reasons, world_ts=world_ts,
    )

    owner_updated_appts: list[AppointmentEntry] = []
    if next_owner_plan is not None:
        for a in next_owner_plan.appointments:
            is_secret = not unlock_lore and reachable is not None and a.location_id not in reachable
            if a.end_requested_at is not None or is_secret:
                owner_updated_appts.append(a)
                continue
            npc_targets: list[tuple[Literal["party", "solo"], str]] = []
            for att in a.meeting_with:
                if att.kind == "character" and att.id not in controlled_ids and att.id in character_states and ("solo", att.id) != owner_key:
                    npc_targets.append(("solo", att.id))
                elif att.kind == "party":
                    tp = parties_by_id.get(att.id)
                    if tp is not None and not any(m in controlled_ids for m in tp.member_ids) and ("party", att.id) != owner_key:
                        npc_targets.append(("party", att.id))

            gid = a.group_id or (f"apptgrp_{uuid.uuid4().hex[:8]}" if (mirror_to_attendees and npc_targets) else None)
            if gid:
                owner_updated_appts.append(a.model_copy(update={"group_id": gid}))
                _mirror_single_appointment(
                    a, gid=gid, owner_kind=owner_kind, owner_id=owner_id, npc_targets=npc_targets,
                    mirror_to_attendees=mirror_to_attendees, parties=parties, parties_by_id=parties_by_id,
                    target_appts=target_appts, changed_keys=changed_keys, controlled_ids=controlled_ids,
                )
            else:
                owner_updated_appts.append(a)

        next_owner_plan = next_owner_plan.model_copy(update={"appointments": owner_updated_appts})

    updated_parties_map: dict[str, PartyRecord] = {}
    updated_char_plans: dict[str, MovementPlan | None] = {}
    for ukey in changed_keys:
        t_kind, t_id = ukey
        appts = sorted(target_appts[ukey], key=lambda item: item.scheduled_arrival_at)
        try:
            validate_appointment_windows_no_overlap(appts)
        except ValueError as exc:
            t_name = _unit_display_name(t_kind, t_id, parties_by_id, character_names)
            logger.warning(
                "Mirror overlap rejected for %s %s: %s",
                t_kind, sanitize_log_value(t_id), sanitize_log_value(str(exc)),
            )
            raise DomainBadRequestError(
                f"Appointment overlaps with {t_name}'s existing schedule.",
                internal_detail=str(exc),
            ) from exc
        if t_kind == "party":
            tp = parties_by_id[t_id]
            next_tp = _rebuild_target_plan_with_appointments(
                existing_plan=tp.movement_plan, unit_location_id=tp.location_id, next_appointments=appts,
                world=world, valid_ids=valid_ids, active_loc_id=active_loc_id, world_ts=world_ts,
            )
            updated_parties_map[t_id] = tp.model_copy(update={"movement_plan": next_tp})
        else:
            st = character_states[t_id]
            next_sp = _rebuild_target_plan_with_appointments(
                existing_plan=st.movement_plan, unit_location_id=st.current_location_id, next_appointments=appts,
                world=world, valid_ids=valid_ids, active_loc_id=active_loc_id, world_ts=world_ts,
            )
            target_party = next((p for p in parties if t_id in p.member_ids), None)
            if next_sp is not None and target_party is not None:
                p_status: Literal["paused_in_player_party", "paused_in_npc_party"] = (
                    "paused_in_player_party"
                    if any(m in controlled_ids for m in target_party.member_ids)
                    else "paused_in_npc_party"
                )
                next_sp = pause_plan_in_party(next_sp, p_status)
            updated_char_plans[t_id] = next_sp

    return next_owner_plan, updated_parties_map, updated_char_plans


def persist_plan_and_mirror_updates_conn(
    conn: sqlite3.Connection,
    *,
    leaf_turn_id: str,
    final_parties: Sequence[PartyRecord],
    parties_changed: bool,
    char_plan_updates: dict[str, MovementPlan | None],
) -> None:
    """Persist owner and mirrored unit MovementPlans atomically within one transaction."""
    if parties_changed:
        conn.execute(
            "UPDATE world_state_snapshots SET parties_json = ? WHERE turn_id = ?",
            (json.dumps([p.model_dump() for p in final_parties]), leaf_turn_id),
        )
    for cid, cplan in char_plan_updates.items():
        conn.execute(
            "UPDATE character_states SET movement_plan_json = ? WHERE turn_id = ? AND character_id = ?",
            (_dump_movement_plan_json(cplan), leaf_turn_id, cid),
        )
