"""Campaign router instance, request schemas, concurrency turn gate, and monkeypatch resolver."""

from __future__ import annotations

import asyncio
import logging

from app.schemas.character import CharacterJoinEntryMode, ItemFlag
from app.schemas.gm import GmCodexProposal
from app.schemas.prose_diagnostics import (
    ProseAutoSensitivity,
    ProseAutoSnoozeRecord,
)
from app.schemas.routing import CampaignRoutingMode
from app.schemas.turn import CampaignStateBundle, NarrativeVoice
from app.schemas.world import (
    DEFAULT_INTERIOR_DISTANCE_METERS,
    MAX_EDGE_DISTANCE_METERS,
    MAX_EDGE_SPEED_MODIFIER,
    MAX_EDGE_TRAVEL_MODE_LENGTH,
    MIN_EDGE_SPEED_MODIFIER,
    WALKING_METERS_PER_MINUTE,
    EdgeDistanceMode,
    WorldLoreNodeDraft,
)
from app.schemas.party import (
    AppointmentEntry,
    LocationOverrideMoveMode,
    MovementLinkOverride,
    MovementPlanMode,
    RouteStop,
    RoutineEntry,
    StartingNpcPartySpec,
    StartingRoutineSpec,
    _sort_and_validate_appointments,
    _sort_and_validate_routine_entries,
)
from app.routers.campaign_routes.slim_context import SlimCampaignBundleRoute
from fastapi import APIRouter
from pydantic import (
    BaseModel,
    Field,
    model_validator,
)
from typing import Any, Literal


def _resolve_facade_attr(name: str, default: object):
    import sys

    mod = sys.modules.get("app.routers.campaigns")
    if mod is not None and hasattr(mod, name):
        return getattr(mod, name)
    return default

logger = logging.getLogger("cybercantina.routers.campaigns")


router = APIRouter(tags=["campaigns"], route_class=SlimCampaignBundleRoute)


class CampaignCreateRequest(BaseModel):
    name: str
    world_id: str
    character_id: str | None = None
    persona_id: str | None = None
    initial_pov_character_id: str | None = None
    character_ids: list[str] = Field(default_factory=list)
    character_locations: dict[str, str] | None = None
    start_in_party_character_ids: list[str] = Field(default_factory=list)
    starting_npc_parties: list[StartingNpcPartySpec] = Field(
        default_factory=list,
        max_length=50,
    )
    character_routines: dict[str, StartingRoutineSpec] | None = None
    opening_prose: str | None = None
    start_focus: Literal["world", "character"] = "character"
    focus_character_id: str | None = None
    narrative_voice: NarrativeVoice | None = None
    include_world_cast: bool = True


class CampaignAddCharacterRequest(BaseModel):
    character_id: str
    location_id: str | None = None
    entry_mode: CharacterJoinEntryMode = "arrived"
    arc_objective_summary: str | None = Field(default=None, max_length=240)
    arc_objective_deadline: str | None = Field(default=None, max_length=120)
    active_want: str | None = Field(default=None, max_length=500)
    active_plan: str | None = Field(default=None, max_length=500)
    movement_plan: MovementPlanUpdateRequest | None = None
    apply_default_routine: bool = False


class BranchCheckoutRequest(BaseModel):
    turn_id: str


class LocationOverrideRequest(BaseModel):
    location_id: str
    move_mode: LocationOverrideMoveMode = "party"
    accompanying_character_ids: list[str] | None = None


class CharacterLocationOverrideRequest(BaseModel):
    location_id: str


class PartyLocationOverrideRequest(BaseModel):
    location_id: str


