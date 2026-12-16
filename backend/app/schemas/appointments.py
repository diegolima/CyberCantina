"""Leaf schemas and write-path validation helpers for dated appointments and attendees."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field, model_validator

USER_PARTY_MEMBER_ID = "user"
DEFAULT_APPOINTMENT_LINGER_MINUTES = 30
MIN_APPOINTMENT_LINGER_MINUTES = 15
MAX_APPOINTMENT_LINGER_MINUTES = 1440
DEFAULT_APPOINTMENT_GRACE_MINUTES = 30
MIN_APPOINTMENT_GRACE_MINUTES = 15
MAX_APPOINTMENT_GRACE_MINUTES = 180
APPOINTMENT_EARLY_START_MINUTES = 15
APPOINTMENT_SEPARATION_GRACE_MINUTES = 15
MAX_APPOINTMENTS_PER_PLAN = 24
MAX_APPOINTMENT_ATTENDEES = 8
MAX_PARTY_FALLBACK_MEMBERS = 16

_CANONICAL_TS_FORMATS = (
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
)
_CANONICAL_TS_OUTPUT_FORMAT = "%Y-%m-%d %H:%M"

AppointmentAttendeeKind = Literal["player", "character", "party"]
AppointmentStatus = Literal["pending", "ongoing_partial", "ongoing"]
AppointmentEndRequestReason = Literal["explicit_end", "manual_end", "route_override"]


def parse_canonical_world_timestamp(raw: str | None) -> datetime | None:
    """Parse canonical YYYY-MM-DD HH:MM timestamps using stdlib only (tach leaf-safe)."""
    if not raw:
        return None
    cleaned = str(raw).strip()
    for fmt in _CANONICAL_TS_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def format_canonical_world_timestamp(dt: datetime) -> str:
    """Format a datetime as canonical 'YYYY-MM-DD HH:MM'."""
    return dt.strftime(_CANONICAL_TS_OUTPUT_FORMAT)


def _normalize_optional_canonical_ts(raw: str | None, field_name: str) -> str | None:
    if raw is None:
        return None
    cleaned = str(raw).strip()
    if not cleaned:
        return None
    parsed = parse_canonical_world_timestamp(cleaned)
    if parsed is None:
        raise ValueError(
            f"Invalid appointment {field_name} '{raw}'; expected YYYY-MM-DD HH:MM."
        )
    return format_canonical_world_timestamp(parsed)


def _dedupe_str_list(values: Sequence[str], *, max_items: int) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        item = str(raw or "").strip()
        if item and item not in seen:
            seen.add(item)
            out.append(item)
            if len(out) >= max_items:
                break
    return out


class AppointmentAttendee(BaseModel):
    """Target participant in an appointment's meeting_with list."""

    kind: AppointmentAttendeeKind
    id: str = ""
    fallback_member_ids: list[str] = Field(
        default_factory=list, max_length=MAX_PARTY_FALLBACK_MEMBERS
    )

    @property
    def key(self) -> str:
        """Canonical attendance tracking key."""
        if self.kind == "player":
            return "player"
        return f"{self.kind}:{self.id}"

    def resolved_actor_id(self, persona_character_id: str | None = None) -> str:
        """Resolve attendee ID, mapping legacy kind='player' to persona_character_id when present."""
        if self.kind == "player":
            clean_persona = (persona_character_id or "").strip()
            return clean_persona or USER_PARTY_MEMBER_ID
        return self.id

    def matches_actor(
        self,
        actor_id: str | None,
        *,
        persona_character_id: str | None = None,
    ) -> bool:
        """Return True when this attendee refers to actor_id (accounting for legacy 'player')."""
        clean_actor = str(actor_id or "").strip()
        if not clean_actor:
            return False
        if self.kind == "character":
            return self.id == clean_actor
        if self.kind == "player":
            clean_persona = (persona_character_id or "").strip()
            return clean_actor in (USER_PARTY_MEMBER_ID, "player", clean_persona)
        return False

    @model_validator(mode="after")
    def _normalize_attendee(self) -> AppointmentAttendee:
        if self.kind == "player":
            self.id = USER_PARTY_MEMBER_ID
            self.fallback_member_ids = []
            return self
        clean_id = " ".join(str(self.id or "").replace("\r", " ").replace("\n", " ").split()).strip()
        if not clean_id:
            raise ValueError(f"AppointmentAttendee id must be non-empty for kind '{self.kind}'.")
        self.id = clean_id
        if self.kind == "party":
            self.fallback_member_ids = _dedupe_str_list(
                self.fallback_member_ids, max_items=MAX_PARTY_FALLBACK_MEMBERS
            )
        else:
            self.fallback_member_ids = []
        return self


