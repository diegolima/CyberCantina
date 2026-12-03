"""Turn pipeline, mechanics/RNG, state snapshot, and campaign tree schemas."""

from __future__ import annotations

from enum import Enum
import re
from typing import Any, Awaitable, Callable, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.affective import (
    MAX_TURN_ELAPSED_MINUTES_SANITY,
    AgencyLevel,
    CopingLevel,
    FeelingTone,
    IntensityLevel,
    OrdinalImpact,
    RelationalEventSpec,
    ThreatLevel,
    coerce_agency_level,
    coerce_coping_level,
    coerce_feeling_tone,
    coerce_intensity_level,
    coerce_ordinal_impact,
    coerce_threat_level,
)
from app.schemas.character import (
    CanonicalOutcomeTier,
    CharacterObjective,
    CharacterRecord,
    CharacterStateSnapshot,
    CognitionBlock,
    MemoryShard,
)
from app.schemas.chapter import CampaignChapterRecord
from app.schemas.party import (
    USER_PARTY_MEMBER_ID as USER_PARTY_MEMBER_ID,
    LocationOverrideMoveMode as LocationOverrideMoveMode,
    PartyActionKind as PartyActionKind,
    PartyActionSource as PartyActionSource,
    PartyActionSpec as PartyActionSpec,
    PartyEventDelta as PartyEventDelta,
    PartyInviteDecision as PartyInviteDecision,
    PartyInviteOutcome as PartyInviteOutcome,
    PartyRecord as PartyRecord,
    TravelIntent as TravelIntent,
)
from app.schemas.physical import (
    PhysicalStance as PhysicalStance,
    PhysicalStateOverrideRequest as PhysicalStateOverrideRequest,
    PhysicalStateResetReason as PhysicalStateResetReason,
    normalize_physical_stance,
    sanitize_physical_context,
)
from app.schemas.persona import PersonaTurnStateSnapshot
from app.schemas.persona import PersonaRecord
from app.schemas.routing import (
    CampaignRoutingMode,
    RuleClassificationScore,
    TurnRoutingDecision,
)
from app.schemas.telemetry import TurnTelemetry
from app.schemas.world import (
    DEFAULT_EDGE_SPEED_MODIFIER,
    DEFAULT_EXTERIOR_DISTANCE_METERS,
    DEFAULT_INTERIOR_DISTANCE_METERS,
    MAX_EDGE_DISTANCE_METERS,
    MAX_EDGE_SPEED_MODIFIER,
    MAX_EDGE_TRAVEL_MODE_LENGTH,
    MIN_EDGE_SPEED_MODIFIER,
    CompassDirection,
    EdgeDistanceMode,
    LocationContainer,
    LocationEdge,
    LocationNode,
    LocationProp,
    LoreNode,
    NeighborLocationView,
    normalize_compass_direction,
    normalize_edge_distance_mode,
    normalize_edge_is_vertical,
    normalize_edge_speed_modifier,
    normalize_edge_travel_mode,
    resolve_legacy_edge_distance_meters,
    resolve_legacy_edge_flags,
    validate_container_hierarchy_integrity,
)


class MentionTargetScope(str, Enum):
    """Scope of a mentioned character relative to the current location."""

    LOCAL = "local"  # Co-present in the active location
    REMOTE = "remote"  # Elsewhere in the campaign (off-site / comms)


class CharacterWhisper(BaseModel):
    """Structured representation of directed context for a single character."""

    character_id: str
    character_name: str
    target_scope: MentionTargetScope = Field(
        default=MentionTargetScope.LOCAL,
        description="Whether the character is in the room (local) or off-site (remote).",
    )
    raw_lines: list[str] = Field(
        default_factory=list,
        description="Original source lines from the user message directed to this character.",
    )
    speech_parts: list[str] = Field(
        default_factory=list,
        description="Extracted dialogue enclosed in double quotes (spoken aloud to this character).",
    )
    sensory_parts: list[str] = Field(
        default_factory=list,
        description="Extracted sensory observations / GM notes outside double quotes (perceived internally).",
    )


CheckRole = Literal[
    "active_attempt",
    "contested_reaction",
    "scene_hazard",
    "co_present_bystander",
]

DiceMode = Literal[
    "auto",
    "forced",
    "disabled",
]

ChoiceGate = Literal[
    "any",
    "critical_success",
    "success_plus",
    "failure_minus",
    "critical_failure",
]

ChoiceStatus = Literal[
    "mandatory",
    "constrained",
    "free_with_exclusions",
]

ChoiceComplianceOutcome = Literal[
    "complied",
    "coerced",
]

DEFAULT_GATE_DC: Final[int] = 12
SEARCH_COOLDOWN_TURNS: Final[int] = 5
MAX_CHOICE_LABEL_LENGTH: Final[int] = 80

PropTier = Literal["clue", "mundane_tool", "minor_consumable", "improvised_aid"]


class SpawnedLocationProp(LocationProp):
    """Runtime location prop created on a branch (via /search Crit auto-spawn or GM Mode)."""

    location_id: str