class MovementPlanUpdateRequest(BaseModel):
    clear: bool = False
    clear_route: bool = False
    clear_routine: bool = False
    clear_appointments: bool = False
    mode: MovementPlanMode | None = None
    target_location_ids: list[str] | None = Field(default=None, max_length=64)
    route_stops: list[RouteStop] | None = Field(default=None, max_length=64)
    routine_entries: list[RoutineEntry] | None = Field(default=None, max_length=48)
    appointments: list[AppointmentEntry] | None = Field(default=None, max_length=24)
    loop: bool | None = None
    dwell_minutes: int | None = Field(default=None, ge=0, le=10080)
    unit_speed_modifier: float | None = Field(default=None, ge=0.25, le=10.0)
    known_secret_links: list[MovementLinkOverride] | None = Field(default=None, max_length=64)
    bypass_blocked_links: list[MovementLinkOverride] | None = Field(default=None, max_length=64)
    depart_next_turn: bool | None = None
    mirror_to_attendees: bool = True
    end_appointment_id: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _validate_routine_mode(self) -> MovementPlanUpdateRequest:
        if self.clear or self.end_appointment_id:
            return self
        if self.routine_entries:
            self.routine_entries = _sort_and_validate_routine_entries(list(self.routine_entries))
        if self.appointments:
            self.appointments = _sort_and_validate_appointments(list(self.appointments))
        if (
            self.mode == "routine"
            and self.route_stops is None
            and self.target_location_ids is None
            and not self.routine_entries
            and not self.appointments
            and not self.clear_route
            and not self.clear_routine
            and not self.clear_appointments
        ):
            raise ValueError("Daily routines require at least one scheduled stop.")
        return self

    def to_repo_kwargs(self) -> dict[str, Any]:
        return {
            "clear": self.clear,
            "clear_route": self.clear_route,
            "clear_routine": self.clear_routine,
            "clear_appointments": self.clear_appointments,
            "mode": self.mode,
            "target_location_ids": self.target_location_ids,
            "route_stops": self.route_stops,
            "routine_entries": self.routine_entries,
            "appointments": self.appointments,
            "loop": self.loop,
            "dwell_minutes": self.dwell_minutes,
            "unit_speed_modifier": self.unit_speed_modifier,
            "known_secret_links": self.known_secret_links,
            "bypass_blocked_links": self.bypass_blocked_links,
            "depart_next_turn": self.depart_next_turn,
            "mirror_to_attendees": self.mirror_to_attendees,
            "end_appointment_id": self.end_appointment_id,
        }


class PartyCreateRequest(BaseModel):
    member_ids: list[str] = Field(default_factory=list, max_length=50)
    name: str | None = Field(default=None, max_length=120)
    shared_goal: str | None = Field(default=None, max_length=300)
    movement_plan: MovementPlanUpdateRequest | None = None
    inherit_leader_movement_plan: bool = False


class ItemEquipToggleRequest(BaseModel):
    item: str = ""
    item_id: str | None = None
    action: Literal["equip", "unequip", "remove", "add", "update"]
    target: Literal["equipped", "inventory"] | None = None
    character_id: str | None = None
    new_name: str | None = None
    note: str | None = None
    directives: str | None = Field(default=None, max_length=300)
    flags: list[ItemFlag] | None = None
    lore_id: str | None = None
    unlocks_links: list[MovementLinkOverride] | None = Field(default=None, max_length=32)


class PersonaItemActionRequest(BaseModel):
    item: str = ""
    item_id: str | None = None
    action: Literal["equip", "unequip", "remove", "add", "update"]
    target: Literal["equipped", "inventory"] | None = None
    new_name: str | None = None
    note: str | None = None
    directives: str | None = Field(default=None, max_length=300)
    flags: list[ItemFlag] | None = None
    lore_id: str | None = None
    unlocks_links: list[MovementLinkOverride] | None = Field(default=None, max_length=32)
    is_secret: bool | None = None
    trigger_keywords: list[str] | None = None


