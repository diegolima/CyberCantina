"""Opt-in Phase 5 Clerk extraction for explicitly agreed dialogue appointments."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta
import logging
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import ModelProfile, settings
from app.engine.appointment_extractor.matching import (
    mirror_copresent_added_entry,
    rebuild_unit_plan_with_appointments,
    resolve_meeting_with_tokens,
    should_run_appointment_end_check,
    should_run_appointment_extractor,
)
from app.engine.llm_client import llm_client
from app.engine.movement import (
    is_world_clock_parseable,
    parse_routine_world_timestamp,
)
from app.engine.telemetry import telemetry_phase_scope
from app.prompts import DEFAULT_APPOINTMENT_EXTRACTOR_SYSTEM
from app.schemas.actor_identity import party_contains_controlled_actor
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
    parse_canonical_world_timestamp,
    validate_appointment_windows_no_overlap,
)
from app.schemas.world import LocationEdge, LocationNode
from app.security.log_sanitize import sanitize_log_value

__all__ = [
    "AppointmentExtractionApplyResult",
    "AppointmentExtractionOp",
    "AppointmentExtractionResult",
    "extract_and_apply_dialogue_appointments",
    "llm_client",
    "settings",
    "should_run_appointment_end_check",
    "should_run_appointment_extractor",
]

logger = logging.getLogger("cybercantina.engine.appointment_extractor")

MAX_EXTRACTION_OPS = 6
MAX_FUTURE_DAYS = 30


class AppointmentExtractionOp(BaseModel):
    """Single extracted dialogue appointment add/reschedule/cancel/end operation."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=list(schema.get("properties", {}).keys())
        )
    )

    op: Literal["add", "reschedule", "cancel", "end"]
    explicitly_agreed: bool = False
    unit_kind: Literal["character", "party"]
    unit_id: str = Field(..., description="Exact co-present character or NPC party ID.")
    appointment_id: str = Field(
        default="",
        description="Existing appointment ID for reschedule/cancel/end; empty string for add.",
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
    meeting_with: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Attendee tokens ('player', char ID/name, or NPC party ID/name) for add/reschedule.",
    )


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


