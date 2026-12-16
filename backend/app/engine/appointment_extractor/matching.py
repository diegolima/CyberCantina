"""Pre-filters, attendee token resolution, plan rebuild, and co-present mirroring."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal
import uuid

from app.engine.movement import (
    build_movement_plan,
    has_spelled_clock_time,
    reroute_movement_plan_after_relocation,
)
from app.schemas.actor_identity import is_controlled_actor, party_contains_controlled_actor
from app.schemas.character import CharacterRecord, CharacterStateSnapshot
from app.schemas.party import (
    AppointmentAttendee,
    AppointmentEntry,
    MAX_APPOINTMENT_ATTENDEES,
    MAX_APPOINTMENTS_PER_PLAN,
    MovementPlan,
    PartyRecord,
    USER_PARTY_MEMBER_ID,
    _sort_and_validate_appointments,
    is_plan_paused_in_party,
    validate_appointment_windows_no_overlap,
)
from app.schemas.world import LocationEdge

_COMMIT_HINTS = (
    "meet",
    "meeting",
    "appointment",
    "rendezvous",
    "see you",
    "be there",
    "show up",
    "arrive at",
    "schedule",
    "reschedule",
    "postpone",
    "push back",
    "move our",
    "cancel",
    "call off",
    "called off",
    "won't make",
    "can't make",
    "raincheck",
)

_CANCEL_OR_RESCHEDULE_HINTS = (
    "cancel",
    "call off",
    "called off",
    "postpone",
    "reschedule",
    "move our",
    "push back",
    "won't make",
    "can't make",
    "forget our",
    "forget the meeting",
    "raincheck",
    "rain check",
)

_END_HINTS = (
    "wrap up",
    "wrapping up",
    "call it a day",
    "call this off",
    "cut it short",
    "cut this short",
    "cut short",
    "end the meeting",
    "end our meeting",
    "end this meeting",
    "leave early",
    "head out",
    "head off",
    "part ways",
    "parting ways",
    "done talking",
    "we're done",
    "that's all",
    "gotta go",
    "have to go",
    "need to go",
    "must leave",
    "get going",
    "excuse myself",
    "excuse himself",
    "excuse herself",
    "steps out",
    "walks out",
    "takes his leave",
    "takes her leave",
    "takes their leave",
    "finish up",
    "finished meeting",
    "dismiss",
)

_EXPLICIT_TEMPORAL_TOKENS = (
    "o'clock",
    "next monday",
    "next tuesday",
    "next wednesday",
    "next thursday",
    "next friday",
    "next saturday",
    "next sunday",
)

_TIME_HINTS = (
    *_EXPLICIT_TEMPORAL_TOKENS,
    "tomorrow",
    "tonight",
    "this evening",
    "next morning",
    "noon",
    "midnight",
    "dawn",
    "dusk",
    "sunrise",
    "sunset",
    "morning",
    "afternoon",
    "evening",
    "later today",
    "next day",
    "next week",
    "at ",
)

_REL_OFFSET_UNITS = (
    "hours",
    "hour",
    "hrs",
    "hr",
    "minutes",
    "minute",
    "mins",
    "min",
    "days",
    "day",
)


def _has_hhmm_token(text: str) -> bool:
    """Linear O(n) check for an HH:MM or H:MM clock substring."""
    n = len(text)
    idx = 0
    while idx < n:
        colon = text.find(":", idx)
        if colon == -1:
            return False
        if (
            colon >= 1
            and colon + 2 < n
            and text[colon - 1].isdigit()
            and text[colon + 1].isdigit()
            and text[colon + 2].isdigit()
        ):
            return True
        idx = colon + 1
    return False


def _has_ampm_token(text: str) -> bool:
    """Linear O(n) check for `<digit>[ ]am|pm` clock expressions."""
    n = len(text)
    for suffix in ("am", "pm"):
        idx = 0
        while idx < n:
            pos = text.find(suffix, idx)
            if pos == -1:
                break
            after_ok = pos + 2 == n or not text[pos + 2].isalpha()
            before_digit = pos >= 1 and text[pos - 1].isdigit()
            before_spaced_digit = pos >= 2 and text[pos - 1] == " " and text[pos - 2].isdigit()
            if after_ok and (before_digit or before_spaced_digit):
                return True
            idx = pos + 2
    return False


def _has_relative_offset_token(text: str) -> bool:
    """Linear O(n) check for `in <digits> <hour|min|day>[s]` offset phrases."""
    n = len(text)
    idx = 0
    while idx < n:
        pos = text.find("in ", idx)
        if pos == -1:
            return False
        if pos > 0 and text[pos - 1].isalnum():
            idx = pos + 3
            continue
        cur = pos + 3
        digit_start = cur
        while cur < n and text[cur].isdigit():
            cur += 1
        if cur > digit_start and cur < n and text[cur] == " ":
            unit_pos = cur + 1
            for unit in _REL_OFFSET_UNITS:
                end_pos = unit_pos + len(unit)
                if text.startswith(unit, unit_pos) and (end_pos == n or not text[end_pos].isalpha()):
                    return True
        idx = pos + 3
    return False


def should_run_appointment_end_check(
    user_message: str,
    raw_prose: str,
    has_ongoing_appointments: bool,
) -> bool:
    """Linear O(n) pre-filter checking whether dialogue suggests ending an ongoing meeting."""
    if not has_ongoing_appointments:
        return False
    combined = f"{user_message or ''} {raw_prose or ''}".lower()
    if not combined.strip():
        return False
    return any(combined.find(tok) != -1 for tok in _END_HINTS)


def should_run_appointment_extractor(
    user_message: str,
    raw_prose: str,
    has_pending_appointments: bool,
) -> bool:
    """Deterministic linear pre-filter skipping turns without appointment dialogue."""
    combined = f"{user_message or ''} {raw_prose or ''}".lower()
    if not combined.strip():
        return False
    if has_pending_appointments and any(tok in combined for tok in _CANCEL_OR_RESCHEDULE_HINTS):
        return True
    if (
        _has_hhmm_token(combined)
        or _has_ampm_token(combined)
        or _has_relative_offset_token(combined)
        or has_spelled_clock_time(combined)
        or any(tok in combined for tok in _EXPLICIT_TEMPORAL_TOKENS)
    ):
        return True
    has_commit = any(tok in combined for tok in _COMMIT_HINTS)
    return has_commit and any(tok in combined for tok in _TIME_HINTS)


def resolve_meeting_with_tokens(
    tokens: Sequence[str],
    *,
    owner_kind: Literal["character", "party"],
    owner_id: str,
    co_present_characters: Sequence[CharacterRecord],
    co_present_npc_parties: Sequence[PartyRecord],
    known_characters: Sequence[CharacterRecord] = (),
    all_parties: Sequence[PartyRecord] = (),
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> list[AppointmentAttendee]:
    """Resolve extracted participant tokens into validated AppointmentAttendee records."""
    chars_by_id: dict[str, CharacterRecord] = {}
    for ch in (*co_present_characters, *known_characters):
        chars_by_id.setdefault(ch.id, ch)
    parties_by_id: dict[str, PartyRecord] = {}
    for p in (*co_present_npc_parties, *all_parties):
        parties_by_id.setdefault(p.id, p)
    eff_player_id = (player_actor_id or "").strip() or (persona_character_id or "").strip()
    owner_excl = (
        {owner_id}
        if owner_kind == "character"
        else (
            {
                m
                for m in parties_by_id[owner_id].member_ids
                if not is_controlled_actor(
                    m,
                    active_pov_actor_id=player_actor_id,
                    persona_character_id=persona_character_id,
                )
            }
            if owner_id in parties_by_id
            else set()
        )
    )
    out: list[AppointmentAttendee] = []
    seen_keys: set[str] = set()
    for raw in tokens:
        tok = str(raw or "").strip()
        if not tok:
            continue
        low = tok.casefold()
        att: AppointmentAttendee | None = None
        if low in ("player", "user", USER_PARTY_MEMBER_ID.casefold()):
            if eff_player_id and not (owner_kind == "character" and eff_player_id == owner_id):
                att = AppointmentAttendee(kind="character", id=eff_player_id)
            else:
                att = AppointmentAttendee(kind="player", id=USER_PARTY_MEMBER_ID)
        else:
            cid = tok[10:].strip() if low.startswith("character:") else (tok[5:].strip() if low.startswith("char:") else "")
            pid = tok[6:].strip() if low.startswith("party:") else ""
            if cid and cid in chars_by_id:
                ch = chars_by_id[cid]
                if not (owner_kind == "character" and ch.id == owner_id):
                    att = AppointmentAttendee(kind="character", id=ch.id)
            elif pid and pid in parties_by_id:
                p = parties_by_id[pid]
                if not (owner_kind == "party" and p.id == owner_id):
                    fb = [
                        m
                        for m in p.member_ids
                        if m not in owner_excl
                        and not is_controlled_actor(
                            m,
                            active_pov_actor_id=player_actor_id,
                            persona_character_id=persona_character_id,
                        )
                    ]
                    att = AppointmentAttendee(kind="party", id=p.id, fallback_member_ids=fb)
            elif tok in chars_by_id:
                if not (owner_kind == "character" and tok == owner_id):
                    att = AppointmentAttendee(kind="character", id=tok)
            elif tok in parties_by_id:
                if not (owner_kind == "party" and tok == owner_id):
                    fb = [
                        m
                        for m in parties_by_id[tok].member_ids
                        if m not in owner_excl
                        and not is_controlled_actor(
                            m,
                            active_pov_actor_id=player_actor_id,
                            persona_character_id=persona_character_id,
                        )
                    ]
                    att = AppointmentAttendee(kind="party", id=tok, fallback_member_ids=fb)
            else:
                char_matches = [c for c in chars_by_id.values() if c.name.strip().casefold() == low]
                if len(char_matches) == 1 and not (owner_kind == "character" and char_matches[0].id == owner_id):
                    att = AppointmentAttendee(kind="character", id=char_matches[0].id)
                else:
                    party_matches = [p for p in parties_by_id.values() if (p.name or "").strip().casefold() == low]
                    if len(party_matches) == 1 and not (owner_kind == "party" and party_matches[0].id == owner_id):
                        p = party_matches[0]
                        fb = [
                            m
                            for m in p.member_ids
                            if m not in owner_excl
                            and not is_controlled_actor(
                                m,
                                active_pov_actor_id=player_actor_id,
                                persona_character_id=persona_character_id,
                            )
                        ]
                        att = AppointmentAttendee(kind="party", id=p.id, fallback_member_ids=fb)
        if att is not None and att.key not in seen_keys:
            seen_keys.add(att.key)
            out.append(att)
            if len(out) >= MAX_APPOINTMENT_ATTENDEES:
                break
    return out


def rebuild_unit_plan_with_appointments(
    *,
    existing_plan: MovementPlan | None,
    next_appointments: list[AppointmentEntry],
    current_location_id: str,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    player_location_id: str | None,
    world_timestamp: str,
) -> MovementPlan | None:
    """Rebuild a unit's MovementPlan after an appointment add/reschedule/cancel."""
    if (
        not next_appointments
        and existing_plan is not None
        and not existing_plan.route_stops
        and not existing_plan.target_location_ids
        and not existing_plan.routine_entries
    ):
        if is_plan_paused_in_party(existing_plan):
            return existing_plan.model_copy(
                update={"appointments": [], "active_appointment_id": None}
            )
        return None

    sorted_appts = _sort_and_validate_appointments(next_appointments) if next_appointments else []
    if existing_plan is not None and (
        existing_plan.mode == "manual" or is_plan_paused_in_party(existing_plan)
    ):
        valid_ids = {a.id for a in sorted_appts}
        active_id = (
            existing_plan.active_appointment_id
            if existing_plan.active_appointment_id in valid_ids
            else None
        )
        return existing_plan.model_copy(
            update={"appointments": sorted_appts, "active_appointment_id": active_id}
        )

    routine_entries = list(existing_plan.routine_entries) if existing_plan else []
    if not sorted_appts and not routine_entries:
        return None
    if existing_plan is not None and routine_entries and not existing_plan.route_stops:
        valid_ids = {a.id for a in sorted_appts}
        active_id = (
            existing_plan.active_appointment_id
            if existing_plan.active_appointment_id in valid_ids
            else None
        )
        seeded = existing_plan.model_copy(
            update={
                "mode": "routine",
                "appointments": sorted_appts,
                "active_appointment_id": active_id,
            }
        )
        return reroute_movement_plan_after_relocation(
            seeded,
            current_location_id,
            edges,
            valid_location_ids=valid_location_ids,
            player_location_id=player_location_id,
            world_timestamp=world_timestamp,
        )
    return build_movement_plan(
        mode="routine",
        current_location_id=current_location_id,
        routine_entries=routine_entries or None,
        appointments=sorted_appts or None,
        unit_speed_modifier=existing_plan.unit_speed_modifier if existing_plan else 1.0,
        known_secret_links=list(existing_plan.known_secret_links) if existing_plan else (),
        bypass_blocked_links=list(existing_plan.bypass_blocked_links) if existing_plan else (),
        edges=edges,
        valid_location_ids=valid_location_ids,
        player_location_id=player_location_id,
        world_timestamp=world_timestamp,
    )


