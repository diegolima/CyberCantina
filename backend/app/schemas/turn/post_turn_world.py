"""Post-turn improvised topology, extracted memories, and world delta schemas."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.affective import MAX_TURN_ELAPSED_MINUTES_SANITY
from app.schemas.json_schema import require_schema_properties
from app.schemas.persona import PersonaItemInstance
from app.schemas.physical import (
    PhysicalStance,
    normalize_physical_stance,
    sanitize_physical_context,
)
from app.schemas.turn.pre_turn import PropClaim
from app.schemas.world import (
    CompassDirection,
    DEFAULT_EDGE_SPEED_MODIFIER,
    DEFAULT_EXTERIOR_DISTANCE_METERS,
    DEFAULT_INTERIOR_DISTANCE_METERS,
    EdgeDistanceMode,
    MAX_EDGE_DISTANCE_METERS,
    MAX_EDGE_SPEED_MODIFIER,
    MAX_EDGE_TRAVEL_MODE_LENGTH,
    MIN_EDGE_SPEED_MODIFIER,
    normalize_compass_direction,
    normalize_edge_distance_mode,
    normalize_edge_is_vertical,
    normalize_edge_speed_modifier,
    normalize_edge_travel_mode,
    resolve_legacy_edge_distance_meters,
    resolve_legacy_edge_flags,
    strip_legacy_major_event_date_prefix,
)


_LEAKED_LOCATION_ID_SUFFIX_RE = re.compile(
    r"(?:\(\s*id\s*=\s*(?:'[a-zA-Z0-9_-]{1,64}'|\"[a-zA-Z0-9_-]{1,64}\"|[a-zA-Z0-9_-]{1,64})\s*\)"
    r"|\[\s*id\s*=\s*(?:'[a-zA-Z0-9_-]{1,64}'|\"[a-zA-Z0-9_-]{1,64}\"|[a-zA-Z0-9_-]{1,64})\s*\])$",
    re.IGNORECASE,
)


def strip_leaked_location_id_suffix(name: str) -> str:
    """Strip trailing leaked `(id='...')` / `[id=...]` annotations from a location name."""
    cleaned = " ".join(str(name or "").strip().split())
    while cleaned:
        stripped = _LEAKED_LOCATION_ID_SUFFIX_RE.sub("", cleaned).strip()
        if stripped == cleaned:
            break
        cleaned = stripped
    return cleaned


class ImprovisedLocationSpec(BaseModel):
    """New location node dynamically created when characters explore an unmapped room/area."""

    model_config = ConfigDict(json_schema_extra=require_schema_properties())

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

    @field_validator("name", mode="before")
    @classmethod
    def _sanitize_location_name(cls, v: Any) -> str:
        cleaned = strip_leaked_location_id_suffix("" if v is None else str(v))
        return cleaned or "Uncharted Annex"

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
        json_schema_extra=require_schema_properties(exclude=("clamped_from_meters",))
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

    model_config = ConfigDict(json_schema_extra=require_schema_properties())

    scope: Literal["world", "location"] = Field(
        description=(
            "'world' for permanent realm/region/faction-wide historical events; "
            "'location' for permanent physical or regime changes to the current location."
        )
    )
    evocative_title: str = Field(
        min_length=1,
        max_length=80,
        description=(
            "Crisp 3-7 word evocative chronicle headline naming at least one concrete person, "
            "faction, artifact, or place, with NO date prefix and NO trailing period "
            "(e.g. 'Fall of Spire Gate', 'Assassination of Archon Vane')."
        ),
    )

    @field_validator("evocative_title", mode="before")
    @classmethod
    def _sanitize_evocative_title(cls, v: Any) -> str:
        cleaned = " ".join(str(v or "").split()).strip()
        _, stripped = strip_legacy_major_event_date_prefix(cleaned)
        stripped = stripped.rstrip(". ").strip()[:80]
        return stripped or "Major World Event"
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


class ItemTransferSpec(BaseModel):
    """Explicit tracked-item handover or room-drop proposal emitted by Phase 5 World Clerk."""

    model_config = ConfigDict(json_schema_extra=require_schema_properties())

    item_id: str = Field(
        ...,
        min_length=1,
        description="Exact ID of a non-permanent tracked item listed under Transferable Held Items.",
    )
    from_holder_id: str = Field(
        ...,
        min_length=1,
        description="Exact donor ID: 'player' or a co-present character_id currently holding the item.",
    )
    to_holder_id: str = Field(
        ...,
        min_length=1,
        description=(
            "Exact recipient ID: 'player', a co-present character_id, or 'location' when setting down/dropping "
            "the item into the active room."
        ),
    )


class ResolvedItemTransfer(BaseModel):
    """Validated post-turn item transfer or room drop persisted for Clerk audit & UI display."""

    item_id: str
    item_name: str
    from_holder_id: str
    from_holder_name: str
    to_holder_id: str
    to_holder_name: str
    spawned_prop_id: str | None = None


class DroppedItemPropRecord(BaseModel):
    """Visible room prop spawned from a tracked holder drop or unclaimed NPC removal."""

    prop_id: str
    item_id: str
    item_name: str
    from_character_id: str
    from_character_name: str
    location_id: str
    location_name: str


class PlayerInventoryDelta(BaseModel):
    """Structured turn-scoped item delta for delta-based live-merge POV persistence."""

    added_items: list[PersonaItemInstance] = Field(default_factory=list)
    removed_item_ids: set[str] = Field(default_factory=set)
    equipped_item_ids: set[str] = Field(default_factory=set)
    unequipped_item_ids: set[str] = Field(default_factory=set)
    acquired_equipped_items: list[PersonaItemInstance] = Field(default_factory=list)


InventoryOpKind = Literal[
    "transfer",
    "claim_prop",
    "drop",
    "equip",
    "unequip",
    "consume",
    "acquire_new",
]


class InventoryOperationSpec(BaseModel):
    """Single atomic inventory operation emitted by the Step-2 Inventory Clerk."""

    model_config = ConfigDict(json_schema_extra=require_schema_properties())

    op: InventoryOpKind = Field(
        description=(
            "Operation kind: 'transfer', 'claim_prop', 'drop', 'equip', 'unequip', 'consume', or 'acquire_new'."
        )
    )
    holder_id: str | None = Field(
        default=None,
        description="Actor ID ('player' or co-present character_id) for claim_prop/drop/equip/unequip/consume/acquire_new; null for transfer.",
    )
    from_holder_id: str | None = Field(
        default=None,
        description="Donor ID ('player' or co-present character_id) for transfer; null otherwise.",
    )
    to_holder_id: str | None = Field(
        default=None,
        description="Recipient ID ('player' or co-present character_id) for transfer; null otherwise.",
    )
    item_id: str | None = Field(
        default=None,
        description="Exact held item_id for transfer/drop/equip/unequip/consume; null for claim_prop/acquire_new.",
    )
    prop_id: str | None = Field(
        default=None,
        description="Exact unclaimed room prop_id for claim_prop; null otherwise.",
    )
    name: str | None = Field(
        default=None,
        description="Short clean object name ONLY for acquire_new; null otherwise.",
    )
    bucket: Literal["inventory", "equipped"] = Field(
        default="inventory",
        description="Target bucket ('inventory' or 'equipped') for acquire_new and claim_prop.",
    )
    note: str = Field(
        default="",
        description="Optional brief 1-sentence item note ONLY for acquire_new; empty string otherwise.",
    )
    unwilling: bool = Field(
        default=False,
        description="True ONLY on transfer when an item was forcibly seized or snatched against the donor's will.",
    )
    distinct: bool = Field(
        default=False,
        description="Set true ONLY on retry confirmation when acquire_new is genuinely distinct from a similarly named scene item.",
    )


class InventoryClerkDelta(BaseModel):
    """Structured output produced by the conditional Step-2 Inventory Clerk."""

    model_config = ConfigDict(json_schema_extra=require_schema_properties())

    operations: list[InventoryOperationSpec] = Field(
        default_factory=list,
        description="Ordered list of atomic inventory mutations that actually occurred in prose this turn; [] if none.",
    )


SpatialAccessMutationKind = Literal[
    "world_unblocked",
    "world_relocked",
    "actor_access_granted",
    "actor_access_revoked",
    "bind_item_key",
]


class SpatialAccessMutationSpec(BaseModel):
    """Structured spatial access or key-binding mutation emitted by the World Clerk."""

    model_config = ConfigDict(json_schema_extra=require_schema_properties())

    kind: SpatialAccessMutationKind = Field(
        description=(
            "Mutation type: 'world_unblocked', 'world_relocked', "
            "'actor_access_granted', 'actor_access_revoked', or 'bind_item_key'."
        )
    )
    from_location_id: str = Field(description="Origin location ID of the link.")
    to_location_id: str = Field(description="Destination location ID of the link.")
    bidirectional: bool = Field(
        default=True,
        description="Whether this unlock, clearance, or key binding applies in both directions.",
    )
    actor_id: str | None = Field(
        default=None,
        description="Target 'player' or co-present character_id for actor_access_*, or holder hint for bind_item_key.",
    )
    item_id: str | None = Field(
        default=None,
        description="Exact tracked held item_id for kind == 'bind_item_key'; null otherwise.",
    )
    reason: str = Field(
        default="",
        description="Brief 1-line summary of the lock, clearance, or key-binding change.",
    )


class ResolvedSpatialAccessMutation(BaseModel):
    """Validated audit record stored on PostTurnStateDelta for a spatial access change."""

    kind: SpatialAccessMutationKind
    from_location_id: str
    to_location_id: str
    bidirectional: bool = True
    actor_id: str | None = None
    item_id: str | None = None
    item_name: str | None = None
    reason: str = ""


class WorldPostTurnDelta(BaseModel):
    """Global world-state output produced by the Post-Turn World Clerk (clock, space, flags, macro events)."""

    model_config = ConfigDict(json_schema_extra=require_schema_properties())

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
        description=(
            "Exact name of the room or bounded location the active scene actually entered or arrived at "
            "the threshold of by the end of this turn (e.g. 'Student Council Office (Room 14C)' or "
            "'The Great Hall'), or null if staying in the current location or only discussing a place."
        ),
    )
    transition_type: Literal["stay", "move_existing", "improvise_new", "connect_existing"] = "stay"
    target_location_id: str | None = None
    improvised_location: ImprovisedLocationSpec | None = None
    improvised_link: ImprovisedLinkSpec | None = None
    accompanying_character_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Exact IDs from Present Characters/Persona of co-present NPCs who physically moved together with, "
            "led, guided, or escorted the player into the new destination when transition_type != 'stay'. "
            "Empty list when staying in place, traveling alone, or leaving bystanders behind; never include 'user'."
        ),
    )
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
    item_transfers: list[ItemTransferSpec] = Field(
        default_factory=list,
        description=(
            "Legacy/offline tracked-item transfers between 'player' and co-present NPCs, or drops to 'location'. "
            "Empty list if no held item changed custody."
        ),
    )
    items_changed: bool = Field(
        default=False,
        description=(
            "True if ANY held item, worn/equipped gear, or visible room object changed custody, was picked up, "
            "dropped, put on/drawn, stowed/taken off, consumed/destroyed, or newly acquired by the player or a "
            "co-present character in the narrative prose this turn; false on pure-dialogue or unchanged turns."
        ),
    )
    spatial_access_mutations: list[SpatialAccessMutationSpec] = Field(
        default_factory=list,
        description=(
            "Emit ONLY when this turn unlocked/relocked a blocked exit, proved a held key opens a link, "
            "or granted/revoked standing clearance/permission to 'player' or a co-present character. "
            "Empty list on routine turns or one-time bypasses."
        ),
    )
    admit_waiting_character_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Exact character IDs of waiting_at_threshold visitors outside the player's locked room whom "
            "the player explicitly invited/let inside this turn without leaving the door unlocked. Empty list otherwise."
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

    @field_validator("entered_location_name", mode="before")
    @classmethod
    def _sanitize_entered_location_name(cls, v: Any) -> str | None:
        if v is None:
            return None
        cleaned = strip_leaked_location_id_suffix(str(v))
        if not cleaned or cleaned.lower() in ("none", "null", "n/a"):
            return None
        return cleaned[:160]

    @field_validator("accompanying_character_ids", "admit_waiting_character_ids", mode="before")
    @classmethod
    def _coerce_accompanying_character_ids(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            raw_items: list[Any] = v.split(",")
        elif isinstance(v, (list, tuple, set)):
            raw_items = list(v)
        else:
            return []
        cleaned: list[str] = []
        for item in raw_items:
            if item is None:
                continue
            tok = str(item).strip().strip("'\"")
            if not tok or tok.lower() in ("none", "null", "n/a"):
                continue
            if tok not in cleaned:
                cleaned.append(tok)
        return cleaned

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


class LocationDisambiguationResult(BaseModel):
    """Structured output for Step 2B disambiguation when prose destination differs from selected exit."""

    model_config = ConfigDict(json_schema_extra=require_schema_properties())

    reason: str = Field(
        default="",
        description="Brief 1-sentence justification comparing the prose destination against the candidate existing location before deciding.",
    )
    decision: Literal["improvise_new", "confirm_existing"] = Field(
        description=(
            "'improvise_new' if the prose entered a distinct unmapped room/area; "
            "'confirm_existing' ONLY if the prose destination is genuinely the same room/area under an alias or nickname."
        ),
    )
    improvised_location: ImprovisedLocationSpec | None = Field(
        default=None,
        description=(
            "Required full location specification when decision == 'improvise_new'; "
            "null when decision == 'confirm_existing'."
        ),
    )


def build_primary_world_clerk_json_schema() -> dict[str, Any]:
    """Return WorldPostTurnDelta JSON Schema without Step-2 improvised_location or item lists."""
    schema = WorldPostTurnDelta.model_json_schema()
    excluded = ("improvised_location", "item_transfers", "claimed_props")
    props = schema.get("properties")
    if isinstance(props, dict):
        for key in excluded:
            props.pop(key, None)
    req = schema.get("required")
    if isinstance(req, list):
        schema["required"] = [k for k in req if k not in excluded]
    defs = schema.get("$defs")
    if isinstance(defs, dict):
        for def_name in ("ImprovisedLocationSpec", "ItemTransferSpec", "PropClaim"):
            defs.pop(def_name, None)
        if not defs:
            schema.pop("$defs", None)
    return schema