def _apply_op_to_appointments(
    op: AppointmentExtractionOp,
    *,
    current_appts: list[AppointmentEntry],
    allowed_locations: Sequence[LocationNode],
    world_timestamp: str,
    now_dt: Any,
    max_dt: Any,
    co_present_characters: Sequence[CharacterRecord],
    co_present_npc_parties: Sequence[PartyRecord],
    known_characters: Sequence[CharacterRecord] = (),
    all_parties: Sequence[PartyRecord] = (),
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> tuple[list[AppointmentEntry] | None, str | None, str | None, AppointmentEntry | None]:
    """Validate and apply one op. Returns `(next_appts, target_loc_id, summary_verb, affected)`."""
    if not op.explicitly_agreed:
        return None, None, None, None
    if op.op == "end":
        ongoing = [
            a
            for a in current_appts
            if a.status in ("ongoing", "ongoing_partial") and a.end_requested_at is None
        ]
        appt_id = op.appointment_id.strip()
        target = next((a for a in ongoing if a.id == appt_id), None) if appt_id else (
            ongoing[0] if len(ongoing) == 1 else None
        )
        if target is None:
            return None, None, None, None
        ended = target.model_copy(
            update={"end_requested_at": world_timestamp, "end_request_reason": "explicit_end"}
        )
        return (
            [ended if a.id == target.id else a for a in current_appts],
            target.location_id,
            "ended",
            ended,
        )
    if op.op == "cancel":
        appt_id = op.appointment_id.strip()
        target = next((a for a in current_appts if a.id == appt_id and a.status == "pending"), None)
        if target is None:
            return None, None, None, None
        return [a for a in current_appts if a.id != appt_id], target.location_id, "cancelled", None

    ts_tuple = parse_canonical_world_timestamp(op.scheduled_arrival_at)
    dt = parse_routine_world_timestamp(op.scheduled_arrival_at) if ts_tuple is not None else None
    if ts_tuple is None or dt is None or dt <= now_dt or dt > max_dt:
        return None, None, None, None
    canon_ts = format_canonical_world_timestamp(ts_tuple)

    linger = max(15, min(MAX_APPOINTMENT_LINGER_MINUTES, int(op.linger_minutes)))
    grace = max(
        MIN_APPOINTMENT_GRACE_MINUTES,
        min(MAX_APPOINTMENT_GRACE_MINUTES, min(linger, int(op.grace_minutes))),
    )
    clean_label = _clean_text(op.label, max_len=120) or None
    owner_id = op.unit_id.strip()
    resolved_mw = resolve_meeting_with_tokens(
        op.meeting_with,
        owner_kind=op.unit_kind,
        owner_id=owner_id,
        co_present_characters=co_present_characters,
        co_present_npc_parties=co_present_npc_parties,
        known_characters=known_characters,
        all_parties=all_parties,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )

    if op.op == "reschedule":
        appt_id = op.appointment_id.strip()
        orig = next((a for a in current_appts if a.id == appt_id and a.status == "pending"), None)
        if orig is None:
            return None, None, None, None
        raw_loc = op.location_id.strip()
        loc_id = (
            _resolve_allowed_location_id(raw_loc, allowed_locations)
            if raw_loc
            else (orig.location_id if _resolve_allowed_location_id(orig.location_id, allowed_locations) else None)
        )
        if not loc_id:
            return None, None, None, None
        others = [a for a in current_appts if a.id != appt_id]
        if any(a.scheduled_arrival_at == canon_ts for a in others):
            return None, None, None, None
        updated = orig.model_copy(
            update={
                "scheduled_arrival_at": canon_ts,
                "location_id": loc_id,
                "label": clean_label or orig.label,
                "linger_minutes": linger,
                "grace_minutes": grace,
                "meeting_with": resolved_mw or orig.meeting_with,
                "arrived_at": None,
            }
        )
        return _sort_and_validate_appointments([*others, updated]), loc_id, "rescheduled", updated

    # op == "add"
    if len(current_appts) >= MAX_APPOINTMENTS_PER_PLAN:
        return None, None, None, None
    loc_id = _resolve_allowed_location_id(op.location_id, allowed_locations)
    if not loc_id or any(a.scheduled_arrival_at == canon_ts for a in current_appts):
        return None, None, None, None
    try:
        new_appt = AppointmentEntry(
            scheduled_arrival_at=canon_ts,
            location_id=loc_id,
            label=clean_label,
            linger_minutes=linger,
            grace_minutes=grace,
            meeting_with=resolved_mw,
        )
        next_list = _sort_and_validate_appointments([*current_appts, new_appt])
        validate_appointment_windows_no_overlap(next_list)
        return next_list, loc_id, "scheduled", new_appt
    except (ValueError, ValidationError):
        return None, None, None, None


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
    end_only: bool = False,
    remote_char_ids: set[str] | None = None,
) -> str:
    loc_lines = [f"- {loc.id}: {loc.name}" for loc in allowed_locations[:40]]
    remote_ids = remote_char_ids or set()
    unit_lines: list[str] = []
    ongoing_lines: list[str] = []
    for kind_lbl, uid, uname, plan in [
        *[("character", c.id, c.name, char_plans.get(c.id)) for c in co_present_characters],
        *[("party", p.id, p.name or "NPC Group", party_plans.get(p.id)) for p in co_present_npc_parties],
    ]:
        appts = list(plan.appointments) if plan else []
        pending = ", ".join(
            f"{a.id}@{a.scheduled_arrival_at}->{a.location_id}" + (f"({a.label})" if a.label else "")
            for a in appts
            if a.status == "pending"
        )
        remote_tag = " [Remote Comms — Off-site]" if (kind_lbl == "character" and uid in remote_ids) else ""
        unit_lines.append(
            f"- {kind_lbl} id={uid} name={uname}{remote_tag} | pending_appointments=[{pending or 'none'}]"
        )
        for a in appts:
            if a.status in ("ongoing", "ongoing_partial") and a.end_requested_at is None:
                att_str = ", ".join(att.key for att in a.meeting_with) or "solo"
                ongoing_lines.append(
                    f"- unit={kind_lbl}:{uid} appt_id={a.id} status={a.status} loc={a.location_id} with=[{att_str}]"
                    + (f" ({a.label})" if a.label else "")
                )
    ongoing_block = (
        f"Ongoing Appointments:\n{chr(10).join(ongoing_lines)}\n\n"
        if ongoing_lines
        else "Ongoing Appointments:\n- none\n\n"
    )
    instruction = (
        "Extract ONLY op='end' for listed Ongoing Appointments where participants explicitly agreed to end or wrap up the meeting now."
        if end_only
        else "Extract ONLY explicitly agreed future appointments (with meeting_with participant IDs if specified), reschedules, cancellations, or op='end' to wrap up an Ongoing Appointment early."
    )
    return (
        f"Current World Timestamp: {world_timestamp}\n\n"
        f"Co-Present Units:\n{chr(10).join(unit_lines)}\n\n"
        f"{ongoing_block}"
        f"Allowed Locations:\n{chr(10).join(loc_lines)}\n\n"
        f"Player Dialogue / Action: {_clean_text(user_message, max_len=500)}\n"
        f"Scene Turn Prose: {_clean_text(turn_prose, max_len=1200)}\n\n"
        f"{instruction}"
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
    end_only: bool = False,
    known_characters: Sequence[CharacterRecord] = (),
    all_parties: Sequence[PartyRecord] = (),
    remote_char_ids: set[str] | None = None,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> AppointmentExtractionApplyResult:
    remote_ids = remote_char_ids or set()
    physical_co_present = [ch for ch in co_present_characters if ch.id not in remote_ids]
    char_by_id = {ch.id: ch for ch in co_present_characters}
    party_by_id = {
        p.id: p
        for p in co_present_npc_parties
        if not party_contains_controlled_actor(
            p.member_ids,
            active_pov_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        )
    }
    loc_name_map = {loc.id: loc.name for loc in allowed_locations}
    valid_loc_ids = set(loc_name_map.keys())
    result = AppointmentExtractionApplyResult(source=source)

    for op in list(operations)[:MAX_EXTRACTION_OPS]:
        if end_only and op.op != "end":
            continue
        raw_uid = op.unit_id.strip()
        is_char = op.unit_kind == "character" and raw_uid in char_by_id
        is_party = op.unit_kind == "party" and raw_uid in party_by_id
        if not is_char and not is_party:
            continue
        if end_only and is_char and raw_uid in remote_ids:
            continue
        cur_plan = (
            result.updated_char_plans.get(raw_uid, char_plans.get(raw_uid))
            if is_char
            else result.updated_party_plans.get(raw_uid, party_plans.get(raw_uid))
        )
        cur_appts = list(cur_plan.appointments) if cur_plan else []
        next_appts, loc_id, verb, affected = _apply_op_to_appointments(
            op,
            current_appts=cur_appts,
            allowed_locations=allowed_locations,
            world_timestamp=world_timestamp,
            now_dt=now_dt,
            max_dt=max_dt,
            co_present_characters=co_present_characters,
            co_present_npc_parties=co_present_npc_parties,
            known_characters=known_characters,
            all_parties=all_parties,
            player_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        )
        if next_appts is None or loc_id is None or verb is None:
            continue
        is_remote_target = is_char and raw_uid in remote_ids
        if op.op == "add" and affected is not None and affected.meeting_with and not is_remote_target:
            mirrored_entry = mirror_copresent_added_entry(
                source_kind="character" if is_char else "party",
                source_id=raw_uid,
                created=affected,
                updated_char_plans=result.updated_char_plans,
                updated_party_plans=result.updated_party_plans,
                co_present_characters=physical_co_present,
                character_states=character_states,
                char_plans=char_plans,
                co_present_npc_parties=co_present_npc_parties,
                party_plans=party_plans,
                edges=edges,
                valid_loc_ids=valid_loc_ids,
                player_location_id=player_location_id,
                world_timestamp=world_timestamp,
                player_actor_id=player_actor_id,
                persona_character_id=persona_character_id,
            )
            if mirrored_entry.group_id != affected.group_id:
                next_appts = [mirrored_entry if x.id == affected.id else x for x in next_appts]
        cur_loc = (
            character_states[raw_uid].current_location_id
            if is_char and raw_uid in character_states
            else (party_by_id[raw_uid].location_id if is_party else (player_location_id or loc_id))
        )
        if verb == "ended" and cur_plan is not None:
            rebuilt: MovementPlan | None = cur_plan.model_copy(update={"appointments": next_appts})
        else:
            rebuilt = rebuild_unit_plan_with_appointments(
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
        if verb != "ended":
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
    end_only: bool = False,
    known_characters: Sequence[CharacterRecord] = (),
    all_parties: Sequence[PartyRecord] = (),
    remote_comms_characters: Sequence[CharacterRecord] = (),
    touches_schedule: bool = False,
    player_actor_id: str | None = None,
    persona_character_id: str | None = None,
) -> AppointmentExtractionApplyResult:
    """Opt-in Clerk dialogue extraction adding, rescheduling, cancelling, or ending appointments."""
    now_dt = parse_routine_world_timestamp(world_timestamp)
    if now_dt is None or not is_world_clock_parseable(world_timestamp) or not allowed_locations:
        return AppointmentExtractionApplyResult(source="skipped_prefilter")
    physical_ids = {ch.id for ch in co_present_characters}
    remote_only_chars = [rc for rc in remote_comms_characters if rc.id not in physical_ids]
    remote_char_ids = {rc.id for rc in remote_only_chars}
    has_local_units = bool(co_present_characters or co_present_npc_parties)
    if not has_local_units and not (remote_only_chars and not end_only):
        return AppointmentExtractionApplyResult(source="skipped_prefilter")

    combined_characters = [*co_present_characters, *remote_only_chars]
    char_plans: dict[str, MovementPlan | None] = {
        ch.id: (character_states[ch.id].movement_plan if ch.id in character_states else None)
        for ch in combined_characters
    }
    party_plans: dict[str, MovementPlan | None] = {
        p.id: p.movement_plan
        for p in co_present_npc_parties
        if not party_contains_controlled_actor(
            p.member_ids,
            active_pov_actor_id=player_actor_id,
            persona_character_id=persona_character_id,
        )
    }
    all_plans = [*char_plans.values(), *party_plans.values()]
    local_plans = [
        *[char_plans[ch.id] for ch in co_present_characters],
        *party_plans.values(),
    ]
    has_pending = any(p and any(a.status == "pending" for a in p.appointments) for p in all_plans)
    has_ongoing = any(
        p
        and any(a.status in ("ongoing", "ongoing_partial") and a.end_requested_at is None for a in p.appointments)
        for p in local_plans
    )
    if end_only:
        if not has_local_units or not should_run_appointment_end_check(user_message, turn_prose, has_ongoing):
            return AppointmentExtractionApplyResult(source="skipped_prefilter")
    elif not (
        touches_schedule
        or should_run_appointment_extractor(user_message, turn_prose, has_pending)
        or (has_local_units and should_run_appointment_end_check(user_message, turn_prose, has_ongoing))
    ):
        return AppointmentExtractionApplyResult(source="skipped_prefilter")

    active_llm = llm_client_override or llm_client
    active_profile = clerk_profile or settings.clerk_profile
    system_prompt = (prompt_template or DEFAULT_APPOINTMENT_EXTRACTOR_SYSTEM).strip()
    user_prompt = _build_extraction_user_prompt(
        world_timestamp=world_timestamp,
        user_message=user_message,
        turn_prose=turn_prose,
        allowed_locations=allowed_locations,
        co_present_characters=combined_characters,
        char_plans=char_plans,
        co_present_npc_parties=co_present_npc_parties,
        party_plans=party_plans,
        end_only=end_only,
        remote_char_ids=remote_char_ids,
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
        co_present_characters=combined_characters,
        character_states=character_states,
        char_plans=char_plans,
        co_present_npc_parties=co_present_npc_parties,
        party_plans=party_plans,
        player_location_id=player_location_id,
        world_timestamp=world_timestamp,
        now_dt=now_dt,
        max_dt=now_dt + timedelta(days=MAX_FUTURE_DAYS),
        source=source,
        end_only=end_only,
        known_characters=known_characters,
        all_parties=all_parties,
        remote_char_ids=remote_char_ids,
        player_actor_id=player_actor_id,
        persona_character_id=persona_character_id,
    )