def mirror_copresent_added_entry(
    *,
    source_kind: Literal["character", "party"],
    source_id: str,
    created: AppointmentEntry,
    updated_char_plans: dict[str, MovementPlan | None],
    updated_party_plans: dict[str, MovementPlan | None],
    co_present_characters: Sequence[CharacterRecord],
    character_states: dict[str, CharacterStateSnapshot],
    char_plans: dict[str, MovementPlan | None],
    co_present_npc_parties: Sequence[PartyRecord],
    party_plans: dict[str, MovementPlan | None],
    edges: Sequence[LocationEdge],
    valid_loc_ids: set[str],
    player_location_id: str | None,
    world_timestamp: str,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> AppointmentEntry:
    """Best-effort reciprocal mirroring strictly onto co-present NPC characters and NPC parties."""
    char_by_id = {c.id: c for c in co_present_characters}
    eff_ctrl_persona = (
        persona_character_id
        if (not player_actor_id or player_actor_id == persona_character_id)
        else None
    )
    party_by_id = {
        p.id: p
        for p in co_present_npc_parties
        if not party_contains_controlled_actor(
            p.member_ids,
            active_pov_actor_id=player_actor_id,
            persona_character_id=eff_ctrl_persona,
        )
    }
    targets: list[tuple[Literal["character", "party"], str]] = []
    for att in created.meeting_with:
        if att.kind == "character" and att.id in char_by_id and not (source_kind == "character" and att.id == source_id):
            targets.append(("character", att.id))
        elif att.kind == "party" and att.id in party_by_id and not (source_kind == "party" and att.id == source_id):
            targets.append(("party", att.id))
    if not targets:
        return created
    gid = created.group_id or f"apptgrp_{uuid.uuid4().hex[:8]}"
    source_att = AppointmentAttendee(kind=source_kind, id=source_id)
    for t_kind, t_id in targets:
        cur_p = (
            updated_char_plans.get(t_id, char_plans.get(t_id))
            if t_kind == "character"
            else updated_party_plans.get(t_id, party_plans.get(t_id))
        )
        cur_appts = list(cur_p.appointments) if cur_p else []
        if len(cur_appts) >= MAX_APPOINTMENTS_PER_PLAN or any(
            a.scheduled_arrival_at == created.scheduled_arrival_at for a in cur_appts
        ):
            continue
        mw = [source_att, *(a for a in created.meeting_with if not (a.kind == t_kind and a.id == t_id))][:MAX_APPOINTMENT_ATTENDEES]
        mirror = created.model_copy(update={"id": f"appt_{uuid.uuid4().hex[:8]}", "group_id": gid, "meeting_with": mw})
        cand = sorted([*cur_appts, mirror], key=lambda item: item.scheduled_arrival_at)
        try:
            validate_appointment_windows_no_overlap(cand)
        except ValueError:
            continue
        cur_loc = (
            character_states[t_id].current_location_id
            if t_kind == "character" and t_id in character_states
            else (party_by_id[t_id].location_id if t_id in party_by_id else (player_location_id or created.location_id))
        )
        rebuilt = rebuild_unit_plan_with_appointments(
            existing_plan=cur_p,
            next_appointments=cand,
            current_location_id=cur_loc,
            edges=edges,
            valid_location_ids=valid_loc_ids,
            player_location_id=player_location_id,
            world_timestamp=world_timestamp,
        )
        if t_kind == "character":
            updated_char_plans[t_id] = rebuilt
            char_plans[t_id] = rebuilt
        else:
            updated_party_plans[t_id] = rebuilt
            party_plans[t_id] = rebuilt
    return created.model_copy(update={"group_id": gid})
