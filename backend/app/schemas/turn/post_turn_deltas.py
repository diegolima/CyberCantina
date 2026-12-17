"""Character post-turn deltas, arbitration rulings, and consolidated state deltas."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.affective import (
    AgencyLevel,
    CopingLevel,
    FeelingTone,
    IntensityLevel,
    MAX_TURN_ELAPSED_MINUTES_SANITY,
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
from app.schemas.character import CharacterObjective
from app.schemas.json_schema import require_schema_properties
from app.schemas.party import PartyEventDelta
from app.schemas.physical import (
    PhysicalStance,
    PhysicalStateResetReason,
    normalize_physical_stance,
    sanitize_physical_context,
)
from app.schemas.turn.post_turn_world import (
    DroppedItemPropRecord,
    ExtractedCharacterMemory,
    ImprovisedLinkSpec,
    ImprovisedLocationSpec,
    MajorEventRecord,
    ResolvedItemTransfer,
    ResolvedSpatialAccessMutation,
)
from app.schemas.turn.pre_turn import (
    FirstVisitDescriptionCard,
    FirstVisitMediaItem,
    PropClaim,
)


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
        json_schema_extra=require_schema_properties(
            exclude=("valence_delta", "arousal_delta", "remote_comms_recap")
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
        description="Items dropped, handed over to someone else, or stripped off and left behind.",
    )
    items_consumed: list[str] = Field(
        default_factory=list,
        description="Items eaten, drunk, burned, expended, or destroyed by this character this turn (do NOT spawn room props).",
    )
    location_transition: CharacterLocationTransition = Field(
        default="stay_here",
        description=(
            "'stay_here' if staying in the starting room (including bystanders), 'follow_player' if explicitly "
            "moving together with, leading, guiding, or escorting the player to the new active scene location in prose, "
            "or 'move_to_neighbor' if departing independently to an adjacent exit."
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
    remote_comms_recap: str | None = Field(
        default=None,
        description=(
            "For remote_comms turns only: 1-2 sentence anti-leak recap of ONLY what this character heard and "
            "replied over comms (never referencing physical actions in the player's room)."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _salvage_misplaced_physical_fields_from_stance_updates(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        raw_stances = data.get("stance_updates")
        if not isinstance(raw_stances, dict):
            return data
        if not any(
            str(k).strip().lower() in ("physical_stance", "physical_context")
            for k in raw_stances
        ):
            return data
        updated = dict(data)
        cleaned_stances: dict[str, Any] = {}
        for raw_key, raw_val in raw_stances.items():
            key_low = str(raw_key).strip().lower()
            if key_low == "physical_stance":
                existing_stance = str(updated.get("physical_stance") or "").strip().lower()
                salvaged_stance = str(raw_val).strip(" \t\r\n.,;:") if raw_val is not None else ""
                if (
                    (not existing_stance or existing_stance == "unspecified")
                    and salvaged_stance
                ):
                    updated["physical_stance"] = salvaged_stance
                continue
            if key_low == "physical_context":
                existing_ctx = str(updated.get("physical_context") or "").strip()
                if not existing_ctx and raw_val is not None and str(raw_val).strip():
                    updated["physical_context"] = raw_val
                continue
            cleaned_stances[raw_key] = raw_val
        updated["stance_updates"] = cleaned_stances
        return updated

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
            if any(
                kw in low
                for kw in ("follow", "with_player", "accompan", "lead", "guid", "escort", "together")
            ):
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

    @field_validator("remote_comms_recap", mode="before")
    @classmethod
    def _sanitize_remote_comms_recap(cls, v: Any) -> str | None:
        if v is None:
            return None
        cleaned = " ".join(str(v).replace("\r", " ").replace("\n", " ").split()).strip()
        return cleaned[:600] if cleaned else None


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

    model_config = ConfigDict(json_schema_extra=require_schema_properties())

    decisions: list[DisputedItemDecision] = Field(default_factory=list)


class FastTravelSummary(BaseModel):
    """Deterministic metadata for a fast-track exit movement turn (`__fast_travel__`)."""

    from_location_id: str
    from_location_name: str
    to_location_id: str
    to_location_name: str
    edge_id: str
    direction_label: str
    compass_direction: str | None = None
    elapsed_minutes: int = Field(ge=1, le=MAX_TURN_ELAPSED_MINUTES_SANITY)
    prev_world_timestamp: str
    new_world_timestamp: str
    access_status: Literal[
        "open",
        "branch_unlocked",
        "accessible_item",
        "accessible_clearance",
        "accessible_escort",
    ] = "open"
    via_item_name: str | None = None
    companion_ids: list[str] = Field(default_factory=list)
    companion_names: list[str] = Field(default_factory=list)
    missed_appointment_notes: list[str] = Field(default_factory=list)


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
    entered_location_name: str | None = Field(
        default=None,
        description="Prose destination name reported by the Step 1 World Clerk before spatial resolution, or null.",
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
    item_transfers: list[ResolvedItemTransfer] = Field(
        default_factory=list,
        description="Validated held-item transfers between player, co-present NPCs, and room drops resolved in Phase 5.",
    )
    dropped_item_props: list[DroppedItemPropRecord] = Field(
        default_factory=list,
        description="Visible room props spawned from holder drops or unclaimed NPC item removals in Phase 5.",
    )
    player_items_equipped: list[str] = Field(
        default_factory=list,
        description="Item names newly equipped/worn by the player POV this turn.",
    )
    player_items_unequipped: list[str] = Field(
        default_factory=list,
        description="Item names stowed/unequipped by the player POV this turn.",
    )
    player_items_obtained: list[str] = Field(
        default_factory=list,
        description="Item names newly obtained/received by the player POV this turn.",
    )
    player_items_removed: list[str] = Field(
        default_factory=list,
        description="Item names dropped or handed away by the player POV this turn.",
    )
    player_items_consumed: list[str] = Field(
        default_factory=list,
        description="Item names consumed or destroyed by the player POV this turn.",
    )
    spatial_access_changes: list[ResolvedSpatialAccessMutation] = Field(
        default_factory=list,
        description="Validated spatial access, lock override, clearance, and item-key bindings applied in Phase 5.",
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
    remote_comms_recaps: dict[str, str] = Field(
        default_factory=dict,
        description="Per-character 1-2 sentence remote comms recaps keyed by character_id for anti-leak cross-turn memory.",
    )
    fast_travel: FastTravelSummary | None = Field(
        default=None,
        description="Structured transit metadata when this turn was executed via zero-LLM fast-track exit movement.",
    )


_REMOTE_AGENT_EXCLUDED_FIELDS: tuple[str, ...] = (
    "valence_delta",
    "arousal_delta",
    "items_equipped",
    "items_unequipped",
    "items_obtained",
    "items_removed",
    "items_consumed",
    "location_transition",
    "target_location_id",
    "persona_secrets_disclosed_to",
    "physical_stance",
    "physical_context",
)


_LOCAL_AGENT_INVENTORY_FIELDS: tuple[str, ...] = (
    "items_equipped",
    "items_unequipped",
    "items_obtained",
    "items_removed",
    "items_consumed",
)


def build_local_character_agent_json_schema() -> dict[str, Any]:
    """Return CharacterAgentDelta JSON Schema without inventory fields (owned by Inventory Clerk)."""
    schema = CharacterAgentDelta.model_json_schema()
    props = schema.get("properties")
    if isinstance(props, dict):
        for key in _LOCAL_AGENT_INVENTORY_FIELDS:
            props.pop(key, None)
        schema["required"] = list(props.keys())
    return schema


def build_remote_character_agent_json_schema() -> dict[str, Any]:
    """Return CharacterAgentDelta JSON Schema scoped strictly to remote_comms updates."""
    schema = CharacterAgentDelta.model_json_schema()
    props = schema.get("properties")
    if isinstance(props, dict):
        for key in _REMOTE_AGENT_EXCLUDED_FIELDS:
            props.pop(key, None)
        schema["required"] = list(props.keys())
    return schema
