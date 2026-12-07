"""Opt-in Phase 5 Clerk extraction for explicitly agreed dialogue appointments."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta
import logging
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import ModelProfile, settings
from app.engine.llm_client import llm_client
from app.engine.movement import (
    build_movement_plan,
    is_world_clock_parseable,
    parse_routine_world_timestamp,
)
from app.engine.telemetry import telemetry_phase_scope
from app.prompts import DEFAULT_APPOINTMENT_EXTRACTOR_SYSTEM
from app.schemas.character import CharacterRecord, CharacterStateSnapshot, sanitize_character_markup
from app.schemas.party import (
    AppointmentEntry,
    DEFAULT_APPOINTMENT_GRACE_MINUTES,
    DEFAULT_APPOINTMENT_LINGER_MINUTES,
    MAX_APPOINTMENTS_PER_PLAN,
    MAX_APPOINTMENT_GRACE_MINUTES,
    MAX_APPOINTMENT_LINGER_MINUTES,
    MIN_APPOINTMENT_GRACE_MINUTES,
    MovementEvent,
    MovementPlan,
    PartyRecord,
    USER_PARTY_MEMBER_ID,
    _sort_and_validate_appointments,
    format_canonical_world_timestamp,
    is_plan_paused_in_party,
    parse_canonical_world_timestamp,
)
from app.schemas.world import LocationEdge, LocationNode
from app.security.log_sanitize import sanitize_log_value

logger = logging.getLogger("cybercantina.engine.appointment_extractor")

MAX_EXTRACTION_OPS = 6
MAX_FUTURE_DAYS = 30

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

_EXPLICIT_TEMPORAL_TOKENS = (
    "tomorrow",
    "tonight",
    "this evening",
    "next morning",
    "noon",
    "midnight",
    "dawn",
    "dusk",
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
        or any(tok in combined for tok in _EXPLICIT_TEMPORAL_TOKENS)
    ):
        return True
    has_commit = any(tok in combined for tok in _COMMIT_HINTS)
    return has_commit and any(tok in combined for tok in _TIME_HINTS)


class AppointmentExtractionOp(BaseModel):
    """Single extracted dialogue appointment add/reschedule/cancel operation."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=list(schema.get("properties", {}).keys())
        )
    )

    op: Literal["add", "reschedule", "cancel"]
    explicitly_agreed: bool = False
    unit_kind: Literal["character", "party"]
    unit_id: str = Field(..., description="Exact co-present character or NPC party ID.")
    appointment_id: str = Field(
        default="",
        description="Existing appointment ID for reschedule/cancel; empty string for add.",
    )
    scheduled_arrival_at: str = Field(
        default="",
        description="Canonical YYYY-MM-DD HH:MM future timestamp for add/reschedule.",
    )
    location_id: str = Field(
        default="",
        description="Exact Allowed Locations ID for add or relocated reschedule.",
    )
    label: str = Field(default="", description="Concise 2-8 word appointment purpose.")
    linger_minutes: int = Field(default=DEFAULT_APPOINTMENT_LINGER_MINUTES)
    grace_minutes: int = Field(default=DEFAULT_APPOINTMENT_GRACE_MINUTES)


