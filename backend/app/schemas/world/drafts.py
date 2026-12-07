"""World wizard seed, LLM output, and topology draft schemas."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.world.lore_timestamps import (
    MAX_LORE_EVENT_TIMESTAMP_LENGTH,
    normalize_lore_event_timestamp,
)
from app.schemas.world.edges_and_directions import (
    CompassDirection,
    DEFAULT_EDGE_SPEED_MODIFIER,
    DEFAULT_FALLBACK_DISTANCE_METERS,
    EdgeDistanceMode,
    LocationLoreCategory,
    MAX_EDGE_DISTANCE_METERS,
    MAX_EDGE_SPEED_MODIFIER,
    MAX_EDGE_TRAVEL_MODE_LENGTH,
    MIN_EDGE_SPEED_MODIFIER,
    WorldLoreCategory,
    normalize_and_validate_entity_tags,
    normalize_lore_category,
    resolve_legacy_edge_distance_meters,
    resolve_legacy_edge_flags,
)
from app.schemas.world.entities import (
    GhostCoord,
    LocationProp,
    WorldGlobalRules,
    coerce_ghost_coords_map,
)


class BaseLoreNodeInput(BaseModel):
    """Shared strict validation base for any user-submitted or persisted lore input."""

    id: str | None = None
    title: str = Field(..., min_length=1, max_length=120)
    content: str = Field(..., min_length=1, max_length=2000)
    entity_tags: list[str] = Field(
        ...,
        min_length=1,
        max_length=20,
        description="Keywords/names that link this lore node to mentions in dialogue (at least 1 required).",
    )
    event_timestamp: str | None = Field(default=None, max_length=MAX_LORE_EVENT_TIMESTAMP_LENGTH)
    is_major_event: bool = False

    @field_validator("event_timestamp", mode="before")
    @classmethod
    def _validate_event_timestamp(cls, v: Any) -> str | None:
        return normalize_lore_event_timestamp(v)

    @field_validator("title", "content", mode="before")
    @classmethod
    def _validate_non_empty_text(cls, v: Any) -> str:
        if not isinstance(v, str) or not v.strip():
            raise ValueError("Lore title and content cannot be empty.")
        return v.strip()

    @field_validator("entity_tags", mode="before")
    @classmethod
    def _validate_entity_tags(cls, v: Any) -> list[str]:
        return normalize_and_validate_entity_tags(v, strict=True)


class WorldLoreNodeDraft(BaseLoreNodeInput):
    """Strict world-level macro lore entry (history, culture, faction, figure, rumor, threat, artifact)."""

    category: WorldLoreCategory

    @field_validator("category", mode="before")
    @classmethod
    def _validate_world_category(cls, v: Any) -> str:
        return normalize_lore_category(v, allow_secret=False, allow_artifact=True, strict=True)

    @model_validator(mode="after")
    def _enforce_history_invariants(self) -> "WorldLoreNodeDraft":
        if self.category != "history":
            self.event_timestamp = None
            self.is_major_event = False
        return self


LoreNodeDraft = WorldLoreNodeDraft


class LocationLoreNodeDraft(BaseLoreNodeInput):
    """Strict location-level lore entry (history, culture, faction, rumor, secret)."""

    category: LocationLoreCategory

    @field_validator("category", mode="before")
    @classmethod
    def _validate_location_category(cls, v: Any) -> str:
        return normalize_lore_category(v, allow_secret=True, allow_artifact=False, strict=True)

    @model_validator(mode="after")
    def _enforce_history_invariants(self) -> "LocationLoreNodeDraft":
        if self.category != "history":
            self.event_timestamp = None
            self.is_major_event = False
        return self


class WizardLoreNodeLLMOutput(BaseModel):
    """Lenient LLM-ingestion schema for World Wizard generation; salvages legacy categories & missing tags."""

    title: str = Field(default="")
    category: str = Field(
        default="faction",
        description="One of: history, culture, faction, figure, rumor, threat, artifact.",
    )
    content: str = Field(default="", description="Concise 2-4 sentence macro world lore entry.")
    entity_tags: list[str] = Field(
        default_factory=list,
        description="At least 1-5 trigger keywords linking this lore entry to dialogue mentions.",
    )

    @model_validator(mode="before")
    @classmethod
    def _remap_llm_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Remap name/topic/header -> title
            if not data.get("title") and data.get("name"):
                data["title"] = data["name"]
            elif not data.get("title") and data.get("topic"):
                data["title"] = data["topic"]
            elif not data.get("title") and data.get("header"):
                data["title"] = data["header"]

            # Remap description/text/body/summary/lore -> content
            if not data.get("content"):
                data["content"] = (
                    data.get("description")
                    or data.get("text")
                    or data.get("body")
                    or data.get("summary")
                    or data.get("lore")
                    or ""
                )
        return data

    def to_strict_draft(self) -> WorldLoreNodeDraft:
        clean_title = (self.title or "").strip()[:120]
        clean_cat = normalize_lore_category(self.category, allow_secret=False, strict=False)
        clean_tags = normalize_and_validate_entity_tags(
            self.entity_tags,
            strict=False,
            fallback_title=clean_title or f"{clean_cat.capitalize()} Lore",
            fallback_content=(self.content or "").strip()[:2000],
        )
        if not clean_title or clean_title.lower() == "world lore":
            if clean_tags:
                clean_title = f"{clean_cat.capitalize()}: {', '.join(t.capitalize() for t in clean_tags[:2])}"
            else:
                clean_title = f"{clean_cat.capitalize()} Lore"

        clean_content = (self.content or "").strip()[:2000]
        if not clean_content or clean_content.lower() == "world lore":
            tag_summary = f" relating to {', '.join(clean_tags)}" if clean_tags else ""
            clean_content = f"Key {clean_cat} lore shaping regional history and events{tag_summary}."

        return WorldLoreNodeDraft(
            title=clean_title,
            category=clean_cat,  # type: ignore[arg-type]
            content=clean_content,
            entity_tags=clean_tags,
        )


class WizardLocationNodeLLMOutput(BaseModel):
    """LLM-facing draft location node without lore_nodes so location lore is never autogenerated."""

    key: str = Field(description="Slug identifier used to wire edges during creation, e.g. 'main_bar'.")
    name: str = Field(description="Display name of the location, e.g. 'The Neon Rust Main Floor'.")
    summary: str = Field(
        description="1-sentence purpose/hook injected when this location is an adjacent exit."
    )
    description: str = Field(
        description="3-5 sentences of rich sensory detail injected when characters are inside this location."
    )
    environmental_tags: list[str] = Field(
        default_factory=list,
        description="Ambient features, interactive props, lighting, or hazards.",
    )
    is_starting_location: bool = Field(default=False)
    is_character_starting_location: bool = Field(
        default=False,
        description="Whether characters may start at this location (mutually exclusive with is_starting_location).",
    )
    is_hub: bool = Field(default=False)
    starting_message: str = Field(
        default="",
        description="Atmospheric Turn 0 opening scene prose if this room serves as campaign entry.",
    )

    @model_validator(mode="after")
    def _enforce_starting_exclusivity(self) -> "WizardLocationNodeLLMOutput":
        if self.is_starting_location:
            self.is_character_starting_location = False
        return self

    def to_location_draft(self) -> "LocationNodeDraft":
        return LocationNodeDraft(
            key=self.key,
            name=self.name,
            summary=self.summary,
            description=self.description,
            environmental_tags=list(self.environmental_tags),
            is_starting_location=self.is_starting_location,
            is_character_starting_location=(
                False if self.is_starting_location else self.is_character_starting_location
            ),
            is_hub=self.is_hub,
            starting_message=self.starting_message,
            lore_nodes=[],
        )


class LocationNodeDraft(BaseModel):
    """Draft location node for the Spatial Engine and World Wizard commit payload."""

    key: str = Field(description="Slug identifier used to wire edges during creation, e.g. 'main_bar'.")
    name: str = Field(description="Display name of the location, e.g. 'The Neon Rust Main Floor'.")
    summary: str = Field(
        description="1-sentence purpose/hook injected when this location is an adjacent exit."
    )
    description: str = Field(
        description="3-5 sentences of rich sensory detail injected when characters are inside this location."
    )
    environmental_tags: list[str] = Field(
        default_factory=list,
        description="Ambient features, interactive props, lighting, or hazards.",
    )
    is_starting_location: bool = Field(default=False)
    is_character_starting_location: bool = Field(default=False)
    is_hub: bool = Field(default=False)
    starting_message: str = Field(
        default="",
        description="Atmospheric Turn 0 opening scene prose if this room serves as campaign entry.",
    )
    lore_nodes: list[LocationLoreNodeDraft] = Field(
        default_factory=list,
        description="User-authored location lore entries preserved across wizard review -> commit.",
    )
    props: list[LocationProp] = Field(
        default_factory=list,
        description="User-authored portable location props preserved across wizard review -> commit.",
    )

    @model_validator(mode="after")
    def _enforce_starting_exclusivity(self) -> "LocationNodeDraft":
        if self.is_starting_location:
            self.is_character_starting_location = False
        return self


class LocationEdgeDraft(BaseModel):
    """Directed or bidirectional connection between two locations."""

    model_config = ConfigDict(
        json_schema_extra=lambda schema: schema.update(
            required=list(schema.get("properties", {}).keys())
        )
    )

    from_key: str = Field(description="Source location slug key.")
    to_key: str = Field(description="Target location slug key.")
    direction_label: str = Field(
        description="How a character traverses this path, e.g. 'Beaded curtain behind the bar'."
    )
    reverse_direction_label: str = Field(
        default="Way back",
        description="Label for returning along this edge.",
    )
    compass_direction: CompassDirection | None = Field(
        default=None,
        description="Compass slot (N, NE, E, SE, S, SW, W, NW) from source to target.",
    )
    distance_meters: int = Field(
        default=DEFAULT_FALLBACK_DISTANCE_METERS,
        ge=1,
        le=MAX_EDGE_DISTANCE_METERS,
        description="Physical separation in meters along this path (10-60 indoor rooms, 80-500 streets/courtyards, 500-5000+ overland).",
    )
    speed_modifier: float = Field(
        default=DEFAULT_EDGE_SPEED_MODIFIER,
        ge=MIN_EDGE_SPEED_MODIFIER,
        le=MAX_EDGE_SPEED_MODIFIER,
        description="Traversal speed multiplier relative to 70 m/min walking (0.05-100.0, e.g. 0.3 swamp, 1.0 walk, 10 vehicle, 25 rail).",
    )
    travel_mode: str | None = Field(
        default=None,
        max_length=MAX_EDGE_TRAVEL_MODE_LENGTH,
        description="Optional short mode label when speed_modifier differs from normal walking (e.g. 'Mag-Lev Rail', 'Flooded Tunnel').",
    )
    obstacles: list[str] = Field(
        default_factory=list,
        description="Up to 6 concise hazard or obstacle keywords along this link (e.g. ['laser grid', 'customs checkpoint']).",
    )
    is_blocked: bool = Field(
        default=False,
        description="Whether this link is currently barred, sealed, or checkpoint-blocked.",
    )
    is_secret: bool = Field(
        default=False,
        description="Whether this link is hidden from players until discovered via search/roll or GM reveal.",
    )
    distance_mode: EdgeDistanceMode = Field(
        default="flexible",
        description="Consistency constraint rule: 'flexible', 'locked', or 'non_euclidean' (magic portals/folded space).",
    )
    is_vertical: bool = Field(
        default=False,
        description="Whether this passage is a vertical transition (hatch, ladder, shaft, elevator) contributing 0 horizontal displacement.",
    )
    bidirectional: bool = Field(default=True)

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_edge_inputs(cls, data: Any) -> Any:
        normalized = resolve_legacy_edge_distance_meters(
            data, fallback=DEFAULT_FALLBACK_DISTANCE_METERS
        )
        return resolve_legacy_edge_flags(normalized)


class WorldWizardSeed(BaseModel):
    """User-provided basic inputs for the 1.2 World Creation Wizard."""

    name: str = Field(..., min_length=1, description="Name of the world or scenario setting.")
    genre_and_tone: str = Field(..., description="Genre, mood, and inspirations.")
    core_premise: str = Field(..., description="Central conflict, atmosphere, or starting hook.")
    initial_hub_concept: str = Field(
        default="",
        description="Description of the starting area where roleplay begins.",
    )
    location_count: int = Field(default=5, ge=3, le=10)


class WorldWizardDraft(BaseModel):
    """AI-expanded world package produced by the World Wizard."""

    name: str
    global_rules: WorldGlobalRules
    locations: list[LocationNodeDraft]
    edges: list[LocationEdgeDraft]
    lore_nodes: list[WorldLoreNodeDraft]


class LocationContainerDraft(BaseModel):
    """User-authored spatial container draft preserved across World Wizard review -> commit."""

    id: str = Field(..., min_length=1)
    parent_container_id: str | None = None
    depth: int = Field(..., ge=1, le=4)
    name: str = Field(..., min_length=1, max_length=160)
    description: str = ""
    environmental_tags: list[str] = Field(default_factory=list)
    ui_x: float | None = None
    ui_y: float | None = None
    ghost_coords: dict[str, GhostCoord] = Field(default_factory=dict)
    icon: str | None = None
    lore_nodes: list[LocationLoreNodeDraft] = Field(default_factory=list)

    @field_validator("ghost_coords", mode="before")
    @classmethod
    def _validate_ghost_coords(cls, v: Any) -> dict[str, dict[str, float]]:
        return coerce_ghost_coords_map(v)

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, v: Any) -> str:
        if not isinstance(v, str) or not v.strip():
            raise ValueError("Container name cannot be empty.")
        return v.strip()

    @model_validator(mode="after")
    def validate_lore_depth(self) -> "LocationContainerDraft":
        if self.depth > 1 and self.lore_nodes:
            raise ValueError(
                f"Lore nodes are strictly forbidden on macro containers (depth={self.depth}). Lore is only allowed on Level 1 containers."
            )
        return self


class LocationNodeCommitDraft(LocationNodeDraft):
    """Draft location node extended with optional user-authored container, portal, and layout metadata on commit."""

    container_id: str | None = None
    is_entry_exit: bool = False
    ui_x: float | None = None
    ui_y: float | None = None
    icon: str | None = None
    anchor_location_id: str | None = None

    @model_validator(mode="after")
    def _normalize_root_portal(self) -> "LocationNodeCommitDraft":
        if not self.container_id:
            self.is_entry_exit = False
        return self


class WorldMapReimagineRequest(BaseModel):
    """User request to re-imagine the spatial map of a world draft or existing world."""

    world_name: str = Field(..., description="Name of the world setting.")
    global_rules: WorldGlobalRules = Field(..., description="Active world rules and tone.")
    map_description: str = Field(
        ...,
        min_length=1,
        description="User's desired vision, thematic focus, or specific spatial layout for the regenerated map.",
    )
    location_count: int = Field(default=5, ge=3, le=10)


class WorldMapDraft(BaseModel):
    """Regenerated spatial topology package."""

    locations: list[LocationNodeDraft]
    edges: list[LocationEdgeDraft]
