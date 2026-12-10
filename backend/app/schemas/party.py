"""Leaf schemas for traveling parties, cognitive invite/travel intents, and party events."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
import re
from typing import Literal
import uuid

from pydantic import BaseModel, Field, model_validator

USER_PARTY_MEMBER_ID = "user"
SECRET_ROUTINE_LOCATION_SENTINEL = "__secret__"
DEFAULT_DWELL_MINUTES = 0
MAX_DWELL_MINUTES = 10080
MIN_UNIT_SPEED_MODIFIER = 0.25
MAX_UNIT_SPEED_MODIFIER = 10.0
DEFAULT_APPOINTMENT_LINGER_MINUTES = 30
MAX_APPOINTMENT_LINGER_MINUTES = 1440
DEFAULT_APPOINTMENT_GRACE_MINUTES = 60
MIN_APPOINTMENT_GRACE_MINUTES = 15
MAX_APPOINTMENT_GRACE_MINUTES = 180
MAX_APPOINTMENTS_PER_PLAN = 24
_HHMM_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*$")
_CANONICAL_TS_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")
_CANONICAL_TS_OUTPUT_FORMAT = "%Y-%m-%d %H:%M"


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


def parse_routine_hhmm(raw: str) -> tuple[int, int]:
    """Parse 'HH:MM' into validated (hour, minute) tuple."""
    match = _HHMM_RE.match(str(raw or ""))
    if not match:
        raise ValueError(f"Invalid routine time '{raw}'; expected HH:MM (00:00–23:59).")
    hour = int(match.group(1))
    minute = int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Routine time '{raw}' is out of range (00:00–23:59).")
    return hour, minute


def format_routine_hhmm(hour: int, minute: int) -> str:
    return f"{hour:02d}:{minute:02d}"

TravelIntent = Literal["default", "stay_behind", "follow_player", "excuse_self"]
EXCUSED_DEPARTURE_MIN_LATE_MINUTES = 15
PartyInviteDecision = Literal["accept", "refuse"]
PartyActionKind = Literal["invite", "leave", "kick", "disband"]
PartyActionSource = Literal["slash_command", "party_modal"]
LocationOverrideMoveMode = Literal["party", "alone", "subset"]
MovementPlanMode = Literal["manual", "routine"]
MovementPlanStatus = Literal[
    "moving",
    "dwelling",
    "arrived",
    "paused_on_scene",
    "paused_in_player_party",
    "paused_in_npc_party",
    "blocked",
]
PAUSED_IN_PARTY_STATUSES: tuple[MovementPlanStatus, ...] = (
    "paused_in_player_party",
    "paused_in_npc_party",
)


def is_plan_paused_in_party(plan: MovementPlan | None) -> bool:
    """Return True when a MovementPlan is currently paused because its owner is in a party."""
    return bool(plan is not None and plan.status in PAUSED_IN_PARTY_STATUSES)


def pause_plan_in_party(
    plan: MovementPlan | None,
    party_status: Literal["paused_in_player_party", "paused_in_npc_party"] = "paused_in_player_party",
) -> MovementPlan | None:
    """Pause a character's personal MovementPlan cleanly while belonging to a party."""
    if plan is None:
        return None
    if not plan.route_stops and not plan.routine_entries and not plan.appointments:
        return plan
    if (
        plan.status == party_status
        and not plan.in_transit
        and not plan.depart_next_turn
        and plan.leg_elapsed_minutes == 0.0
        and plan.dwell_remaining_minutes == 0.0
        and plan.late_by_minutes == 0
        and plan.active_appointment_id is None
    ):
        return plan
    return plan.model_copy(
        update={
            "status": party_status,
            "depart_next_turn": False,
            "in_transit": False,
            "leg_elapsed_minutes": 0.0,
            "dwell_remaining_minutes": 0.0,
            "delayed_target_location_id": None,
            "delayed_target_time": None,
            "delayed_label": None,
            "intended_departure_time": None,
            "late_by_minutes": 0,
            "active_appointment_id": None,
        }
    )