class PropClaim(BaseModel):
    """Explicit room prop pickup claim emitted by Phase 5 World Clerk."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=list(schema.get("properties", {}).keys())
        )
    )

    prop_id: str = Field(
        ...,
        min_length=1,
        description="Exact ID of the visible, unclaimed prop in the active location that was picked up.",
    )
    holder_id: str = Field(
        ...,
        min_length=1,
        description="'player' if the player character picked up the prop, or the co-present NPC character_id.",
    )
MAX_CHOICE_OPTIONS: Final[int] = 6


class CharacterChoiceOption(BaseModel):
    """A single choice/possibility directed to a character."""

    label: str = Field(min_length=1, max_length=MAX_CHOICE_LABEL_LENGTH)
    gate: ChoiceGate = "any"

    @field_validator("label", mode="before")
    @classmethod
    def _sanitize_label(cls, v: Any) -> str:
        if v is None:
            return ""
        s = str(v).strip()
        s = re.sub(r"\s+", " ", s)
        s = re.sub(r"[<>]", "", s).strip()
        return s[:MAX_CHOICE_LABEL_LENGTH]


class CharacterChoiceSet(BaseModel):
    """Collection of options presented to a character, with an optional custom gate DC."""

    options: list[CharacterChoiceOption] = Field(min_length=1, max_length=MAX_CHOICE_OPTIONS)
    gate_difficulty_class: int = Field(default=DEFAULT_GATE_DC, ge=1, le=30)

    @model_validator(mode="after")
    def _unique_labels_casefold(self) -> CharacterChoiceSet:
        seen = set()
        for opt in self.options:
            norm = opt.label.casefold()
            if norm in seen:
                raise ValueError(f"Duplicate choice option label: '{opt.label}'")
            seen.add(norm)
        return self

    @property
    def has_gates(self) -> bool:
        return any(opt.gate != "any" for opt in self.options)


class ChoiceResolution(BaseModel):
    """Unchangeable audit snapshot of what Phase 3 was told. Never recomputed on load."""

    character_id: str
    status: ChoiceStatus
    gate_roll_tier: CanonicalOutcomeTier | None = None
    allowed: list[str] = Field(default_factory=list)
    excluded: list[str] = Field(default_factory=list)
    ruleset_version: int = 1


class MechanicsTrigger(BaseModel):
    """Auxiliary detection of an uncertain/risky action requiring an RNG check."""

    requires_roll: bool = False
    action_description: str = ""
    skill_or_approach: str = "General"
    difficulty_class: int = Field(default=12, ge=5, le=25)
    relevant_modifier: int = Field(default=0, ge=-5, le=8)


class CharacterCheckSpec(BaseModel):
    """JSON-Schema-safe per-character check specification emitted in a single Phase 1 pass."""

    character_id: str = Field(
        description="Exact character ID from Characters Present in Room."
    )
    requires_roll: bool = Field(
        default=False,
        description="True ONLY if this specific character attempts, resists, or is directly exposed to a risky action this turn.",
    )
    check_role: CheckRole = Field(
        default="active_attempt",
        description="Role in the check: 'active_attempt' (initiating action), 'contested_reaction' (defending/resisting), or 'scene_hazard' (reacting to hazard).",
    )
    action_description: str = Field(
        default="",
        description="Action or reaction phrased strictly from THIS character's perspective and agency.",
    )
    skill_or_approach: str = Field(
        default="General",
        description="Relevant skill or approach for this character.",
    )
    difficulty_class: int = Field(default=12, ge=5, le=25)
    relevant_modifier: int = Field(
        default=0,
        ge=-5,
        le=8,
        description="Modifier derived from this character's archetype, tagline, and equipped/carried gear.",
    )


class DiceRollResult(BaseModel):
    """Resolved d20 check injected into Zone 4 so the Actor narrates the outcome."""

    character_id: str | None = None
    character_name: str | None = None
    check_role: CheckRole = "active_attempt"
    is_manual_override: bool = False
    is_choice_gate: bool = False
    action_description: str
    skill_or_approach: str
    d20_raw: int = Field(ge=1, le=20)
    modifier: int
    total: int
    difficulty_class: int
    outcome_tier: CanonicalOutcomeTier
    plan_directive: str = Field(
        default="",
        description="Explicit instruction governing how the character's Phase 3 <plan> is affected.",
    )
    narrative_directive: str = Field(
        description="Explicit instruction governing Phase 4 prose depiction and consequences."
    )

    @field_validator("outcome_tier", mode="before")
    @classmethod
    def _normalize_legacy_outcome_tier(cls, v: Any) -> Any:
        if v == "Failure with Consequence":
            return "Failure with Consequences"
        if v == "Partial Success":
            return "Simple Failure"
        return v


_PRE_TURN_LLM_REQUIRED_KEYS: tuple[str, ...] = (
    "user_sentiment",
    "subtext_interpretation",
    "mentioned_entities",
    "memory_search_queries",
    "spatial_intent",
    "target_location_hint",
    "active_speaker_id",
    "speaker_order",
    "mechanics_check",
    "character_checks",
    "revealed_persona_keys",
)


class PreTurnLLMOutput(BaseModel):
    """Grammar-safe Phase 1 output produced by the Auxiliary Pre-Processor LLM."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=[
                k
                for k in _PRE_TURN_LLM_REQUIRED_KEYS
                if k in schema.get("properties", {})
            ]
        )
    )

    user_sentiment: str = Field(
        default="neutral, attentive",
        description="Emotional tone of the user's message.",
    )
    subtext_interpretation: str = Field(
        default="Direct communication without hidden subtext.",
        description="What the user's character is implying or probing for beneath literal words.",
    )
    mentioned_entities: list[str] = Field(
        default_factory=list,
        description="Characters, places, factions, or items referenced.",
    )
    memory_search_queries: list[str] = Field(
        default_factory=list,
        description="1-2 semantic queries to run against the vector store.",
    )
    spatial_intent: Literal["stay", "move_known", "explore_new", "connect_existing"] = "stay"
    target_location_hint: str | None = None
    active_speaker_id: str | None = Field(
        default=None,
        description="Character ID selected to speak on this turn from characters present at active_location.",
    )
    speaker_order: list[str] = Field(
        default_factory=list,
        description="Ordered list of character IDs present at active_location who may speak or banter.",
    )
    mechanics_check: MechanicsTrigger = Field(default_factory=MechanicsTrigger)
    character_checks: list[CharacterCheckSpec] = Field(default_factory=list)
    revealed_persona_keys: list[str] = Field(
        default_factory=list,
        description="Secret persona keys explicitly revealed by the player's message this turn.",
    )