def _coerce_legacy_api_distance(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    if data.get("distance_meters") is None and data.get("travel_minutes") is not None:
        out = dict(data)
        raw_min = out.pop("travel_minutes")
        try:
            out["distance_meters"] = max(
                1,
                min(
                    MAX_EDGE_DISTANCE_METERS,
                    int(round(float(raw_min) * WALKING_METERS_PER_MINUTE)),
                ),
            )
        except (TypeError, ValueError):
            out["distance_meters"] = raw_min
        return out
    return data


class LinkedLocationCreateRequest(BaseModel):
    from_location_id: str
    name: str
    compass_direction: str
    distance_meters: int = Field(
        default=DEFAULT_INTERIOR_DISTANCE_METERS,
        ge=1,
        le=MAX_EDGE_DISTANCE_METERS,
    )
    description: str
    environmental_tags: list[str] = []

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_distance(cls, data: Any) -> Any:
        return _coerce_legacy_api_distance(data)


class CampaignEdgeCreateRequest(BaseModel):
    from_location_id: str
    to_location_id: str
    direction_label: str | None = None
    compass_direction: str = "N"
    distance_meters: int | None = Field(
        default=None,
        ge=1,
        le=MAX_EDGE_DISTANCE_METERS,
    )
    speed_modifier: float = Field(
        default=1.0,
        ge=MIN_EDGE_SPEED_MODIFIER,
        le=MAX_EDGE_SPEED_MODIFIER,
    )
    travel_mode: str | None = Field(default=None, max_length=MAX_EDGE_TRAVEL_MODE_LENGTH)
    obstacles: list[str] = Field(default_factory=list)
    is_blocked: bool = False
    is_secret: bool = False
    distance_mode: EdgeDistanceMode = "flexible"
    is_vertical: bool = False
    bidirectional: bool = True

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_distance(cls, data: Any) -> Any:
        return _coerce_legacy_api_distance(data)


class CampaignEdgeDistanceUpdateRequest(BaseModel):
    distance_meters: int | None = Field(
        default=None, ge=1, le=MAX_EDGE_DISTANCE_METERS
    )
    speed_modifier: float | None = Field(
        default=None, ge=MIN_EDGE_SPEED_MODIFIER, le=MAX_EDGE_SPEED_MODIFIER
    )
    travel_mode: str | None = Field(default=None, max_length=MAX_EDGE_TRAVEL_MODE_LENGTH)
    obstacles: list[str] | None = None
    is_blocked: bool | None = None
    reciprocal_is_blocked: bool | None = None
    is_secret: bool | None = None
    distance_mode: EdgeDistanceMode | None = None
    is_vertical: bool | None = None
    direction_label: str | None = Field(default=None, max_length=120)
    reciprocal_direction_label: str | None = Field(default=None, max_length=120)
    update_reciprocal: bool = True

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_distance(cls, data: Any) -> Any:
        return _coerce_legacy_api_distance(data)


CampaignEdgeUpdateRequest = CampaignEdgeDistanceUpdateRequest


class CampaignEdgeRevealRequest(BaseModel):
    revealed: bool


class CampaignEdgeBranchLockRequest(BaseModel):
    primary_override: bool | None = None
    reciprocal_override: bool | None = None
    apply_both: bool = False


class CampaignPlayerAccessUpdateRequest(BaseModel):
    player_bypass_blocked_links: list[MovementLinkOverride] = Field(
        default_factory=list, max_length=64
    )


class CampaignWorldSettingsPatchRequest(BaseModel):
    describe_on_first_visit: bool | None = None
    unlock_lore: bool | None = None
    auto_spawn_props_on_search_crit: bool | None = None
    auto_extract_party_routines: bool | None = None
    auto_extract_appointments: bool | None = None
    remote_comms_enabled: bool | None = None
    remote_comms_medium: str | None = Field(default=None, max_length=60)
    routing_mode: CampaignRoutingMode | None = None
    pinned_routing_rule_id: str | None = Field(default=None, max_length=64)
    prose_auto_guidance_enabled: bool | None = None
    prose_auto_sensitivity: ProseAutoSensitivity | None = None
    prose_auto_snoozes: list[ProseAutoSnoozeRecord] | None = Field(default=None, max_length=30)
    add_prose_auto_snooze: ProseAutoSnoozeRecord | None = None
    remove_prose_auto_snooze_hint_id: str | None = Field(default=None, max_length=128)


class CampaignPropRevealRequest(BaseModel):
    revealed: bool


class CampaignPropTransferRequest(BaseModel):
    holder_id: str = Field(..., min_length=1, max_length=128)


class CampaignWorldLoreUpdateRequest(BaseModel):
    lore_nodes: list[WorldLoreNodeDraft] = Field(default_factory=list)


class CampaignWorldLoreEntryUpsertRequest(BaseModel):
    draft: WorldLoreNodeDraft
    replace_lore_id: str | None = Field(default=None, max_length=128)
    proposal_message_id: str | None = Field(default=None, max_length=128)
    proposal_id: str | None = Field(default=None, max_length=128)


class CampaignWorldLoreEntryUpsertResponse(BaseModel):
    bundle: CampaignStateBundle
    saved_lore_id: str
    proposal: GmCodexProposal | None = None


class CampaignLoreRevealRequest(BaseModel):
    revealed: bool


class CampaignMajorEventUpdateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    summary: str = Field(..., min_length=1, max_length=2000)
    keywords: list[str] = Field(default_factory=list)
    event_timestamp: str | None = Field(default=None, max_length=64)
    updated_description: str | None = None
    environmental_tags: list[str] | None = None


class TurnBookmarkUpdateRequest(BaseModel):
    is_bookmarked: bool | None = None
    user_note: str | None = Field(default=None, max_length=500)


class TurnBookmarkSummaryResponse(BaseModel):
    summary: str


class CampaignTurnGate:
    """Keyed per-campaign asyncio.Lock registry serializing turn streams, swipes, and deletes."""

    def __init__(self) -> None:
        self._locks: dict[str, asyncio.Lock] = {}

    def lock_for(self, campaign_id: str) -> asyncio.Lock:
        lock = self._locks.get(campaign_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[campaign_id] = lock
        return lock


campaign_turn_gate = CampaignTurnGate()