MovementEventKind = Literal[
    "moved",
    "in_transit",
    "arrived_destination",
    "arrived_at_player_location",
    "excused_departure",
    "route_departure",
    "auto_extracted_routine",
    "auto_extracted_appointment",
    "appointment_completed",
    "appointment_missed",
    "rerouted",
    "blocked",
]


class MovementLinkOverride(BaseModel):
    """Per-unit override allowing traversal over a specific secret or blocked link."""

    from_location_id: str
    to_location_id: str
    bidirectional: bool = True

    @model_validator(mode="after")
    def _normalize_ids(self) -> MovementLinkOverride:
        self.from_location_id = str(self.from_location_id or "").strip()
        self.to_location_id = str(self.to_location_id or "").strip()
        if not self.from_location_id or not self.to_location_id:
            raise ValueError("MovementLinkOverride endpoints must be non-empty location IDs.")
        if self.from_location_id == self.to_location_id:
            raise ValueError("MovementLinkOverride endpoints must reference two distinct locations.")
        return self


class RoutineEntry(BaseModel):
    """Single chronological daily/weekly checkpoint in a Mode 2 clock-driven routine."""

    target_time: str
    location_id: str
    label: str | None = Field(default=None, max_length=120)
    days_of_week: list[int] | None = None

    @model_validator(mode="after")
    def _normalize_entry(self) -> RoutineEntry:
        hour, minute = parse_routine_hhmm(self.target_time)
        self.target_time = format_routine_hhmm(hour, minute)
        self.location_id = str(self.location_id or "").strip()
        if not self.location_id:
            raise ValueError("RoutineEntry location_id must be a non-empty location ID.")
        if self.label is not None:
            cleaned = " ".join(str(self.label).replace("\r", " ").replace("\n", " ").split()).strip()
            self.label = cleaned[:120] if cleaned else None
        if self.days_of_week is not None:
            normalized_days: list[int] = []
            seen: set[int] = set()
            for raw_day in self.days_of_week:
                if isinstance(raw_day, bool) or not isinstance(raw_day, int) or not (0 <= raw_day <= 6):
                    raise ValueError("RoutineEntry days_of_week values must be integers 0..6 (Mon..Sun).")
                if raw_day not in seen:
                    seen.add(raw_day)
                    normalized_days.append(raw_day)
            normalized_days.sort()
            # Normalize empty or full 7-day masks to None (canonical Every Day).
            self.days_of_week = None if (not normalized_days or len(normalized_days) == 7) else normalized_days
        return self


def _entry_day_set(entry: RoutineEntry) -> set[int]:
    return set(entry.days_of_week) if entry.days_of_week is not None else {0, 1, 2, 3, 4, 5, 6}


def _sort_and_validate_routine_entries(entries: list[RoutineEntry]) -> list[RoutineEntry]:
    if not entries:
        raise ValueError("Daily routines require at least one scheduled stop.")
    seen_days_by_time: dict[str, set[int]] = {}
    keyed: list[tuple[tuple[int, int, int], RoutineEntry]] = []
    for entry in entries:
        hm = parse_routine_hhmm(entry.target_time)
        norm = format_routine_hhmm(*hm)
        days = _entry_day_set(entry)
        prev_days = seen_days_by_time.get(norm, set())
        overlap = prev_days & days
        if overlap:
            if entry.days_of_week is None and prev_days == {0, 1, 2, 3, 4, 5, 6}:
                raise ValueError(
                    f"Duplicate routine time '{norm}'; each stop must have a unique HH:MM or non-overlapping days."
                )
            raise ValueError(
                f"Duplicate routine time '{norm}' on overlapping days of the week; stops at the same time cannot share days."
            )
        seen_days_by_time[norm] = prev_days | days
        min_day = min(days)
        keyed.append(((hm[0], hm[1], min_day), entry))
    keyed.sort(key=lambda item: item[0])
    return [item[1] for item in keyed]