class PreTurnWithRoutingLLMOutput(PreTurnLLMOutput):
    """Phase 1 structured output subclass used ONLY when situational routing piggybacks on Phase 1."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=[
                k
                for k in (*_PRE_TURN_LLM_REQUIRED_KEYS, "routing_scores")
                if k in schema.get("properties", {})
            ]
        )
    )

    routing_scores: list[RuleClassificationScore] = Field(
        default_factory=list,
        description="Confidence scores (0.0-1.0) for each active situational routing rule.",
    )


class PreTurnAnalysis(PreTurnLLMOutput):
    """Hydrated Phase 1 pre-turn analysis with deterministic per-character RNG results."""

    dice_mode: DiceMode = Field(
        default="auto",
        description="Effective RNG mode ('auto', 'forced', or 'disabled') applied to this turn.",
    )
    manual_dice_value: int | None = Field(
        default=None,
        ge=1,
        le=20,
        description="Pinned d20 value if user specified one in 'forced' mode; None when random or non-forced.",
    )
    character_rolls: dict[str, DiceRollResult] = Field(default_factory=dict)
    resolved_roll: DiceRollResult | None = None
    character_choices: dict[str, CharacterChoiceSet] = Field(default_factory=dict)
    choice_resolutions: dict[str, ChoiceResolution] = Field(default_factory=dict)
    dice_mode_promoted: bool = False
    is_search_action: bool = False
    search_focus: str | None = None
    roll_was_pinned: bool = False
    party_action: PartyActionSpec | None = None
    routing_scores: list[RuleClassificationScore] = Field(default_factory=list)
    prose_guidance: str | None = Field(
        default=None,
        description="Ephemeral single-turn Phase 4 prose guidance stripped from user_message (never persisted into LLM context).",
    )

    @model_validator(mode="before")
    @classmethod
    def _backfill_legacy_dice_mode(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "dice_mode" not in data or data["dice_mode"] is None:
                char_rolls = data.get("character_rolls") or {}
                resolved = data.get("resolved_roll")
                has_manual = False
                manual_val = None
                if isinstance(resolved, dict) and resolved.get("is_manual_override"):
                    has_manual = True
                    manual_val = resolved.get("d20_raw")
                elif isinstance(char_rolls, dict):
                    for r in char_rolls.values():
                        if isinstance(r, dict) and r.get("is_manual_override"):
                            has_manual = True
                            manual_val = r.get("d20_raw")
                            break
                if has_manual:
                    data["dice_mode"] = "forced"
                    data["manual_dice_value"] = manual_val
                else:
                    data["dice_mode"] = "auto"
        return data

    @model_validator(mode="after")
    def _populate_resolved_roll(self) -> PreTurnAnalysis:
        if self.dice_mode == "disabled":
            self.character_rolls = {}
            self.resolved_roll = None
            self.mechanics_check.requires_roll = False
            for c in self.character_checks:
                c.requires_roll = False
            self.manual_dice_value = None
            return self

        if self.dice_mode != "forced":
            self.manual_dice_value = None

        if self.resolved_roll is None and self.character_rolls:
            if self.active_speaker_id and self.active_speaker_id in self.character_rolls:
                self.resolved_roll = self.character_rolls[self.active_speaker_id]
            else:
                self.resolved_roll = next(iter(self.character_rolls.values()))
        elif not self.character_rolls and self.active_speaker_id != "__solo__" and not self.is_search_action:
            self.resolved_roll = None
        return self


RecallSourceType = Literal[
    "lore", "location_lore", "container_lore", "character_shard", "episodic_chunk", "turn_verbatim", "item_lore"
]


class RecalledMemoryItem(BaseModel):
    """A single world/location lore, character shard, item lore, or episodic memory retrieved for Zone 4."""

    id: str
    source_type: RecallSourceType
    title: str
    content: str
    short_content: str | None = None
    render_form: Literal["full", "short"] = "full"
    score: float = 1.0


class WorldStateSnapshot(BaseModel):
    """Turn-indexed snapshot of the world clock and active location."""

    turn_id: str
    world_timestamp: str
    active_location_id: str
    scene_flags: list[str] = Field(default_factory=list)
    campaign_elapsed_minutes: int = Field(
        default=0,
        ge=0,
        description="Monotonic in-campaign elapsed minutes accumulated since Turn 0.",
    )
    visited_location_ids: list[str] = Field(default_factory=list)
    visited_container_ids: list[str] = Field(default_factory=list)
    revealed_lore_ids: list[str] = Field(default_factory=list)
    revealed_edge_ids: list[str] = Field(default_factory=list)
    revealed_prop_ids: list[str] = Field(default_factory=list)
    claimed_prop_ids: list[str] = Field(default_factory=list)
    spawned_props: list[SpawnedLocationProp] = Field(default_factory=list)
    location_search_last_turn_depth: dict[str, int] = Field(default_factory=dict)
    auto_spawned_prop_location_ids: list[str] = Field(default_factory=list)
    parties: list[PartyRecord] = Field(default_factory=list)


NarrativeVoice = Literal["first_person", "storyteller"]


class CampaignWorldSettings(BaseModel):
    """Per-campaign world behavior settings copied from base world defaults."""

    describe_on_first_visit: bool = True
    unlock_lore: bool = False
    auto_spawn_props_on_search_crit: bool = False
    auto_extract_party_routines: bool = False
    narrative_voice: NarrativeVoice = "first_person"
    routing_mode: CampaignRoutingMode = "auto"
    pinned_routing_rule_id: str | None = None


class FirstVisitDescriptionCard(BaseModel):
    """Cosmetic atmospheric description card injected when arriving at an unvisited entity."""

    entity_type: Literal["container", "location"]
    entity_id: str
    depth: int = 0
    title: str
    description: str


class FirstVisitMediaItem(BaseModel):
    """Cosmetic arrival image (with optional linked video) attached when entering an unvisited container or location."""

    entity_type: Literal["container", "location"]
    entity_id: str
    depth: int = 0
    entity_name: str
    media_id: str
    image_url: str
    label: str = ""
    video_url: str | None = None
    video_mime_type: str | None = None


class ImprovisedLocationSpec(BaseModel):
    """New location node dynamically created when characters explore an unmapped room/area."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=list(schema.get("properties", {}).keys())
        )
    )

    name: str
    summary: str
    description: str
    environmental_tags: list[str] = Field(default_factory=list)
    entry_direction_label: str = "Doorway"
    return_direction_label: str = "Back the way you came"
    compass_direction: CompassDirection = "N"
    distance_meters: int = Field(
        default=DEFAULT_INTERIOR_DISTANCE_METERS,
        ge=1,
        le=MAX_EDGE_DISTANCE_METERS,
        description=(
            "Physical distance in meters along the passage "
            "(10-60 for interior rooms, 80-500 for nearby exterior streets/courtyards)."
        ),
    )
    is_exterior: bool = Field(
        default=False,
        description="True if the newly explored location is outside the current building/compound; False if exploring deeper inside.",
    )
    distance_mode: EdgeDistanceMode = Field(
        default="flexible",
        description="Distance rule: 'flexible' (default), 'locked', or 'non_euclidean' (strictly for magic portals/teleport/folded space).",
    )
    is_vertical: bool = Field(
        default=False,
        description="True if the link is primarily a vertical climb/descent (ladder, stairs, shaft, hatch, elevator).",
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_distance(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        is_ext = bool(data.get("is_exterior"))
        fallback = (
            DEFAULT_EXTERIOR_DISTANCE_METERS if is_ext else DEFAULT_INTERIOR_DISTANCE_METERS
        )
        resolved = resolve_legacy_edge_distance_meters(data, fallback=fallback)
        resolved = resolve_legacy_edge_flags(resolved)
        if isinstance(resolved, dict) and "distance_meters" not in resolved:
            resolved["distance_meters"] = fallback
        return resolved

    @field_validator("compass_direction", mode="before")
    @classmethod
    def _coerce_compass_direction(cls, v: Any) -> CompassDirection:
        if v is None:
            return "N"
        return normalize_compass_direction(str(v))

    @field_validator("distance_mode", mode="before")
    @classmethod
    def _coerce_distance_mode(cls, v: Any) -> EdgeDistanceMode:
        return normalize_edge_distance_mode(v)

    @field_validator("is_vertical", mode="before")
    @classmethod
    def _coerce_is_vertical(cls, v: Any) -> bool:
        return normalize_edge_is_vertical(v)


class ImprovisedLinkSpec(BaseModel):
    """Bidirectional link connecting the active location to an existing non-adjacent known location."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=[
                k
                for k in schema.get("properties", {}).keys()
                if k != "clamped_from_meters"
            ]
        )
    )

    to_location_id: str = Field(
        default="",
        description="Exact location ID of the existing non-adjacent destination.",
    )
    entry_direction_label: str = Field(
        default="Direct route",
        description="Short outgoing passage label from the current location toward the target.",
    )
    return_direction_label: str = Field(
        default="Back the way you came",
        description="Short return passage label from the target back to the current location.",
    )
    compass_direction: CompassDirection = "N"
    distance_meters: int = Field(
        default=DEFAULT_EXTERIOR_DISTANCE_METERS,
        ge=1,
        le=MAX_EDGE_DISTANCE_METERS,
        description="Physical length of the newly opened direct route in meters.",
    )
    speed_modifier: float = Field(
        default=DEFAULT_EDGE_SPEED_MODIFIER,
        ge=MIN_EDGE_SPEED_MODIFIER,
        le=MAX_EDGE_SPEED_MODIFIER,
        description="Pace multiplier along this passage (1.0 normal walking, 2.0 sprint/jog, 3.0 bike/mount, 10.0 vehicle).",
    )
    travel_mode: str | None = Field(
        default=None,
        max_length=MAX_EDGE_TRAVEL_MODE_LENGTH,
        description="Optional short travel mode label (e.g. 'Alleyway', 'Sprint', 'Portal'), or null.",
    )
    distance_mode: EdgeDistanceMode = Field(
        default="flexible",
        description="'flexible' (default) or 'non_euclidean' strictly for magic portals/teleport/folded space.",
    )
    is_vertical: bool = Field(
        default=False,
        description="True if this route is a vertical transition (stairs, ladder, hatch, elevator).",
    )
    clamped_from_meters: int | None = Field(
        default=None,
        description="Original un-clamped meters before 2D geometry clamping adjusted the improvised link.",
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        resolved = resolve_legacy_edge_distance_meters(
            data, fallback=DEFAULT_EXTERIOR_DISTANCE_METERS
        )
        resolved = resolve_legacy_edge_flags(resolved)
        if isinstance(resolved, dict) and "distance_meters" not in resolved:
            resolved["distance_meters"] = DEFAULT_EXTERIOR_DISTANCE_METERS
        return resolved

    @field_validator("compass_direction", mode="before")
    @classmethod
    def _coerce_link_compass(cls, v: Any) -> CompassDirection:
        if v is None:
            return "N"
        return normalize_compass_direction(str(v))

    @field_validator("speed_modifier", mode="before")
    @classmethod
    def _coerce_link_speed(cls, v: Any) -> float:
        return normalize_edge_speed_modifier(v)

    @field_validator("travel_mode", mode="before")
    @classmethod
    def _coerce_link_travel_mode(cls, v: Any) -> str | None:
        return normalize_edge_travel_mode(v)

    @field_validator("distance_mode", mode="before")
    @classmethod
    def _coerce_link_distance_mode(cls, v: Any) -> EdgeDistanceMode:
        return normalize_edge_distance_mode(v)

    @field_validator("is_vertical", mode="before")
    @classmethod
    def _coerce_link_is_vertical(cls, v: Any) -> bool:
        return normalize_edge_is_vertical(v)


class ExtractedCharacterMemory(BaseModel):
    """Per-character high-salience personal memory extracted by the Phase 4 Clerk."""

    character_id: str = Field(
        default="",
        description="ID (or name) of the present character who experienced this personal memory.",
    )
    title: str = Field(
        description="Short 3-6 word evocative title for the memory."
    )
    content: str = Field(
        description=(
            "Strictly 1-2 synthesized sentences capturing the specific event/catalyst and "
            "the character's personal/emotional takeaway."
        )
    )
    significance: Literal["trauma", "bonding", "betrayal", "revelation", "vow", "commitment"] = Field(
        default="revelation",
        description="Category of personal significance: 'trauma', 'bonding', 'betrayal', 'revelation', 'vow', or 'commitment'.",
    )
    keywords: list[str] = Field(
        default_factory=list,
        description="2-5 entity names or trigger keywords for semantic recall.",
    )
    emotional_weight: float = Field(
        default=0.85,
        ge=0.0,
        le=1.0,
        description="Emotional intensity weight (0.75-1.0 for transformative moments).",
    )
    supersedes_memory_id: str | None = Field(
        default=None,
        description=(
            "If this refines or updates an existing ephemeral memory from the ongoing scene, "
            "set to that memory's ID instead of creating a duplicate."
        ),
    )

    @field_validator("significance", mode="before")
    @classmethod
    def _coerce_significance(
        cls, v: Any
    ) -> Literal["trauma", "bonding", "betrayal", "revelation", "vow", "commitment"]:
        if isinstance(v, str):
            low = v.strip().lower()
            if low in {"trauma", "bonding", "betrayal", "revelation", "vow", "commitment"}:
                return low  # type: ignore[return-value]
            if "traum" in low or "fear" in low or "scar" in low:
                return "trauma"
            if "bond" in low or "trust" in low or "friend" in low:
                return "bonding"
            if "betray" in low or "decei" in low or "lie" in low:
                return "betrayal"
            if "commit" in low or "deal" in low or "contract" in low or "rendezvous" in low or "deadline" in low:
                return "commitment"
            if "vow" in low or "promis" in low or "oath" in low or "swear" in low:
                return "vow"
        return "revelation"


class MajorEventSpec(BaseModel):
    """Structured permanent world-changing or location-changing milestone emitted by the Phase 5 World Clerk."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=list(schema.get("properties", {}).keys())
        )
    )

    scope: Literal["world", "location"] = Field(
        description=(
            "'world' for permanent realm/region/faction-wide historical events; "
            "'location' for permanent physical or regime changes to the current location."
        )
    )
    evocative_title: str = Field(
        min_length=1,
        max_length=100,
        description="Concise 1-sentence evocative title WITHOUT date prefix.",
    )
    summary: str = Field(
        min_length=1,
        max_length=1500,
        description=(
            "Brief objective summary explicitly naming involved character(s)/persona(s) and, "
            "for world events, referencing the location where it occurred."
        ),
    )
    keywords: list[str] = Field(
        default_factory=list,
        description="Relevant entity, character, faction, and location trigger keywords.",
    )
    location_description_update: str | None = Field(
        default=None,
        description=(
            "For scope=='location' only: targeted revision of the current location's description "
            "preserving unchanged layout/details while updating what permanently changed. Null for scope=='world'."
        ),
    )
    environmental_tags_added: list[str] = Field(
        default_factory=list,
        description="For scope=='location' only: new permanent environmental tags to add.",
    )
    environmental_tags_removed: list[str] = Field(
        default_factory=list,
        description="For scope=='location' only: obsolete environmental tags to remove.",
    )


