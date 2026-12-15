"""Pre-turn analysis, whispers, dice/choice specs, and snapshot preamble schemas."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.affective import MAX_TURN_ELAPSED_MINUTES_SANITY
from app.schemas.character import CanonicalOutcomeTier
from app.schemas.json_schema import require_schema_keys, require_schema_properties
from app.schemas.party import PartyActionSpec, PartyRecord
from app.schemas.spatial_links import coerce_edge_block_overrides
from app.schemas.prose_diagnostics import (
    AppliedProseHintRecord,
    ProseAutoSensitivity,
    ProseAutoSnoozeRecord,
)
from app.schemas.routing import CampaignRoutingMode, RuleClassificationScore
from app.schemas.world import LocationProp


class MentionTargetScope(StrEnum):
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

    model_config = ConfigDict(json_schema_extra=require_schema_properties())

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
    "touches_schedule",
    "threshold_target_location_id",
)


class PreTurnLLMOutput(BaseModel):
    """Grammar-safe Phase 1 output produced by the Auxiliary Pre-Processor LLM."""

    model_config = ConfigDict(
        json_schema_extra=require_schema_keys(_PRE_TURN_LLM_REQUIRED_KEYS)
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
    touches_schedule: bool = Field(
        default=False,
        description="True ONLY if the user's message asks about, references, or negotiates a character's daily routine, schedule, availability, plans, appointments, meeting times, or where they will be later/tomorrow.",
    )
    threshold_target_location_id: str | None = Field(
        default=None,
        description=(
            "Exact destination location_id from Threshold Contact Candidates if the player knocked, "
            "buzzed, or called through an adjacent locked door this turn; null otherwise."
        ),
    )


class PreTurnWithRoutingLLMOutput(PreTurnLLMOutput):
    """Phase 1 structured output subclass used ONLY when situational routing piggybacks on Phase 1."""

    model_config = ConfigDict(
        json_schema_extra=require_schema_keys(
            (*_PRE_TURN_LLM_REQUIRED_KEYS, "routing_scores")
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
    phase1_selected_bundled_ids: list[str] = Field(
        default_factory=list,
        description="Raw world_bundled character IDs explicitly selected by Phase 1 before speaker fallback padding.",
    )
    prose_guidance: str | None = Field(
        default=None,
        description="Ephemeral single-turn Phase 4 prose guidance stripped from user_message (never persisted into LLM context).",
    )
    applied_prose_hints: list[AppliedProseHintRecord] = Field(
        default_factory=list,
        description="Structured attribution metadata for diagnostic prose hints applied on this turn.",
    )
    locked_elapsed_minutes: int | None = Field(
        default=None,
        ge=1,
        le=MAX_TURN_ELAPSED_MINUTES_SANITY,
        description="Deterministic elapsed minutes locked before Phase 4 (e.g. explicit /wait duration or target time).",
    )
    remote_comms_character_ids: list[str] = Field(
        default_factory=list,
        description="Capped ordered IDs of off-site characters targeted via remote @Character: comms on this turn.",
    )
    remote_comms_overflow_names: list[str] = Field(
        default_factory=list,
        description="Display names of extra off-site @Character: targets skipped due to the per-turn remote comms cap.",
    )
    threshold_contact_mode: Literal["none", "knock", "mention", "waiting_visitor_reply"] = Field(
        default="none",
        description="How threshold door contact was initiated on this turn.",
    )
    threshold_target_character_ids: list[str] = Field(
        default_factory=list,
        description="Capped ordered IDs of adjacent/waiting characters engaged via threshold cognition this turn.",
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
            remote_ids = set(self.remote_comms_character_ids or ())
            room_rolls = {
                cid: r for cid, r in self.character_rolls.items() if cid not in remote_ids
            }
            if self.active_speaker_id and self.active_speaker_id in room_rolls:
                self.resolved_roll = room_rolls[self.active_speaker_id]
            elif room_rolls:
                self.resolved_roll = next(iter(room_rolls.values()))
        elif not self.character_rolls and self.active_speaker_id != "__solo__" and not self.is_search_action:
            self.resolved_roll = None
        return self

    def room_mechanics_rolls(self) -> list[DiceRollResult]:
        """Return rolls resolved for the physical room, excluding off-site remote_comms rolls.

        Mirrors the legacy ``character_rolls`` -> ``resolved_roll`` fallback for turns without
        remote targets, while keeping a solo player's own roll when only remote rolls exist.
        """
        remote_ids = set(self.remote_comms_character_ids or ())
        rolls = [r for cid, r in self.character_rolls.items() if cid not in remote_ids]
        if rolls:
            return rolls
        rr = self.resolved_roll
        if rr is not None and rr.character_id not in remote_ids:
            return [rr]
        return []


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
    edge_block_overrides: dict[str, bool] = Field(
        default_factory=dict,
        description="Branch-scoped directed edge block overrides keyed by 'from_id->to_id' -> bool.",
    )
    revealed_prop_ids: list[str] = Field(default_factory=list)
    claimed_prop_ids: list[str] = Field(default_factory=list)
    spawned_props: list[SpawnedLocationProp] = Field(default_factory=list)
    location_search_last_turn_depth: dict[str, int] = Field(default_factory=dict)
    auto_spawned_prop_location_ids: list[str] = Field(default_factory=list)
    parties: list[PartyRecord] = Field(default_factory=list)
    met_character_ids: list[str] = Field(
        default_factory=list,
        description="Character IDs physically co-located with the player on at least one turn in this branch.",
    )

    @field_validator("edge_block_overrides", mode="before")
    @classmethod
    def _coerce_edge_block_overrides(cls, v: Any) -> dict[str, bool]:
        return coerce_edge_block_overrides(v)


NarrativeVoice = Literal["first_person", "storyteller"]


class CampaignWorldSettings(BaseModel):
    """Per-campaign world behavior settings copied from base world defaults."""

    describe_on_first_visit: bool = True
    unlock_lore: bool = False
    auto_spawn_props_on_search_crit: bool = False
    auto_extract_party_routines: bool = False
    auto_extract_appointments: bool = False
    remote_comms_enabled: bool = True
    remote_comms_medium: str = Field(default="", max_length=60)
    narrative_voice: NarrativeVoice = "first_person"

    @field_validator("remote_comms_medium", mode="before")
    @classmethod
    def _normalize_remote_comms_medium(cls, v: Any) -> str:
        if v is None:
            return ""
        cleaned = str(v).translate({ord(ch): " " for ch in "\r\n<>\"`"})
        return " ".join(cleaned.split()).strip()[:60]
    routing_mode: CampaignRoutingMode = "auto"
    pinned_routing_rule_id: str | None = None
    prose_auto_guidance_enabled: bool = False
    prose_auto_sensitivity: ProseAutoSensitivity = "balanced"
    prose_auto_snoozes: list[ProseAutoSnoozeRecord] = Field(
        default_factory=list,
        max_length=30,
    )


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