class RouteStop(BaseModel):
    """Single ordered waypoint stop in an active Route override."""

    location_id: str
    label: str | None = Field(default=None, max_length=120)
    linger_minutes: int = Field(default=DEFAULT_DWELL_MINUTES, ge=0, le=MAX_DWELL_MINUTES)

    @model_validator(mode="after")
    def _normalize_stop(self) -> RouteStop:
        self.location_id = str(self.location_id or "").strip()
        if not self.location_id:
            raise ValueError("RouteStop location_id must be a non-empty location ID.")
        if self.label is not None:
            cleaned = " ".join(str(self.label).replace("\r", " ").replace("\n", " ").split()).strip()
            self.label = cleaned[:120] if cleaned else None
        return self


def _collapse_consecutive_route_stops(stops: list[RouteStop]) -> list[RouteStop]:
    collapsed: list[RouteStop] = []
    for stop in stops:
        if not stop.location_id:
            continue
        if not collapsed or collapsed[-1].location_id != stop.location_id:
            collapsed.append(stop)
    return collapsed[:64]


def _dedupe_schema_link_overrides(
    overrides: Sequence[MovementLinkOverride],
) -> list[MovementLinkOverride]:
    seen: set[tuple[str, str, bool]] = set()
    out: list[MovementLinkOverride] = []
    for ov in overrides:
        if ov.from_location_id == ov.to_location_id:
            continue
        key = (ov.from_location_id, ov.to_location_id, bool(ov.bidirectional))
        if key not in seen:
            seen.add(key)
            out.append(ov)
    return out


class StartingRoutineSpec(BaseModel):
    """Campaign-creation Mode 2 routine configuration for a solo character or starting NPC party."""

    routine_entries: list[RoutineEntry] = Field(min_length=1, max_length=48)
    unit_speed_modifier: float = Field(default=1.0, ge=0.25, le=10.0)
    inherit_default_link_overrides: bool = False

    @model_validator(mode="after")
    def _validate_and_sort(self) -> StartingRoutineSpec:
        self.routine_entries = _sort_and_validate_routine_entries(list(self.routine_entries))
        return self


class CharacterDefaultRoutineSpec(BaseModel):
    """World-scoped default daily/weekly clock routine stored on a CharacterRecord."""

    routine_entries: list[RoutineEntry] = Field(min_length=1, max_length=48)
    unit_speed_modifier: float = Field(
        default=1.0,
        ge=MIN_UNIT_SPEED_MODIFIER,
        le=MAX_UNIT_SPEED_MODIFIER,
    )
    known_secret_links: list[MovementLinkOverride] = Field(default_factory=list, max_length=64)
    bypass_blocked_links: list[MovementLinkOverride] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def _validate_and_normalize(self) -> CharacterDefaultRoutineSpec:
        self.routine_entries = _sort_and_validate_routine_entries(list(self.routine_entries))
        self.known_secret_links = _dedupe_schema_link_overrides(self.known_secret_links)
        self.bypass_blocked_links = _dedupe_schema_link_overrides(self.bypass_blocked_links)
        return self


class AppointmentEntry(BaseModel):
    """Single dated one-time commitment on a clock-governed MovementPlan."""

    id: str = Field(default="", max_length=64)
    scheduled_arrival_at: str
    location_id: str
    label: str | None = Field(default=None, max_length=120)
    linger_minutes: int = Field(
        default=DEFAULT_APPOINTMENT_LINGER_MINUTES,
        ge=0,
        le=MAX_APPOINTMENT_LINGER_MINUTES,
    )
    grace_minutes: int = Field(
        default=DEFAULT_APPOINTMENT_GRACE_MINUTES,
        ge=MIN_APPOINTMENT_GRACE_MINUTES,
        le=MAX_APPOINTMENT_GRACE_MINUTES,
    )
    arrived_at: str | None = None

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

        if self.arrived_at is not None:
            raw_arr = str(self.arrived_at).strip()
            if not raw_arr:
                self.arrived_at = None
            else:
                parsed_arr = parse_canonical_world_timestamp(raw_arr)
                if parsed_arr is None:
                    raise ValueError(
                        f"Invalid appointment arrived_at '{self.arrived_at}'; expected YYYY-MM-DD HH:MM."
                    )
                self.arrived_at = format_canonical_world_timestamp(parsed_arr)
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