class MajorEventRecord(BaseModel):
    """Persisted branch-safe Major Event chronicle record stored on PostTurnStateDelta."""

    id: str
    turn_id: str
    scope: Literal["world", "location"]
    date_label: str = ""
    title: str
    summary: str
    keywords: list[str] = Field(default_factory=list)
    lore_node_id: str | None = None
    location_id: str | None = None
    location_name: str | None = None
    previous_description: str | None = None
    updated_description: str | None = None
    tags_added: list[str] = Field(default_factory=list)
    tags_removed: list[str] = Field(default_factory=list)
    deleted: bool = False


class WorldPostTurnDelta(BaseModel):
    """Global world-state output produced by the Post-Turn World Clerk (clock, space, flags, macro events)."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=list(schema.get("properties", {}).keys())
        )
    )

    elapsed_minutes: int = Field(
        default=2,
        ge=0,
        le=MAX_TURN_ELAPSED_MINUTES_SANITY,
        description="Narrative time elapsed during this turn in minutes.",
    )
    new_world_timestamp: str | None = Field(
        default=None,
        description=(
            "Absolute in-world time ('YYYY-MM-DD HH:MM') at the END of this turn, set only when the "
            "turn states or clearly implies a specific time or a time skip (e.g. 'it's 5am', "
            "'they slept until morning', 'three days later'). Overrides elapsed_minutes."
        ),
    )
    transition_type: Literal["stay", "move_existing", "improvise_new", "connect_existing"] = "stay"
    target_location_id: str | None = None
    improvised_location: ImprovisedLocationSpec | None = None
    improvised_link: ImprovisedLinkSpec | None = None
    notable_event_summary: str | None = Field(
        default=None,
        description="1-sentence objective summary if a significant macro plot or world-state event transpired.",
    )
    scene_flags_updated: list[str] = Field(default_factory=list)
    scene_flags_removed: list[str] = Field(default_factory=list)
    revealed_secret_lore_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Exact IDs from the candidate unrevealed location/container secrets whose substance was "
            "actually disclosed, discovered, or witnessed in public turn prose. Empty list otherwise."
        ),
    )
    claimed_props: list[PropClaim] = Field(
        default_factory=list,
        description=(
            "Explicit room prop pickups matching visible, unclaimed props at the active location "
            "with holder_id set to 'player' or a co-present character_id. Empty list if none picked up."
        ),
    )
    major_event: MajorEventSpec | None = Field(
        default=None,
        description=(
            "Emit ONLY when a permanent world-changing or location-changing event occurred this turn "
            "(null on ~90%+ of routine turns)."
        ),
    )
    player_physical_stance: PhysicalStance = Field(
        default="unspecified",
        description=(
            "Player's bodily stance at the END of this turn: 'unspecified', 'standing', 'sitting', "
            "'leaning', 'crouching', 'kneeling', 'lying_down', 'moving', 'restrained', or 'incapacitated'. "
            "Carry forward the starting stance verbatim unless the turn depicts an explicit physical change."
        ),
    )
    player_physical_context: str = Field(
        default="",
        description=(
            "Concise <=15-word anchor for the player's orientation (on stomach/back/side), micro-location, "
            "and hands/contact at the end of this turn. Carry forward verbatim when unchanged; empty string if none."
        ),
    )

    @field_validator("elapsed_minutes", mode="before")
    @classmethod
    def _clamp_elapsed_minutes(cls, v: Any) -> int:
        try:
            return max(0, min(MAX_TURN_ELAPSED_MINUTES_SANITY, int(round(float(v)))))
        except (TypeError, ValueError):
            return 2

    @field_validator("player_physical_stance", mode="before")
    @classmethod
    def _coerce_player_physical_stance(cls, v: Any) -> PhysicalStance:
        return normalize_physical_stance(v)

    @field_validator("player_physical_context", mode="before")
    @classmethod
    def _coerce_player_physical_context(cls, v: Any) -> str:
        return sanitize_physical_context(v)


CharacterLocationTransition = Literal["stay_here", "follow_player", "move_to_neighbor"]


ObjectiveAction = Literal["keep", "set", "refine", "complete", "abandon"]


class ObjectiveTransitionRecord(BaseModel):
    """Audit log record capturing an arc objective transition for AgentChangesModal."""

    action: ObjectiveAction
    previous_objective: CharacterObjective | None = None
    new_objective: CharacterObjective | None = None
    disruption_triggered: bool = False


class CharacterAgentDelta(BaseModel):
    """Per-character post-turn state mutation proposal emitted by a Character State Agent."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=[
                k
                for k in schema.get("properties", {}).keys()
                if k not in ("valence_delta", "arousal_delta")
            ]
        )
    )

    mood_label: str = Field(
        default="Observant and composed",
        description="2-4 word evocative mood description capturing the character's current affective state.",
    )
    affect_tone: FeelingTone | None = Field(
        default=None,
        description="Categorical post-turn emotional tone of this character after the exchange.",
    )
    affect_intensity: IntensityLevel | None = Field(
        default=None,
        description="Categorical post-turn emotional activation/intensity level.",
    )
    affect_agency: AgencyLevel | None = Field(
        default=None,
        description="Categorical post-turn sense of agency, control, or dominance.",
    )
    scene_threat: ThreatLevel = Field(
        default="none",
        description="Perceived immediate danger or stakes at the end of the turn.",
    )
    scene_coping: CopingLevel = Field(
        default="adequate",
        description="Confidence in handling or mastering the immediate situation.",
    )
    goal_congruence: OrdinalImpact = Field(
        default="none",
        description="How this turn affected the character's active want/goal.",
    )
    scene_surprise: IntensityLevel = Field(
        default="calm",
        description="How unexpected, uncanny, or shocking this turn's events were.",
    )
    relational_events: list[RelationalEventSpec] = Field(
        default_factory=list,
        description=(
            "Structured dyadic relationship shifts toward 'user' or co-present character IDs "
            "whose standing changed this turn. Empty list if no relationship shifted."
        ),
    )
    valence_delta: float = Field(
        default=0.0,
        ge=-1.0,
        le=1.0,
        description="Signed change in emotional valence relative to pre-turn baseline (legacy fallback).",
    )
    arousal_delta: float = Field(
        default=0.0,
        ge=-1.0,
        le=1.0,
        description="Signed change in emotional arousal/intensity relative to pre-turn baseline (legacy fallback).",
    )
    updated_want: str | None = Field(
        default=None,
        description="Optional refreshed 1-sentence immediate goal if the scene shifted what this character wants.",
    )
    objective_action: ObjectiveAction = Field(
        default="keep",
        description=(
            "Arc-level strategic goal transition: 'keep' (default on routine turns), 'set' (only when no active arc "
            "objective exists or a Major Event/severe shock forced a new arc goal), 'refine' (update active objective "
            "terms/deadline), 'complete' (goal genuinely achieved), or 'abandon' (goal dropped/invalidated)."
        ),
    )
    objective_summary: str | None = Field(
        default=None,
        description="Concise 1-sentence arc objective text when objective_action is 'set' or 'refine', else null.",
    )
    objective_deadline_cue: str | None = Field(
        default=None,
        description="Optional short in-world time/condition anchor (e.g. 'at daybreak') when setting/refining, else null.",
    )
    stance_updates: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Sparse 'target: stance' pairs for entities whose standing shifted this turn "
            "(use 'user' for the player and character ID or name for other characters; each stance is 1 short sentence)."
        ),
    )
    items_equipped: list[str] = Field(
        default_factory=list,
        description="Items or clothing newly put on, worn, drawn, or wielded by this character this turn.",
    )
    items_unequipped: list[str] = Field(
        default_factory=list,
        description="Previously equipped items stowed, holstered, or tucked back into carried inventory (not dropped).",
    )
    items_obtained: list[str] = Field(
        default_factory=list,
        description="Items newly picked up, received, or pocketed into carried inventory by this character.",
    )
    items_removed: list[str] = Field(
        default_factory=list,
        description="Items dropped, handed over to someone else, stripped off and left behind, or consumed.",
    )
    location_transition: CharacterLocationTransition = Field(
        default="stay_here",
        description=(
            "'stay_here' if staying in the starting room, 'follow_player' if moving together with the player "
            "to the new active scene location, or 'move_to_neighbor' if departing independently to an adjacent exit."
        ),
    )
    target_location_id: str | None = Field(
        default=None,
        description="Destination neighbor location ID when location_transition == 'move_to_neighbor'.",
    )
    new_memories: list[ExtractedCharacterMemory] = Field(
        default_factory=list,
        description=(
            "Transformative personal memories ('trauma', 'bonding', 'betrayal', 'revelation', 'vow') "
            "formed by THIS character on this turn. Empty list on ordinary turns."
        ),
    )
    persona_secrets_disclosed_to: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Gossip exchange: mapping of recipient character_id to secret persona keys communicated in dialogue.",
    )
    physical_stance: PhysicalStance = Field(
        default="unspecified",
        description=(
            "Character's bodily stance at the END of this turn: 'unspecified', 'standing', 'sitting', "
            "'leaning', 'crouching', 'kneeling', 'lying_down', 'moving', 'restrained', or 'incapacitated'. "
            "Carry forward the pre-turn stance verbatim unless the turn depicts an explicit physical transition."
        ),
    )
    physical_context: str = Field(
        default="",
        description=(
            "Concise <=15-word anchor for orientation (on stomach/back/side), micro-location, and hands/contact "
            "at the end of this turn. Carry forward verbatim when unchanged; empty string if none."
        ),
    )

    @field_validator("objective_action", mode="before")
    @classmethod
    def _coerce_objective_action(cls, v: Any) -> ObjectiveAction:
        if isinstance(v, str):
            low = v.strip().lower()
            if low in ("keep", "set", "refine", "complete", "abandon"):
                return low  # type: ignore[return-value]
        return "keep"

    @field_validator("affect_tone", mode="before")
    @classmethod
    def _coerce_opt_tone(cls, v: Any) -> FeelingTone | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return coerce_feeling_tone(v)

    @field_validator("affect_intensity", mode="before")
    @classmethod
    def _coerce_opt_intensity(cls, v: Any) -> IntensityLevel | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return coerce_intensity_level(v)

    @field_validator("affect_agency", mode="before")
    @classmethod
    def _coerce_opt_agency(cls, v: Any) -> AgencyLevel | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return coerce_agency_level(v)

    @field_validator("scene_threat", mode="before")
    @classmethod
    def _coerce_scene_threat(cls, v: Any) -> ThreatLevel:
        return coerce_threat_level(v)

    @field_validator("scene_coping", mode="before")
    @classmethod
    def _coerce_scene_coping(cls, v: Any) -> CopingLevel:
        return coerce_coping_level(v)

    @field_validator("goal_congruence", mode="before")
    @classmethod
    def _coerce_goal_congruence(cls, v: Any) -> OrdinalImpact:
        return coerce_ordinal_impact(v)

    @field_validator("scene_surprise", mode="before")
    @classmethod
    def _coerce_scene_surprise(cls, v: Any) -> IntensityLevel:
        return coerce_intensity_level(v, default="calm")

    @field_validator("valence_delta", "arousal_delta", mode="before")
    @classmethod
    def _clamp_affect_delta(cls, v: Any) -> float:
        try:
            return round(max(-1.0, min(1.0, float(v))), 2)
        except (TypeError, ValueError):
            return 0.0

    @field_validator("stance_updates", mode="before")
    @classmethod
    def _coerce_stance_updates(cls, v: Any) -> dict[str, str]:
        if isinstance(v, dict):
            return {
                str(k).strip(): str(val).strip()
                for k, val in v.items()
                if str(k).strip() and val is not None and str(val).strip()
            }
        if isinstance(v, list):
            out: dict[str, str] = {}
            for entry in v:
                if isinstance(entry, str) and ":" in entry:
                    target, stance = entry.split(":", 1)
                    if target.strip() and stance.strip():
                        out[target.strip()] = stance.strip()
                elif isinstance(entry, dict):
                    target = str(
                        entry.get("character")
                        or entry.get("target")
                        or entry.get("id")
                        or ""
                    ).strip()
                    stance = str(
                        entry.get("stance") or entry.get("note") or entry.get("view") or ""
                    ).strip()
                    if target and stance:
                        out[target] = stance
            return out
        return {}

    @field_validator("location_transition", mode="before")
    @classmethod
    def _coerce_location_transition(cls, v: Any) -> CharacterLocationTransition:
        if isinstance(v, str):
            low = v.strip().lower()
            if low in ("stay_here", "follow_player", "move_to_neighbor"):
                return low  # type: ignore[return-value]
            if "follow" in low or "with_player" in low or "accompany" in low:
                return "follow_player"
            if "neighbor" in low or "depart" in low or "leave" in low or "move" in low:
                return "move_to_neighbor"
        return "stay_here"

    @field_validator("physical_stance", mode="before")
    @classmethod
    def _coerce_physical_stance(cls, v: Any) -> PhysicalStance:
        return normalize_physical_stance(v)

    @field_validator("physical_context", mode="before")
    @classmethod
    def _coerce_physical_context(cls, v: Any) -> str:
        return sanitize_physical_context(v)