class AppointmentExtractionResult(BaseModel):
    """Constrained Clerk output containing dialogue appointment mutations."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=list(schema.get("properties", {}).keys())
        )
    )

    operations: list[AppointmentExtractionOp] = Field(default_factory=list, max_length=6)


@dataclass
class AppointmentExtractionApplyResult:
    """Validated post-turn appointment updates and movement events."""

    updated_char_plans: dict[str, MovementPlan | None] = field(default_factory=dict)
    updated_party_plans: dict[str, MovementPlan | None] = field(default_factory=dict)
    movement_events: list[MovementEvent] = field(default_factory=list)
    source: Literal["skipped_prefilter", "llm", "offline_fallback", "error"] = "skipped_prefilter"


def _clean_text(raw: Any, *, max_len: int = 120) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = sanitize_character_markup(raw, single_line=True)
    return " ".join(cleaned.split())[:max_len]


def _resolve_allowed_location_id(
    raw_token: str,
    allowed_locs: Sequence[LocationNode],
) -> str | None:
    token = str(raw_token or "").strip()
    if not token:
        return None
    for loc in allowed_locs:
        if loc.id == token:
            return loc.id
    low = token.casefold()
    for loc in allowed_locs:
        if loc.id.casefold() == low:
            return loc.id
    matches = [loc.id for loc in allowed_locs if loc.name.strip().casefold() == low]
    return matches[0] if len(matches) == 1 else None


def _rebuild_unit_plan_with_appointments(
    *,
    existing_plan: MovementPlan | None,
    next_appointments: list[AppointmentEntry],
    current_location_id: str,
    edges: Sequence[LocationEdge],
    valid_location_ids: set[str],
    player_location_id: str | None,
    world_timestamp: str,
) -> MovementPlan | None:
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


def _apply_op_to_appointments(
    op: AppointmentExtractionOp,
    *,
    current_appts: list[AppointmentEntry],
    allowed_locations: Sequence[LocationNode],
    now_dt: Any,
    max_dt: Any,
) -> tuple[list[AppointmentEntry] | None, str | None, str | None]:
    """Validate and apply one op. Returns `(next_appts, target_loc_id, summary_verb)`."""
    if not op.explicitly_agreed:
        return None, None, None
    if op.op == "cancel":
        appt_id = op.appointment_id.strip()
        target = next((a for a in current_appts if a.id == appt_id), None)
        if target is None:
            return None, None, None
        return [a for a in current_appts if a.id != appt_id], target.location_id, "cancelled"

    ts_tuple = parse_canonical_world_timestamp(op.scheduled_arrival_at)
    dt = parse_routine_world_timestamp(op.scheduled_arrival_at) if ts_tuple is not None else None
    if ts_tuple is None or dt is None or dt <= now_dt or dt > max_dt:
        return None, None, None
    canon_ts = format_canonical_world_timestamp(ts_tuple)

    linger = max(0, min(MAX_APPOINTMENT_LINGER_MINUTES, int(op.linger_minutes)))
    grace = max(MIN_APPOINTMENT_GRACE_MINUTES, min(MAX_APPOINTMENT_GRACE_MINUTES, int(op.grace_minutes)))
    clean_label = _clean_text(op.label, max_len=120) or None

    if op.op == "reschedule":
        appt_id = op.appointment_id.strip()
        orig = next((a for a in current_appts if a.id == appt_id), None)
        if orig is None:
            return None, None, None
        raw_loc = op.location_id.strip()
        loc_id = (
            _resolve_allowed_location_id(raw_loc, allowed_locations)
            if raw_loc
            else (orig.location_id if _resolve_allowed_location_id(orig.location_id, allowed_locations) else None)
        )
        if not loc_id:
            return None, None, None
        others = [a for a in current_appts if a.id != appt_id]
        if any(a.scheduled_arrival_at == canon_ts for a in others):
            return None, None, None
        updated = orig.model_copy(
            update={
                "scheduled_arrival_at": canon_ts,
                "location_id": loc_id,
                "label": clean_label or orig.label,
                "linger_minutes": linger,
                "grace_minutes": grace,
                "arrived_at": None,
            }
        )
        return _sort_and_validate_appointments([*others, updated]), loc_id, "rescheduled"

    # op == "add"
    if len(current_appts) >= MAX_APPOINTMENTS_PER_PLAN:
        return None, None, None
    loc_id = _resolve_allowed_location_id(op.location_id, allowed_locations)
    if not loc_id or any(a.scheduled_arrival_at == canon_ts for a in current_appts):
        return None, None, None
    try:
        new_appt = AppointmentEntry(
            scheduled_arrival_at=canon_ts,
            location_id=loc_id,
            label=clean_label,
            linger_minutes=linger,
            grace_minutes=grace,
        )
        return _sort_and_validate_appointments([*current_appts, new_appt]), loc_id, "scheduled"
    except (ValueError, ValidationError):
        return None, None, None


def _build_extraction_user_prompt(
    *,
    world_timestamp: str,
    user_message: str,
    turn_prose: str,
    allowed_locations: Sequence[LocationNode],
    co_present_characters: Sequence[CharacterRecord],
    char_plans: dict[str, MovementPlan | None],
    co_present_npc_parties: Sequence[PartyRecord],
    party_plans: dict[str, MovementPlan | None],
) -> str:
    loc_lines = [f"- {loc.id}: {loc.name}" for loc in allowed_locations[:40]]
    unit_lines: list[str] = []
    for ch in co_present_characters:
        plan = char_plans.get(ch.id)
        appts = list(plan.appointments) if plan else []
        pending = ", ".join(
            f"{a.id}@{a.scheduled_arrival_at}->{a.location_id}" + (f"({a.label})" if a.label else "")
            for a in appts[:6]
        )
        unit_lines.append(
            f"- character id={ch.id} name={ch.name} | pending_appointments=[{pending or 'none'}]"
        )
    for party in co_present_npc_parties:
        plan = party_plans.get(party.id)
        appts = list(plan.appointments) if plan else []
        pending = ", ".join(
            f"{a.id}@{a.scheduled_arrival_at}->{a.location_id}" + (f"({a.label})" if a.label else "")
            for a in appts[:6]
        )
        unit_lines.append(
            f"- party id={party.id} name={party.name or 'NPC Group'} | pending_appointments=[{pending or 'none'}]"
        )
    return (
        f"Current World Timestamp: {world_timestamp}\n\n"
        f"Co-Present Units:\n{chr(10).join(unit_lines)}\n\n"
        f"Allowed Locations:\n{chr(10).join(loc_lines)}\n\n"
        f"Player Dialogue / Action: {_clean_text(user_message, max_len=500)}\n"
        f"Scene Turn Prose: {_clean_text(turn_prose, max_len=1200)}\n\n"
        "Extract ONLY explicitly agreed future appointments, reschedules, or cancellations."
    )


def _apply_ops_to_units(
    operations: Sequence[AppointmentExtractionOp],
    *,
    allowed_locations: Sequence[LocationNode],
    edges: Sequence[LocationEdge],
    co_present_characters: Sequence[CharacterRecord],
    character_states: dict[str, CharacterStateSnapshot],
    char_plans: dict[str, MovementPlan | None],
    co_present_npc_parties: Sequence[PartyRecord],
    party_plans: dict[str, MovementPlan | None],
    player_location_id: str | None,
    world_timestamp: str,
    now_dt: Any,
    max_dt: Any,
    source: Literal["skipped_prefilter", "llm", "offline_fallback", "error"],
) -> AppointmentExtractionApplyResult:
    char_by_id = {ch.id: ch for ch in co_present_characters}
    party_by_id = {p.id: p for p in co_present_npc_parties if USER_PARTY_MEMBER_ID not in p.member_ids}
    loc_name_map = {loc.id: loc.name for loc in allowed_locations}
    valid_loc_ids = set(loc_name_map.keys())
    result = AppointmentExtractionApplyResult(source=source)

    for op in list(operations)[:MAX_EXTRACTION_OPS]:
        raw_uid = op.unit_id.strip()
        is_char = op.unit_kind == "character" and raw_uid in char_by_id
        is_party = op.unit_kind == "party" and raw_uid in party_by_id
        if not is_char and not is_party:
            continue
        cur_plan = (
            result.updated_char_plans.get(raw_uid, char_plans.get(raw_uid))
            if is_char
            else result.updated_party_plans.get(raw_uid, party_plans.get(raw_uid))
        )
        cur_appts = list(cur_plan.appointments) if cur_plan else []
        next_appts, loc_id, verb = _apply_op_to_appointments(
            op,
            current_appts=cur_appts,
            allowed_locations=allowed_locations,
            now_dt=now_dt,
            max_dt=max_dt,
        )
        if next_appts is None or loc_id is None or verb is None:
            continue
        cur_loc = (
            character_states[raw_uid].current_location_id
            if is_char and raw_uid in character_states
            else (party_by_id[raw_uid].location_id if is_party else (player_location_id or loc_id))
        )
        rebuilt = _rebuild_unit_plan_with_appointments(
            existing_plan=cur_plan,
            next_appointments=next_appts,
            current_location_id=cur_loc,
            edges=edges,
            valid_location_ids=valid_loc_ids,
            player_location_id=player_location_id,
            world_timestamp=world_timestamp,
        )
        unit_name = char_by_id[raw_uid].name if is_char else (party_by_id[raw_uid].name or "NPC Group")
        if is_char:
            result.updated_char_plans[raw_uid] = rebuilt
            char_plans[raw_uid] = rebuilt
        else:
            result.updated_party_plans[raw_uid] = rebuilt
            party_plans[raw_uid] = rebuilt
        result.movement_events.append(
            MovementEvent(
                unit_kind="solo" if is_char else "party",
                unit_id=raw_uid,
                unit_name=unit_name,
                character_id=raw_uid if is_char else None,
                party_id=raw_uid if is_party else None,
                kind="auto_extracted_appointment",
                from_location_id=cur_loc,
                to_location_id=loc_id,
                note=f"{unit_name} {verb} an appointment at {loc_name_map.get(loc_id, loc_id)}.",
            )
        )
    return result


async def extract_and_apply_dialogue_appointments(
    *,
    world_timestamp: str,
    user_message: str,
    turn_prose: str,
    edges: Sequence[LocationEdge],
    allowed_locations: Sequence[LocationNode],
    co_present_characters: Sequence[CharacterRecord],
    character_states: dict[str, CharacterStateSnapshot],
    co_present_npc_parties: Sequence[PartyRecord],
    player_location_id: str | None = None,
    clerk_profile: ModelProfile | None = None,
    llm_client_override: Any | None = None,
    prompt_template: str | None = None,
) -> AppointmentExtractionApplyResult:
    """Opt-in Clerk dialogue extraction adding, reschedule, or cancelling appointments."""
    now_dt = parse_routine_world_timestamp(world_timestamp)
    if now_dt is None or not is_world_clock_parseable(world_timestamp) or not allowed_locations:
        return AppointmentExtractionApplyResult(source="skipped_prefilter")
    if not co_present_characters and not co_present_npc_parties:
        return AppointmentExtractionApplyResult(source="skipped_prefilter")

    char_plans: dict[str, MovementPlan | None] = {
        ch.id: (character_states[ch.id].movement_plan if ch.id in character_states else None)
        for ch in co_present_characters
    }
    party_plans: dict[str, MovementPlan | None] = {
        p.id: p.movement_plan
        for p in co_present_npc_parties
        if USER_PARTY_MEMBER_ID not in p.member_ids
    }
    has_pending = any(p and p.appointments for p in char_plans.values()) or any(
        p and p.appointments for p in party_plans.values()
    )
    if not should_run_appointment_extractor(user_message, turn_prose, has_pending):
        return AppointmentExtractionApplyResult(source="skipped_prefilter")

    active_llm = llm_client_override or llm_client
    active_profile = clerk_profile or settings.clerk_profile
    system_prompt = (prompt_template or DEFAULT_APPOINTMENT_EXTRACTOR_SYSTEM).strip()
    user_prompt = _build_extraction_user_prompt(
        world_timestamp=world_timestamp,
        user_message=user_message,
        turn_prose=turn_prose,
        allowed_locations=allowed_locations,
        co_present_characters=co_present_characters,
        char_plans=char_plans,
        co_present_npc_parties=co_present_npc_parties,
        party_plans=party_plans,
    )

    try:
        with telemetry_phase_scope("phase5_clerk", "Extract Dialogue Appointments"):
            llm_res = await active_llm.complete_structured(
                [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                AppointmentExtractionResult,
                profile=active_profile,
                required_properties=list(AppointmentExtractionResult.model_fields.keys()),
            )
    except Exception as exc:
        logger.debug(
            "Dialogue appointment extraction skipped: %s",
            sanitize_log_value(type(exc).__name__),
        )
        if settings.allow_offline_fallback:
            llm_res = AppointmentExtractionResult(operations=[])
            source: Literal["llm", "offline_fallback", "error"] = "offline_fallback"
        else:
            return AppointmentExtractionApplyResult(source="error")
    else:
        source = "llm"

    return _apply_ops_to_units(
        llm_res.operations or [],
        allowed_locations=allowed_locations,
        edges=edges,
        co_present_characters=co_present_characters,
        character_states=character_states,
        char_plans=char_plans,
        co_present_npc_parties=co_present_npc_parties,
        party_plans=party_plans,
        player_location_id=player_location_id,
        world_timestamp=world_timestamp,
        now_dt=now_dt,
        max_dt=now_dt + timedelta(days=MAX_FUTURE_DAYS),
        source=source,
    )