class AppointmentEntry(BaseModel):
    """Single dated one-time commitment on a clock-governed MovementPlan."""

    id: str = Field(default="", max_length=64)
    scheduled_arrival_at: str
    location_id: str
    label: str | None = Field(default=None, max_length=120)
    linger_minutes: int = Field(
        default=DEFAULT_APPOINTMENT_LINGER_MINUTES,
        ge=MIN_APPOINTMENT_LINGER_MINUTES,
        le=MAX_APPOINTMENT_LINGER_MINUTES,
    )
    grace_minutes: int = Field(
        default=DEFAULT_APPOINTMENT_GRACE_MINUTES,
        ge=MIN_APPOINTMENT_GRACE_MINUTES,
        le=MAX_APPOINTMENT_GRACE_MINUTES,
    )
    meeting_with: list[AppointmentAttendee] = Field(
        default_factory=list, max_length=MAX_APPOINTMENT_ATTENDEES
    )
    status: AppointmentStatus = "pending"
    group_id: str | None = Field(default=None, max_length=64)
    arrived_at: str | None = None
    started_at: str | None = None
    attended_ids: list[str] = Field(default_factory=list, max_length=16)
    separated_since_at: str | None = None
    end_requested_at: str | None = None
    end_request_reason: AppointmentEndRequestReason | None = None
    meeting_with_hidden: bool = False

    @model_validator(mode="before")
    @classmethod
    def _clamp_legacy_values(cls, data: Any) -> Any:
        """Clamp legacy v0.91.0 snapshots (linger < 15 or grace > linger) before validation."""
        if not isinstance(data, dict):
            return data
        out = dict(data)

        raw_linger = out.get("linger_minutes")
        eff_linger = DEFAULT_APPOINTMENT_LINGER_MINUTES
        if raw_linger is not None and not isinstance(raw_linger, bool):
            try:
                parsed_linger = int(raw_linger)
            except (TypeError, ValueError):
                parsed_linger = None
            if parsed_linger is not None:
                if parsed_linger < MIN_APPOINTMENT_LINGER_MINUTES:
                    parsed_linger = MIN_APPOINTMENT_LINGER_MINUTES
                    out["linger_minutes"] = parsed_linger
                eff_linger = min(MAX_APPOINTMENT_LINGER_MINUTES, parsed_linger)

        raw_grace = out.get("grace_minutes")
        if raw_grace is not None and not isinstance(raw_grace, bool):
            try:
                parsed_grace = int(raw_grace)
            except (TypeError, ValueError):
                parsed_grace = None
            if parsed_grace is not None and parsed_grace > eff_linger:
                out["grace_minutes"] = max(
                    MIN_APPOINTMENT_GRACE_MINUTES,
                    min(MAX_APPOINTMENT_GRACE_MINUTES, eff_linger),
                )
        elif raw_grace is None and eff_linger < DEFAULT_APPOINTMENT_GRACE_MINUTES:
            out["grace_minutes"] = max(
                MIN_APPOINTMENT_GRACE_MINUTES,
                min(MAX_APPOINTMENT_GRACE_MINUTES, eff_linger),
            )

        if out.get("meeting_with") is None:
            out["meeting_with"] = []
        if out.get("attended_ids") is None:
            out["attended_ids"] = []
        if out.get("status") is None:
            out["status"] = "pending"
        if out.get("meeting_with_hidden") is None:
            out["meeting_with_hidden"] = False
        return out

    @model_validator(mode="after")
    def _normalize_appointment(self) -> AppointmentEntry:
        clean_id = " ".join(str(self.id or "").replace("\r", " ").replace("\n", " ").split()).strip()
        self.id = clean_id[:64] if clean_id else f"appt_{uuid.uuid4().hex[:8]}"

        parsed_sched = parse_canonical_world_timestamp(self.scheduled_arrival_at)
        if parsed_sched is None:
            raise ValueError(
                f"Invalid appointment scheduled_arrival_at '{self.scheduled_arrival_at}'; expected YYYY-MM-DD HH:MM."
            )
        self.scheduled_arrival_at = format_canonical_world_timestamp(parsed_sched)

        self.location_id = str(self.location_id or "").strip()
        if not self.location_id:
            raise ValueError("AppointmentEntry location_id must be a non-empty location ID.")

        if self.label is not None:
            cleaned_lbl = " ".join(str(self.label).replace("\r", " ").replace("\n", " ").split()).strip()
            self.label = cleaned_lbl[:120] if cleaned_lbl else None

        if self.group_id is not None:
            clean_gid = " ".join(str(self.group_id).replace("\r", " ").replace("\n", " ").split()).strip()
            self.group_id = clean_gid[:64] if clean_gid else None

        self.arrived_at = _normalize_optional_canonical_ts(self.arrived_at, "arrived_at")
        self.started_at = _normalize_optional_canonical_ts(self.started_at, "started_at")
        self.separated_since_at = _normalize_optional_canonical_ts(
            self.separated_since_at, "separated_since_at"
        )
        self.end_requested_at = _normalize_optional_canonical_ts(
            self.end_requested_at, "end_requested_at"
        )
        if self.end_requested_at is None:
            self.end_request_reason = None

        deduped_att: list[AppointmentAttendee] = []
        seen_keys: set[str] = set()
        for att in self.meeting_with:
            if att.key not in seen_keys:
                seen_keys.add(att.key)
                deduped_att.append(att)
                if len(deduped_att) >= MAX_APPOINTMENT_ATTENDEES:
                    break
        self.meeting_with = deduped_att
        self.attended_ids = _dedupe_str_list(self.attended_ids, max_items=16)
        return self