class MovementPlan(BaseModel):
    """Deterministic multi-turn navigation route, appointments, and baseline routine for an NPC party or solo NPC."""

    mode: MovementPlanMode = "manual"
    target_location_ids: list[str] = Field(default_factory=list, max_length=64)
    route_stops: list[RouteStop] = Field(default_factory=list, max_length=64)
    loop: bool = False
    dwell_minutes: int = Field(default=0, ge=0, le=10080)
    unit_speed_modifier: float = Field(default=1.0, ge=0.25, le=10.0)
    known_secret_links: list[MovementLinkOverride] = Field(default_factory=list, max_length=64)
    bypass_blocked_links: list[MovementLinkOverride] = Field(default_factory=list, max_length=64)
    routine_entries: list[RoutineEntry] = Field(default_factory=list, max_length=48)
    appointments: list[AppointmentEntry] = Field(
        default_factory=list, max_length=MAX_APPOINTMENTS_PER_PLAN
    )
    active_appointment_id: str | None = None

    status: MovementPlanStatus = "moving"
    status_reason: str | None = None
    target_index: int = Field(default=0, ge=0)
    waypoints: list[str] = Field(default_factory=list)
    leg_elapsed_minutes: float = Field(default=0.0, ge=0.0)
    dwell_remaining_minutes: float = Field(default=0.0, ge=0.0)
    in_transit: bool = False
    depart_next_turn: bool = False

    scheduled_departure_at: str | None = None
    scheduled_arrival_at: str | None = None
    delayed_target_location_id: str | None = None
    delayed_target_time: str | None = None
    delayed_label: str | None = None
    intended_departure_time: str | None = None
    late_by_minutes: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _normalize_targets_and_state(self) -> MovementPlan:
        self.waypoints = [str(w).strip() for w in self.waypoints if str(w or "").strip()]
        if self.status_reason is not None:
            sr = self.status_reason.strip()
            self.status_reason = sr or None

        if self.routine_entries:
            self.routine_entries = _sort_and_validate_routine_entries(list(self.routine_entries))
        if self.appointments:
            self.appointments = _sort_and_validate_appointments(list(self.appointments))

        if self.active_appointment_id is not None:
            clean_aid = str(self.active_appointment_id or "").strip()
            valid_aids = {a.id for a in self.appointments}
            self.active_appointment_id = clean_aid if clean_aid in valid_aids else None

        if self.route_stops:
            self.route_stops = _collapse_consecutive_route_stops(list(self.route_stops))
        elif self.target_location_ids and (
            self.mode != "routine" or (not self.routine_entries and not self.appointments)
        ):
            collapsed: list[str] = []
            for raw_loc in self.target_location_ids:
                loc_id = str(raw_loc or "").strip()
                if not loc_id:
                    continue
                if not collapsed or collapsed[-1] != loc_id:
                    collapsed.append(loc_id)
            self.route_stops = [
                RouteStop(location_id=tid, linger_minutes=self.dwell_minutes)
                for tid in collapsed[:64]
            ]

        self.target_location_ids = [stop.location_id for stop in self.route_stops]

        if self.route_stops:
            self.mode = "manual"
            if self.target_index >= len(self.route_stops):
                self.target_index = 0
            if (
                self.in_transit
                or self.status != "paused_on_scene"
                or self.dwell_remaining_minutes > 1e-9
            ):
                self.depart_next_turn = False
            self.active_appointment_id = None
            self.scheduled_departure_at = None
            self.scheduled_arrival_at = None
            self.delayed_target_location_id = None
            self.delayed_target_time = None
            self.delayed_label = None
            self.intended_departure_time = None
            self.late_by_minutes = 0
            return self

        self.depart_next_turn = False

        if self.mode == "routine" and not self.routine_entries and not self.appointments:
            _sort_and_validate_routine_entries([])

        if self.routine_entries or self.appointments:
            self.mode = "routine"
            self.loop = bool(self.routine_entries)
            if self.routine_entries:
                if self.target_index >= len(self.routine_entries):
                    self.target_index = 0
            else:
                self.target_index = 0
            for attr in ("scheduled_departure_at", "scheduled_arrival_at", "delayed_target_location_id"):
                val = getattr(self, attr)
                if val is not None:
                    cleaned = str(val).strip()
                    setattr(self, attr, cleaned or None)
            if self.delayed_label is not None:
                dl = " ".join(str(self.delayed_label).replace("\r", " ").replace("\n", " ").split()).strip()
                self.delayed_label = dl[:120] if dl else None
            for hhmm_attr in ("delayed_target_time", "intended_departure_time"):
                val = getattr(self, hhmm_attr)
                if val is not None:
                    cleaned = str(val).strip()
                    if cleaned:
                        h, m = parse_routine_hhmm(cleaned)
                        setattr(self, hhmm_attr, format_routine_hhmm(h, m))
                    else:
                        setattr(self, hhmm_attr, None)
            return self

        self.target_index = 0
        self.active_appointment_id = None
        self.scheduled_departure_at = None
        self.scheduled_arrival_at = None
        self.delayed_target_location_id = None
        self.delayed_target_time = None
        self.delayed_label = None
        self.intended_departure_time = None
        self.late_by_minutes = 0
        return self


