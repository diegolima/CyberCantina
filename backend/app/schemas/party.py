"""Leaf schemas for traveling parties, cognitive invite/travel intents, and party events."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, model_validator

USER_PARTY_MEMBER_ID = "user"
SECRET_ROUTINE_LOCATION_SENTINEL = "__secret__"
DEFAULT_DWELL_MINUTES = 0
MAX_DWELL_MINUTES = 10080
MIN_UNIT_SPEED_MODIFIER = 0.25
MAX_UNIT_SPEED_MODIFIER = 10.0
_HHMM_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*$")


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
    "blocked",
]
MovementEventKind = Literal[
    "moved",
    "in_transit",
    "arrived_destination",
    "arrived_at_player_location",
    "excused_departure",
    "auto_extracted_routine",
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
    """Single chronological daily checkpoint in a Mode 2 clock-driven routine."""

    target_time: str
    location_id: str
    label: str | None = Field(default=None, max_length=120)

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
        return self


def _sort_and_validate_routine_entries(entries: list[RoutineEntry]) -> list[RoutineEntry]:
    if not entries:
        raise ValueError("Daily routines require at least one scheduled stop.")
    seen_times: set[str] = set()
    keyed: list[tuple[tuple[int, int], RoutineEntry]] = []
    for entry in entries:
        hm = parse_routine_hhmm(entry.target_time)
        if entry.target_time in seen_times:
            raise ValueError(f"Duplicate routine time '{entry.target_time}'; each stop must have a unique HH:MM.")
        seen_times.add(entry.target_time)
        keyed.append((hm, entry))
    keyed.sort(key=lambda item: item[0])
    return [item[1] for item in keyed]


class StartingRoutineSpec(BaseModel):
    """Campaign-creation Mode 2 routine configuration for a solo character or starting NPC party."""

    routine_entries: list[RoutineEntry] = Field(min_length=1, max_length=48)
    unit_speed_modifier: float = Field(default=1.0, ge=0.25, le=10.0)

    @model_validator(mode="after")
    def _validate_and_sort(self) -> StartingRoutineSpec:
        self.routine_entries = _sort_and_validate_routine_entries(list(self.routine_entries))
        return self


class MovementPlan(BaseModel):
    """Deterministic multi-turn navigation route and live transit state for an NPC party or solo NPC."""

    mode: MovementPlanMode = "manual"
    target_location_ids: list[str] = Field(default_factory=list, max_length=64)
    loop: bool = False
    dwell_minutes: int = Field(default=0, ge=0, le=10080)
    unit_speed_modifier: float = Field(default=1.0, ge=0.25, le=10.0)
    known_secret_links: list[MovementLinkOverride] = Field(default_factory=list, max_length=64)
    bypass_blocked_links: list[MovementLinkOverride] = Field(default_factory=list, max_length=64)
    routine_entries: list[RoutineEntry] = Field(default_factory=list, max_length=48)

    status: MovementPlanStatus = "moving"
    status_reason: str | None = None
    target_index: int = Field(default=0, ge=0)
    waypoints: list[str] = Field(default_factory=list)
    leg_elapsed_minutes: float = Field(default=0.0, ge=0.0)
    dwell_remaining_minutes: float = Field(default=0.0, ge=0.0)
    in_transit: bool = False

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

        if self.mode == "routine":
            self.routine_entries = _sort_and_validate_routine_entries(list(self.routine_entries))
            self.target_location_ids = []
            self.loop = True
            if self.target_index >= len(self.routine_entries):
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

        collapsed: list[str] = []
        for raw_loc in self.target_location_ids:
            loc_id = str(raw_loc or "").strip()
            if not loc_id:
                continue
            if not collapsed or collapsed[-1] != loc_id:
                collapsed.append(loc_id)
        self.target_location_ids = collapsed[:64]
        if not self.target_location_ids or self.target_index >= len(self.target_location_ids):
            self.target_index = 0
        self.routine_entries = []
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
    hint: str | None = Field(default=None, max_length=300)


class MovementPlanSuggestResponse(BaseModel):
    """Unpersisted Clerk-suggested movement/routine draft for user review."""

    mode: MovementPlanMode
    routine_entries: list[RoutineEntry] = Field(default_factory=list)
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