def _sort_and_validate_appointments(entries: Sequence[AppointmentEntry]) -> list[AppointmentEntry]:
    """Validate uniqueness, enforce cap, and sort appointments chronologically ascending."""
    if len(entries) > MAX_APPOINTMENTS_PER_PLAN:
        raise ValueError(f"Appointments list cannot exceed {MAX_APPOINTMENTS_PER_PLAN} entries.")
    seen_times: set[str] = set()
    seen_ids: set[str] = set()
    keyed: list[tuple[datetime, AppointmentEntry]] = []
    for entry in entries:
        if entry.id in seen_ids:
            raise ValueError(f"Duplicate appointment id '{entry.id}'.")
        seen_ids.add(entry.id)
        if entry.scheduled_arrival_at in seen_times:
            raise ValueError(
                f"Duplicate appointment timestamp '{entry.scheduled_arrival_at}'; each appointment must have a unique date and time."
            )
        seen_times.add(entry.scheduled_arrival_at)
        parsed = parse_canonical_world_timestamp(entry.scheduled_arrival_at)
        if parsed is None:
            raise ValueError(f"Invalid appointment timestamp '{entry.scheduled_arrival_at}'.")
        keyed.append((parsed, entry))
    keyed.sort(key=lambda item: item[0])
    return [item[1] for item in keyed]


def validate_appointment_windows_no_overlap(entries: Sequence[AppointmentEntry]) -> None:
    """Reject overlapping [scheduled - 15m, scheduled + linger) windows (ignoring ending entries)."""
    active = [e for e in entries if e.end_requested_at is None]
    windows: list[tuple[datetime, datetime, AppointmentEntry]] = []
    for entry in active:
        sched_dt = parse_canonical_world_timestamp(entry.scheduled_arrival_at)
        if sched_dt is None:
            raise ValueError(f"Invalid appointment timestamp '{entry.scheduled_arrival_at}'.")
        start_dt = sched_dt - timedelta(minutes=APPOINTMENT_EARLY_START_MINUTES)
        end_dt = sched_dt + timedelta(minutes=int(entry.linger_minutes))
        windows.append((start_dt, end_dt, entry))
    windows.sort(key=lambda item: item[0])
    for idx in range(1, len(windows)):
        prev_start, prev_end, prev_appt = windows[idx - 1]
        cur_start, _cur_end, cur_appt = windows[idx]
        if cur_start < prev_end:
            raise ValueError(
                f"Appointment at {cur_appt.scheduled_arrival_at} overlaps with "
                f"appointment at {prev_appt.scheduled_arrival_at} "
                f"(window starts {format_canonical_world_timestamp(prev_start)})."
            )


def validate_meeting_with_targets(
    entries: Sequence[AppointmentEntry],
    *,
    owner_kind: Literal["solo", "party"],
    owner_id: str,
    valid_character_ids: set[str],
    valid_party_ids: set[str],
) -> None:
    """Reject self-references and unknown character/party IDs on appointment write paths."""
    for entry in entries:
        for att in entry.meeting_with:
            if att.kind == "character":
                if owner_kind == "solo" and att.id == owner_id:
                    raise ValueError("An appointment cannot list its own character in meeting_with.")
                if att.id not in valid_character_ids:
                    raise ValueError(f"Unknown attendee character '{att.id}'.")
            elif att.kind == "party":
                if owner_kind == "party" and att.id == owner_id:
                    raise ValueError("An appointment cannot list its own party in meeting_with.")
                if att.id not in valid_party_ids:
                    raise ValueError(f"Unknown attendee party '{att.id}'.")