class MovementEvent(BaseModel):
    """Structured telemetry event emitted when an off-screen NPC party or solo NPC moves, stalls, or arrives."""

    unit_kind: Literal["party", "solo"]
    unit_id: str
    unit_name: str
    party_id: str | None = None
    character_id: str | None = None
    kind: MovementEventKind
    from_location_id: str
    to_location_id: str
    next_waypoint_id: str | None = None
    progress_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    note: str = ""


class PartyRecord(BaseModel):
    """Snapshot of a co-located group of 2+ characters (including 'user' via canonical sentinel)."""

    id: str
    name: str = ""
    member_ids: list[str] = Field(min_length=2)
    leader_id: str = ""
    location_id: str
    shared_goal: str | None = None
    formed_at_turn_id: str | None = None
    movement_plan: MovementPlan | None = None

    @model_validator(mode="after")
    def _validate_and_normalize(self) -> PartyRecord:
        deduped: list[str] = []
        seen: set[str] = set()
        for raw_id in self.member_ids:
            cid = str(raw_id or "").strip()
            if cid and cid not in seen:
                seen.add(cid)
                deduped.append(cid)
        if len(deduped) < 2:
            raise ValueError("A party must contain at least 2 unique members.")
        self.member_ids = deduped
        if USER_PARTY_MEMBER_ID in deduped:
            self.leader_id = USER_PARTY_MEMBER_ID
        elif self.leader_id not in deduped:
            self.leader_id = deduped[0]
        self.name = (self.name or "").strip()
        if self.shared_goal is not None:
            goal = self.shared_goal.strip()
            self.shared_goal = goal or None
        return self


class PartyActionSpec(BaseModel):
    """Explicit party action command submitted via /party slash command or the Party Management modal."""

    kind: PartyActionKind
    target_character_ids: list[str] = Field(default_factory=list)
    message: str | None = None
    source: PartyActionSource = "slash_command"

    @model_validator(mode="after")
    def _normalize_fields(self) -> PartyActionSpec:
        deduped: list[str] = []
        seen: set[str] = set()
        for cid in self.target_character_ids:
            clean = str(cid or "").strip()
            if clean and clean not in seen:
                seen.add(clean)
                deduped.append(clean)
        self.target_character_ids = deduped
        if self.message is not None:
            msg = self.message.strip()
            self.message = msg or None
        return self