class PersonaGossipEvent(BaseModel):
    """A secret persona trait shared between NPCs during narrative prose."""

    source_character_id: str
    recipient_character_id: str
    trait_key: str
    verbatim_reference: str = Field(
        default="",
        description="Snippet from raw_prose substantiating the gossip.",
    )


class DisputedItemDecision(BaseModel):
    """Single item custody ruling issued by the Clerk Arbitrator."""

    item_name: str = Field(description="Name of the contested item.")
    winner_id: str = Field(
        description="Winning character_id who holds the item at the end of the turn, 'user' if the player holds it, or 'none' if nobody acquired it."
    )
    rationale: str = Field(
        default="",
        description="Brief 1-sentence justification grounded in the narrative prose and dice outcome.",
    )


class ArbitrationRulingRecord(BaseModel):
    """Structured audit record for a contested item custody decision."""

    item_name: str
    reason: Literal["multi_claim", "unrelinquished_transfer"]
    claimant_ids: list[str] = Field(default_factory=list)
    prior_holder_id: str | None = None
    winner_id: str  # character_id, 'user', or 'none'
    winner_label: str
    rationale: str = ""


class InventoryArbitrationResult(BaseModel):
    """Clerk arbitration output resolving contested item claims across Character Agents."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=list(schema.get("properties", {}).keys())
        )
    )

    decisions: list[DisputedItemDecision] = Field(default_factory=list)


class PostTurnStateDelta(BaseModel):
    """Composite post-turn state record combining Global World Clerk output and reconciled Character Agent deltas."""

    elapsed_minutes: int = Field(
        default=2,
        ge=0,
        le=MAX_TURN_ELAPSED_MINUTES_SANITY,
        description="Narrative time elapsed during this turn in minutes.",
    )
    new_world_timestamp: str | None = Field(
        default=None,
        description=(
            "Absolute in-world time ('YYYY-MM-DD HH:MM') at the END of this turn, set only when the "
            "turn states or clearly implies a specific time or a time skip (e.g. 'it's 5am', "
            "'they slept until morning', 'three days later'). Overrides elapsed_minutes."
        ),
    )
    transition_type: Literal["stay", "move_existing", "improvise_new", "connect_existing"] = "stay"
    target_location_id: str | None = None
    improvised_location: ImprovisedLocationSpec | None = None
    improvised_link: ImprovisedLinkSpec | None = None
    traversed_location_ids: list[str] = Field(default_factory=list)
    notable_event_summary: str | None = Field(
        default=None,
        description="1-sentence atomic memory if a significant plot or relationship event transpired.",
    )
    scene_flags_updated: list[str] = Field(default_factory=list)
    scene_flags_removed: list[str] = Field(default_factory=list)
    inventory_added: list[str] = Field(
        default_factory=list,
        description="Items or clothing newly put on, picked up, or acquired by the active character this turn.",
    )
    inventory_removed: list[str] = Field(
        default_factory=list,
        description="Items or clothing taken off, dropped, given away, or consumed by the active character this turn.",
    )
    relationship_shift_note: str | None = None
    character_memories: list[ExtractedCharacterMemory] = Field(
        default_factory=list,
        description=(
            "Significant personal memories (trauma, bonding, betrayal, revelation, vow) formed "
            "this turn by characters present in the scene. Empty list on ordinary turns."
        ),
    )
    character_deltas: dict[str, CharacterAgentDelta] = Field(
        default_factory=dict,
        description="Per-character post-turn deltas indexed by character_id.",
    )
    arbitration_notes: list[str] = Field(
        default_factory=list,
        description="Audit log of Clerk arbitration rulings if item disputes occurred this turn.",
    )
    character_names: dict[str, str] = Field(
        default_factory=dict,
        description="Snapshot map of character_id -> display name for all agents that ran on this turn.",
    )
    arbitration_rulings: list[ArbitrationRulingRecord] = Field(
        default_factory=list,
        description="Structured item custody rulings linking winners, losing claimants, and prior holders.",
    )
    compacted_character_ids: list[str] = Field(
        default_factory=list,
        description="Character IDs whose aged ephemeral memories were consolidated into a compacted shard this turn.",
    )
    first_visit_cards: list[FirstVisitDescriptionCard] = Field(
        default_factory=list,
        description="Cosmetic first-visit location and container description cards attached to this turn.",
    )
    first_visit_media: list[FirstVisitMediaItem] = Field(
        default_factory=list,
        description="Cosmetic first-visit location and container images grouped into a single arrival carousel.",
    )
    party_event_delta: PartyEventDelta | None = Field(
        default=None,
        description="Structured party membership and travel outcomes reconciled in Phase 5.",
    )
    revealed_secret_lore_ids: list[str] = Field(
        default_factory=list,
        description="Secret lore IDs newly disclosed in public narrative prose during this turn.",
    )
    claimed_props: list[PropClaim] = Field(
        default_factory=list,
        description="Room props picked up and transferred into Player or NPC inventory during this turn.",
    )
    major_event: MajorEventRecord | None = Field(
        default=None,
        description="Structured world-changing or location-changing Major Event logged during Phase 5.",
    )
    player_physical_stance: PhysicalStance | None = Field(
        default=None,
        description="Resolved player bodily stance at the end of this turn.",
    )
    player_physical_context: str | None = Field(
        default=None,
        description="Resolved player physical context at the end of this turn.",
    )
    previous_player_physical_stance: PhysicalStance | None = Field(
        default=None,
        description="Player bodily stance immediately before this turn.",
    )
    previous_player_physical_context: str | None = Field(
        default=None,
        description="Player physical context immediately before this turn.",
    )
    physical_state_reset_reasons: dict[str, PhysicalStateResetReason] = Field(
        default_factory=dict,
        description="Automatic smart staleness reset reasons keyed by 'user' or character_id.",
    )
    objective_transitions: dict[str, ObjectiveTransitionRecord] = Field(
        default_factory=dict,
        description="Per-character arc objective transition audit log keyed by character_id.",
    )


CharacterSpotlightRole = Literal["primary_speaker", "co_present"]


class Phase3RosterEntry(BaseModel):
    """Single character entry in the Phase 3 Multi-Cognition execution roster."""

    character_id: str
    character_name: str
    role: CharacterSpotlightRole


class Phase3ProgressEvent(BaseModel):
    """Real-time lifecycle event emitted over SSE during Phase 3 Multi-Cognition."""

    event: Literal[
        "phase3_start",
        "phase3_agent_start",
        "phase3_agent_complete",
        "phase3_agent_error",
        "phase3_complete",
    ]
    dispatch_mode: str | None = None
    roster: list[Phase3RosterEntry] | None = None
    character_id: str | None = None
    character_name: str | None = None
    role: CharacterSpotlightRole | None = None
    cognition: CognitionBlock | None = None
    cognitions: dict[str, CognitionBlock] | None = None
    character_names: dict[str, str] | None = None
    used_fallback: bool = False
    choice_compliance: ChoiceComplianceOutcome | None = None
    choice_compliance_note: str | None = None
    error: str | None = None


Phase3ProgressCallback = Callable[[Phase3ProgressEvent], Awaitable[None]]

Phase5AgentKind = Literal["world_clerk", "character"]
Phase4AgentKind = Phase5AgentKind


class Phase5RosterEntry(BaseModel):
    agent_key: str  # "clerk" for Global World Clerk, or character.id
    kind: Phase5AgentKind
    label: str      # "clerk" or character.name


Phase4RosterEntry = Phase5RosterEntry


class Phase5ProgressEvent(BaseModel):
    event: Literal[
        "phase5_start",
        "phase5_agent_start",
        "phase5_agent_complete",
        "phase5_agent_error",
        "phase5_arbitration_start",
        "phase4_start",
        "phase4_agent_start",
        "phase4_agent_complete",
        "phase4_agent_error",
        "phase4_arbitration_start",
    ]
    turn_id: str
    dispatch_mode: str | None = None
    roster: list[Phase5RosterEntry] | None = None
    agent_key: str | None = None
    kind: Phase5AgentKind | None = None
    label: str | None = None
    world_delta: WorldPostTurnDelta | None = None
    character_delta: CharacterAgentDelta | None = None
    contested_agent_keys: list[str] | None = None
    error: str | None = None


Phase4ProgressEvent = Phase5ProgressEvent
Phase5ProgressCallback = Callable[[Phase5ProgressEvent], Awaitable[None]]
Phase4ProgressCallback = Phase5ProgressCallback


class EpisodicChunkLLMOutput(BaseModel):
    """Structured LLM output for Phase 5 episodic compaction."""

    title: str = Field(
        default="",
        description="Short 3-6 word evocative title for the episode.",
    )
    synopsis_text: str = Field(
        default="",
        description="Strictly 1 compact sentence (15-25 words) capturing the core outcome of the episode for LOD synopsis.",
    )
    summary_text: str = Field(
        default="",
        description="Cohesive 2-4 sentence episodic summary paragraph focusing on objective storyline progression.",
    )
    keywords: list[str] = Field(
        default_factory=list,
        description="3-6 concrete entity or event keywords from this episode for lexical retrieval.",
    )

    @model_validator(mode="after")
    def _sanitize_fields(self) -> EpisodicChunkLLMOutput:
        self.title = " ".join(self.title.replace("\r", " ").replace("\n", " ").split()).strip()[:120]
        self.synopsis_text = " ".join(self.synopsis_text.replace("\r", " ").replace("\n", " ").split()).strip()
        self.summary_text = " ".join(self.summary_text.replace("\r", " ").replace("\n", " ").split()).strip()
        cleaned_kw: list[str] = []
        seen_kw: set[str] = set()
        for kw in self.keywords:
            if not isinstance(kw, str):
                continue
            c = " ".join(kw.replace("\r", " ").replace("\n", " ").split()).strip()
            if c and c.lower() not in seen_kw:
                seen_kw.add(c.lower())
                cleaned_kw.append(c)
        self.keywords = cleaned_kw[:8]
        return self


class EpisodicChunkRecord(BaseModel):
    """Compressed episodic summary for Zone 2 & semantic vector retrieval."""

    id: str
    campaign_id: str
    start_turn_depth: int
    end_turn_depth: int
    leaf_turn_id: str
    title: str = ""
    synopsis_text: str = ""
    summary_text: str
    keywords: list[str] = Field(default_factory=list)
    witness_character_ids: list[str] = Field(default_factory=list)
    salience_score: int = Field(default=5, ge=1, le=10)
    created_at: str


class TurnNodeRecord(BaseModel):
    """Single exchange node in the branching conversation tree."""

    id: str
    campaign_id: str
    parent_turn_id: str | None = None
    depth_index: int
    user_message: str
    actor_id: str
    raw_prose: str
    cognition: CognitionBlock
    cognitions: dict[str, CognitionBlock] = Field(
        default_factory=dict,
        description="Per-character Phase 3 CognitionBlocks keyed by character_id.",
    )
    cognition_character_names: dict[str, str] = Field(
        default_factory=dict,
        description="Display name lookup for characters in cognitions.",
    )
    pre_turn: PreTurnAnalysis
    post_turn: PostTurnStateDelta | None = None
    world_snapshot: WorldStateSnapshot
    character_state: CharacterStateSnapshot
    character_states: dict[str, CharacterStateSnapshot] = Field(default_factory=dict)
    whispers: list[CharacterWhisper] = Field(
        default_factory=list,
        description="Targeted whispers and directed perceptions associated with this turn.",
    )
    recalled_items: list[RecalledMemoryItem] = Field(default_factory=list)
    telemetry: TurnTelemetry | None = None
    routing: TurnRoutingDecision | None = None
    is_bookmarked: bool = False
    user_note: str | None = None
    created_at: str


class CampaignRecord(BaseModel):
    """A playable roleplay campaign linking a World, Character, and Turn Tree."""

    id: str
    name: str
    world_id: str
    character_id: str
    world_name: str | None = None
    character_name: str | None = None
    character_portrait_url: str | None = None
    persona_id: str | None = None
    persona_snapshot: PersonaRecord | None = None
    participant_character_ids: list[str] = Field(default_factory=list)
    active_leaf_turn_id: str | None = None
    prompt_preset_id: str | None = None
    world_settings: CampaignWorldSettings = Field(default_factory=CampaignWorldSettings)
    created_at: str


class CampaignStateBundle(BaseModel):
    """Full live state returned to the Frontend Studio & Inspector."""

    campaign: CampaignRecord
    active_branch_turns: list[TurnNodeRecord]
    all_turn_nodes: list[TurnNodeRecord]
    current_world_snapshot: WorldStateSnapshot
    current_character_state: CharacterStateSnapshot
    current_persona_turn_state: PersonaTurnStateSnapshot | None = None
    character_states: dict[str, CharacterStateSnapshot] = Field(default_factory=dict)
    character_records: dict[str, CharacterRecord] = Field(default_factory=dict)
    present_character_ids: list[str] = Field(default_factory=list)
    containers: list[LocationContainer] = Field(default_factory=list)
    active_location: LocationNode
    neighbor_locations: list[NeighborLocationView]
    visible_locations: list[LocationNode]
    visible_edges: list[LocationEdge] = Field(default_factory=list)
    world_lore_nodes: list[LoreNode] = Field(default_factory=list)
    episodic_chunks: list[EpisodicChunkRecord]
    all_episodic_chunks: list[EpisodicChunkRecord] = Field(default_factory=list)
    chapters: list[CampaignChapterRecord] = Field(default_factory=list)


class CampaignTurnDelta(BaseModel):
    """Slim incremental post-turn delta emitted by phase5_complete (omits O(N) turn arrays)."""

    campaign: CampaignRecord
    turn: TurnNodeRecord
    current_world_snapshot: WorldStateSnapshot
    current_character_state: CharacterStateSnapshot
    current_persona_turn_state: PersonaTurnStateSnapshot | None = None
    character_states: dict[str, CharacterStateSnapshot] = Field(default_factory=dict)
    character_records: dict[str, CharacterRecord] = Field(default_factory=dict)
    present_character_ids: list[str] = Field(default_factory=list)
    containers: list[LocationContainer] = Field(default_factory=list)
    active_location: LocationNode
    neighbor_locations: list[NeighborLocationView]
    visible_locations: list[LocationNode]
    visible_edges: list[LocationEdge] = Field(default_factory=list)
    world_lore_nodes: list[LoreNode] = Field(default_factory=list)
    episodic_chunks: list[EpisodicChunkRecord]
    all_episodic_chunks: list[EpisodicChunkRecord] = Field(default_factory=list)
    chapters: list[CampaignChapterRecord] = Field(default_factory=list)


class CampaignMapUpdatePayload(BaseModel):
    """Atomic turn-anchored spatial map update payload during an active campaign."""

    containers: list[LocationContainer] = Field(default_factory=list)
    locations: list[LocationNode] = Field(default_factory=list)
    edges: list[LocationEdge] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_map(self) -> "CampaignMapUpdatePayload":
        validate_container_hierarchy_integrity(
            world_id=None,
            containers=self.containers,
            locations=self.locations,
        )
        return self


class CampaignCharacterMemoriesUpdateRequest(BaseModel):
    """Payload to update campaign-scoped memory shards for a character."""

    memory_shards: list[MemoryShard] = Field(default_factory=list)


class TurnSubmitRequest(BaseModel):
    """Payload to execute a 4-phase roleplay turn (or swipe/branch from parent_turn_id)."""

    user_message: str = Field(default="")
    whispers: list[CharacterWhisper] = Field(
        default_factory=list,
        description="Targeted whispers and directed perceptions associated with this turn.",
    )
    parent_turn_id: str | None = Field(
        default=None,
        description=(
            "Parent turn ID to branch from. If omitted, uses campaign's active_leaf_turn_id. "
            "Pass an earlier turn ID to regenerate (swipe) or branch the timeline."
        ),
    )
    dice_mode: DiceMode = Field(
        default="auto",
        description="RNG mechanics mode: 'auto' (LLM decides if roll needed), 'forced' (guarantees a roll), 'disabled' (roll never performed).",
    )
    manual_dice_override: int | None = Field(
        default=None,
        ge=1,
        le=20,
        description="Optional manual d20 roll value (1-20), valid only when dice_mode is 'forced'.",
    )
    override_location_id: str | None = Field(
        default=None,
        description="Optional location ID override to force the scene location for this turn or swipe.",
    )
    narrative_mode: Literal[
        "standard",
        "describe",
        "advance",
        "complication",
        "custom",
    ] = Field(
        default="standard",
        description="Turn execution mode: 'standard' for NPC dialogue/actions, or narrator modes for objective world descriptions.",
    )
    narrator_directive: str | None = Field(
        default=None,
        description="Optional guidance for the narrator meta-actor (e.g. specific environmental focus, duration, or event).",
    )
    duration_minutes: int | None = Field(
        default=None,
        ge=1,
        le=MAX_TURN_ELAPSED_MINUTES_SANITY,
        description="Optional explicit minutes to advance the in-game clock when narrative_mode is 'advance'.",
    )
    character_choices: dict[str, CharacterChoiceSet] = Field(
        default_factory=dict,
        description="Optional director choices keyed by character_id to guide Phase 3 planning.",
    )
    party_action: PartyActionSpec | None = Field(
        default=None,
        description="Explicit party management action (/party slash command or Party Modal control).",
    )
    search_action: bool = Field(
        default=False,
        description="True when submitting a /search room inspection turn (forces DC 12 Perception/Investigation roll).",
    )
    search_focus: str | None = Field(
        default=None,
        max_length=240,
        description="Optional focus target supplied to /search (e.g., 'behind the counter').",
    )
    route_override_rule_id: str | None = Field(
        default=None,
        max_length=64,
        description="Optional explicit route override ('primary' or an enabled routing rule ID).",
    )
    release_sticky_route: bool = Field(
        default=False,
        description="When True, clears any inherited sticky routing cooldown before evaluating this turn.",
    )
    prose_guidance: str | None = Field(
        default=None,
        max_length=1000,
        description="Optional single-turn ephemeral guidance for Phase 4 prose generation.",
    )

    @field_validator("prose_guidance", mode="before")
    @classmethod
    def _normalize_prose_guidance(cls, v: Any) -> str | None:
        if v is None:
            return None
        cleaned = str(v).strip()
        return cleaned or None

    @field_validator("narrative_mode", mode="before")
    @classmethod
    def _coerce_legacy_narrative_mode(cls, v: Any) -> Any:
        if v == "perception":
            return "custom"
        return v

    @field_validator("user_message", mode="before")
    @classmethod
    def _coerce_user_message(cls, v: Any) -> str:
        if v is None:
            return ""
        return str(v)

    @model_validator(mode="after")
    def _reconcile_dice_mode_and_override(self) -> TurnSubmitRequest:
        if "dice_mode" not in self.model_fields_set and self.manual_dice_override is not None:
            self.dice_mode = "forced"
        if self.dice_mode != "forced":
            self.manual_dice_override = None
        if self.dice_mode == "disabled" and any(
            cs.has_gates for cs in self.character_choices.values()
        ):
            self.dice_mode = "auto"
        return self