class PartyInviteOutcome(BaseModel):
    """Recorded Phase 3 accept/refuse evaluation for an invited character."""

    character_id: str
    character_name: str
    decision: PartyInviteDecision
    reason: str = ""
    joined_party_id: str | None = None


class PartyEventDelta(BaseModel):
    """Audit summary of party membership and travel outcomes reconciled during Phase 5."""

    action_kind: PartyActionKind | None = None
    invite_outcomes: list[PartyInviteOutcome] = Field(default_factory=list)
    formed_party_ids: list[str] = Field(default_factory=list)
    updated_party_ids: list[str] = Field(default_factory=list)
    disbanded_party_ids: list[str] = Field(default_factory=list)
    departed_member_ids: list[str] = Field(default_factory=list)
    stayed_behind_ids: list[str] = Field(default_factory=list)
    followed_player_ids: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    movement_events: list[MovementEvent] = Field(default_factory=list)


class StartingNpcPartySpec(BaseModel):
    """Campaign-creation specification for a pre-formed NPC-only party at Turn 0."""

    member_ids: list[str] = Field(min_length=2)
    location_id: str | None = None
    leader_id: str | None = None
    name: str | None = Field(default=None, max_length=120)
    shared_goal: str | None = Field(default=None, max_length=300)
    routine: StartingRoutineSpec | None = None

    @model_validator(mode="after")
    def _validate_and_normalize(self) -> StartingNpcPartySpec:
        deduped: list[str] = []
        seen: set[str] = set()
        for raw_id in self.member_ids:
            cid = str(raw_id or "").strip()
            if cid == USER_PARTY_MEMBER_ID:
                raise ValueError("Starting NPC parties cannot include the player ('user').")
            if cid and cid not in seen:
                seen.add(cid)
                deduped.append(cid)
        if len(deduped) < 2:
            raise ValueError("A starting NPC party must contain at least 2 unique characters.")
        self.member_ids = deduped
        if self.location_id is not None:
            loc = self.location_id.strip()
            self.location_id = loc or None
        if self.leader_id is not None:
            leader = self.leader_id.strip()
            self.leader_id = leader or None
        if self.name is not None:
            nm = " ".join(self.name.split())
            self.name = nm or None
        if self.shared_goal is not None:
            goal = " ".join(self.shared_goal.split())
            self.shared_goal = goal or None
        return self


class MovementPlanSuggestRequest(BaseModel):
    """Request payload for on-demand Clerk-assisted movement route/routine drafting."""

    unit_kind: Literal["party", "character"]
    unit_id: str | None = Field(default=None, max_length=128)
    unit_name: str | None = Field(default=None, max_length=160)
    member_ids: list[str] = Field(default_factory=list, max_length=16)
    start_location_id: str | None = Field(default=None, max_length=128)
    shared_goal: str | None = Field(default=None, max_length=300)
    preferred_mode: MovementPlanMode | None = None
    preferred_layer: Literal["routine", "route"] | None = None
    hint: str | None = Field(default=None, max_length=300)
    character_summary: str | None = Field(default=None, max_length=600)
    known_secret_links: list[MovementLinkOverride] = Field(default_factory=list, max_length=64)
    bypass_blocked_links: list[MovementLinkOverride] = Field(default_factory=list, max_length=64)


class MovementPlanSuggestResponse(BaseModel):
    """Unpersisted Clerk-suggested movement/routine draft for user review."""

    mode: MovementPlanMode
    routine_entries: list[RoutineEntry] = Field(default_factory=list)
    route_stops: list[RouteStop] = Field(default_factory=list)
    target_location_ids: list[str] = Field(default_factory=list)
    loop: bool = False
    dwell_minutes: int = Field(default=DEFAULT_DWELL_MINUTES, ge=0, le=MAX_DWELL_MINUTES)
    unit_speed_modifier: float = Field(
        default=1.0,
        ge=MIN_UNIT_SPEED_MODIFIER,
        le=MAX_UNIT_SPEED_MODIFIER,
    )
    rationale: str = ""
    clock_parseable: bool = True
