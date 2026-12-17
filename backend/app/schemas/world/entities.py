"""Core persisted world topology, lore, prop, container, and edge entities."""

from __future__ import annotations

import json
import math
import re
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.character import (
    ItemFlag,
    ItemInstance,
    VALID_ITEM_FLAGS,
    sanitize_character_markup,
)
from app.schemas.spatial_links import (
    MovementLinkOverride,
    _dedupe_schema_link_overrides,
)
from app.schemas.world.lore_timestamps import (
    MAX_LORE_EVENT_TIMESTAMP_LENGTH,
    normalize_lore_event_timestamp,
)
from app.schemas.world.edges_and_directions import (
    AnyLoreCategory,
    CompassDirection,
    DEFAULT_EDGE_SPEED_MODIFIER,
    DEFAULT_FALLBACK_DISTANCE_METERS,
    EdgeDistanceMode,
    MAX_EDGE_DISTANCE_METERS,
    MAX_EDGE_SPEED_MODIFIER,
    MAX_EDGE_TRAVEL_MODE_LENGTH,
    MIN_EDGE_SPEED_MODIFIER,
    normalize_and_validate_entity_tags,
    normalize_lore_category,
    resolve_legacy_edge_distance_meters,
    resolve_legacy_edge_flags,
)


class WorldGlobalRules(BaseModel):
    """High-level setting rules kept in Zone 1 Static Prefix."""

    genre: str = Field(description="Primary genre and subgenre.")
    tone: str = Field(
        default="Immersive, atmospheric, grounded consequences, sharp dialogue.",
        description="Narrative tone and stylistic atmosphere.",
    )
    setting_overview: str = Field(
        description="2-4 sentence macro overview of the world, power structures, and daily reality."
    )
    tech_or_magic_rules: str = Field(
        default="Actions and physical feats are bounded by the plausible technology, magic, or physical laws of the setting.",
        description="Key constraints so the LLM maintains world consistency.",
    )
    starting_timestamp: str = Field(
        default="2094-11-14 23:15",
        description="Initial world clock timestamp (YYYY-MM-DD HH:MM).",
    )
    describe_on_first_visit: bool = Field(
        default=True,
        description="Default campaign setting: display cosmetic atmospheric description cards on first entry to unvisited locations/containers.",
    )
    auto_spawn_props_on_search_crit: bool = Field(
        default=False,
        description="Default campaign setting: allow Critical Success on /search to materialize a bounded situational prop in empty locations (max once per location).",
    )
    auto_extract_party_routines: bool = Field(
        default=False,
        description="Default campaign setting: opt-in Phase 5 Clerk extraction to draft a cyclical routine when a turn newly forms or converts an NPC-only party without a movement plan.",
    )
    auto_extract_appointments: bool = Field(
        default=False,
        description="Default campaign setting: opt-in Phase 5 Clerk extraction to add, reschedule, or cancel one-time dated appointments agreed in dialogue.",
    )
    remote_comms_enabled: bool = Field(
        default=True,
        description="Default campaign setting: allow @Character: remote comms targeting off-site participants across the world.",
    )
    remote_comms_medium: str = Field(
        default="",
        max_length=60,
        description="Optional setting flavor label for remote comms (e.g. 'Commlink', 'Radio', 'Sending Stone').",
    )

    @field_validator("remote_comms_medium", mode="before")
    @classmethod
    def _normalize_remote_comms_medium(cls, v: Any) -> str:
        if v is None:
            return ""
        cleaned = str(v).translate({ord(ch): " " for ch in "\r\n<>\"`"})
        return " ".join(cleaned.split()).strip()[:60]

    @model_validator(mode="before")
    @classmethod
    def _coerce_rules(cls, data: Any) -> Any:
        if isinstance(data, dict):
            raw_genre = data.get("genre")
            if not raw_genre or not str(raw_genre).strip():
                for alias in ("genre_and_tone", "genre_tone", "genre_setting"):
                    val = data.get(alias)
                    if isinstance(val, str) and val.strip():
                        data["genre"] = val.strip()
                        break
                else:
                    data["genre"] = "Speculative Fiction"
            raw_tone = data.get("tone")
            if not raw_tone or not str(raw_tone).strip():
                for alias in ("mood", "atmosphere", "narrative_tone"):
                    val = data.get(alias)
                    if isinstance(val, str) and val.strip():
                        data["tone"] = val.strip()
                        break
        return data


class GhostCoord(BaseModel):
    """Saved canvas coordinates for an external ghost destination inside a container view."""

    x: float
    y: float

    @model_validator(mode="after")
    def _validate_finite(self) -> GhostCoord:
        if not (math.isfinite(self.x) and math.isfinite(self.y)):
            raise ValueError("Ghost coordinates must be finite numbers.")
        return self


def coerce_ghost_coords_map(raw: Any) -> dict[str, dict[str, float]]:
    """Normalize a raw ghost_coords mapping, keeping only valid finite {x, y} entries."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict[str, float]] = {}
    for k, v in raw.items():
        if not isinstance(k, str):
            continue
        loc_id = k.strip()
        if not loc_id:
            continue
        if isinstance(v, GhostCoord):
            rx, ry = v.x, v.y
        elif isinstance(v, dict):
            rx, ry = v.get("x"), v.get("y")
        else:
            continue
        if (
            isinstance(rx, bool)
            or isinstance(ry, bool)
            or not isinstance(rx, int | float | str)
            or not isinstance(ry, int | float | str)
        ):
            continue
        try:
            fx = float(rx)
            fy = float(ry)
        except (TypeError, ValueError):
            continue
        if math.isfinite(fx) and math.isfinite(fy):
            out[loc_id] = {"x": fx, "y": fy}
    return out


def parse_ghost_coords_json(raw: Any) -> dict[str, GhostCoord]:
    """Parse a JSON string or dict into validated GhostCoord entries."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except Exception:
            return {}
    normalized = coerce_ghost_coords_map(raw)
    return {k: GhostCoord(x=v["x"], y=v["y"]) for k, v in normalized.items()}


def remap_ghost_coords_dict(
    raw: Any,
    id_remap: dict[str, str],
    valid_ids: set[str] | None = None,
) -> dict[str, dict[str, float]]:
    """Remap ghost coordinate location ID keys using `id_remap`, optionally pruning deleted IDs."""
    normalized = coerce_ghost_coords_map(
        json.loads(raw or "{}") if isinstance(raw, str) else raw
    )
    out: dict[str, dict[str, float]] = {}
    for old_id, pt in normalized.items():
        mapped = id_remap.get(old_id, old_id)
        if valid_ids is not None and mapped not in valid_ids:
            continue
        out[mapped] = pt
    return out


class LoreNode(BaseModel):
    """Persisted lore node (world-scoped when both location_id and container_id are None)."""

    id: str
    world_id: str
    location_id: str | None = None
    container_id: str | None = None
    campaign_id: str | None = None
    created_at_turn_id: str | None = None
    origin_lore_id: str | None = None
    is_major_event: bool = False
    event_timestamp: str | None = Field(default=None, max_length=MAX_LORE_EVENT_TIMESTAMP_LENGTH)
    title: str = Field(..., min_length=1, max_length=120)
    category: AnyLoreCategory
    content: str = Field(..., min_length=1, max_length=2000)
    entity_tags: list[str] = Field(..., min_length=1, max_length=20)

    @field_validator("event_timestamp", mode="before")
    @classmethod
    def _validate_event_timestamp(cls, v: Any) -> str | None:
        return normalize_lore_event_timestamp(v)

    @field_validator("title", "content", mode="before")
    @classmethod
    def _validate_text(cls, v: Any) -> str:
        if not isinstance(v, str) or not v.strip():
            raise ValueError("Lore title and content cannot be empty.")
        return v.strip()

    @field_validator("category", mode="before")
    @classmethod
    def _validate_category(cls, v: Any) -> str:
        return normalize_lore_category(v, allow_secret=True, allow_artifact=True, strict=True)

    @field_validator("entity_tags", mode="before")
    @classmethod
    def _validate_tags(cls, v: Any) -> list[str]:
        return normalize_and_validate_entity_tags(v, strict=True)

    @model_validator(mode="after")
    def _enforce_scope_invariants(self) -> LoreNode:
        if self.location_id is None and self.container_id is None and self.category == "secret":
            raise ValueError(
                "Category 'secret' is only allowed on location or container lore entries, not world lore."
            )
        if (self.location_id is not None or self.container_id is not None) and self.category in (
            "artifact",
            "figure",
            "threat",
        ):
            raise ValueError(
                f"Category '{self.category}' is only allowed on world lore entries, not location or container lore."
            )
        if self.location_id is not None and self.container_id is not None:
            raise ValueError("Lore entry cannot be scoped to both a location and a container.")
        if self.category != "history":
            self.event_timestamp = None
            self.is_major_event = False
        if self.container_id is not None:
            self.is_major_event = False
        return self


class WorldMediaItem(BaseModel):
    """Deduplicated media asset attached to a world (images with optional 1:1 linked videos)."""

    id: str
    media_type: Literal["image", "video", "audio"] = "image"
    url: str
    label: str = ""
    mime_type: str = "image/webp"
    byte_size: int = 0
    sort_order: int = 0
    is_public: bool = False
    created_at: str = ""
    video_asset_id: str | None = None
    video_url: str | None = None
    video_mime_type: str | None = None
    video_byte_size: int | None = None


class LocationContainer(BaseModel):
    """Hierarchical spatial container node (Level 1=Building/Dungeon w/ Lore; Levels 2-4=Macro Org)."""

    id: str
    world_id: str = ""
    created_at_turn_id: str | None = None
    parent_container_id: str | None = None
    depth: int = Field(
        ...,
        ge=1,
        le=4,
        description="1=Building/Complex (supports lore), 2=District, 3=City/Region, 4=Planet/Realm",
    )
    name: str = Field(..., min_length=1, max_length=160)
    description: str = ""
    environmental_tags: list[str] = Field(default_factory=list)
    ui_x: float | None = None
    ui_y: float | None = None
    ghost_coords: dict[str, GhostCoord] = Field(default_factory=dict)
    icon: str | None = None
    image_media_id: str | None = None
    image_url: str | None = None
    image_label: str | None = None
    video_url: str | None = None
    video_mime_type: str | None = None
    lore_nodes: list[LoreNode] = Field(
        default_factory=list,
        description="Scoped lore entries (strictly allowed only on depth=1 containers).",
    )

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

    @model_validator(mode="before")
    @classmethod
    def _bind_nested_container_lore(cls, data: Any) -> Any:
        """Bind container_id and world_id to raw nested lore dicts before field validation runs."""
        if isinstance(data, dict) and isinstance(data.get("lore_nodes"), list):
            cont_id = data.get("id")
            w_id = data.get("world_id") or ""
            if cont_id:
                bound: list[Any] = []
                for idx, entry in enumerate(data["lore_nodes"]):
                    if isinstance(entry, dict):
                        patched = dict(entry)
                        patched["container_id"] = patched.get("container_id") or cont_id
                        patched["world_id"] = patched.get("world_id") or w_id
                        patched["location_id"] = None
                        patched["id"] = patched.get("id") or f"new_cont_lore_{idx}"
                        bound.append(patched)
                    elif isinstance(entry, LoreNode):
                        bound.append(
                            entry.model_copy(update={"container_id": cont_id, "location_id": None})
                        )
                    else:
                        bound.append(entry)
                data = {**data, "lore_nodes": bound}
        return data

    @model_validator(mode="after")
    def validate_lore_depth(self) -> LocationContainer:
        if self.depth > 1 and self.lore_nodes:
            raise ValueError(
                f"Lore nodes are strictly forbidden on macro containers (depth={self.depth}). Lore is only allowed on Level 1 containers."
            )
        return self


class LocationProp(BaseModel):
    """Tracked portable prop attached to a Level 0 location (excluded from Codex and RAG)."""

    id: str = Field(
        default="",
        description="Stable unique prop identifier (auto-generated as prop_<hex> when omitted).",
    )
    name: str = Field(..., min_length=1, max_length=160)
    note: str = Field(
        default="",
        max_length=300,
        description="Brief item description, sensory clue, or usage hint.",
    )
    directives: str = Field(
        default="",
        max_length=300,
        description="Authorial NPC handling instructions activated when claimed by an NPC.",
    )
    flags: list[ItemFlag] = Field(default_factory=list)
    lore_id: str | None = Field(
        default=None,
        description="Optional linked World 'artifact' LoreNode ID.",
    )
    is_hidden: bool = Field(
        default=False,
        description="Whether this prop starts concealed until uncovered via /search, discovery roll, or GM reveal.",
    )
    auto_spawned: bool = Field(
        default=False,
        description="True when generated dynamically on a /search Critical Success.",
    )
    unlocks_links: list[MovementLinkOverride] = Field(
        default_factory=list,
        max_length=32,
        description="Directed or bidirectional blocked links unlocked when claimed and held.",
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_raw_prop(cls, data: Any) -> Any:
        if isinstance(data, cls):
            return data
        if isinstance(data, dict):
            raw_name = sanitize_character_markup(str(data.get("name") or "").strip(), single_line=True)
            clean_name = re.sub(r"\s+", " ", raw_name).strip()[:160]
            raw_note = sanitize_character_markup(str(data.get("note") or "").strip(), single_line=True)
            clean_note = re.sub(r"\s+", " ", raw_note).strip()[:300]
            raw_directives = sanitize_character_markup(str(data.get("directives") or "").strip(), single_line=True)
            clean_directives = re.sub(r"\s+", " ", raw_directives).strip()[:300]
            raw_id = str(data.get("id") or "").strip()
            raw_lore = str(data.get("lore_id") or "").strip() or None
            raw_flags_val = data.get("flags")
            raw_flags = raw_flags_val if isinstance(raw_flags_val, list) else []
            dedup_flags: list[str] = []
            for flag in raw_flags:
                if isinstance(flag, str):
                    fc = flag.strip().lower()
                    if fc in VALID_ITEM_FLAGS and fc not in dedup_flags:
                        dedup_flags.append(fc)
            raw_links = data.get("unlocks_links")
            return {
                **data,
                "id": raw_id,
                "name": clean_name,
                "note": clean_note,
                "directives": clean_directives,
                "flags": dedup_flags,
                "lore_id": raw_lore,
                "is_hidden": bool(data.get("is_hidden", False)),
                "auto_spawned": bool(data.get("auto_spawned", False)),
                "unlocks_links": raw_links if isinstance(raw_links, list) else [],
            }
        return data

    @model_validator(mode="after")
    def _normalize_prop_invariants(self) -> LocationProp:
        if not self.id or not self.id.strip():
            self.id = f"prop_{uuid.uuid4().hex[:10]}"
        self.lore_id = (self.lore_id or "").strip() or None
        self.unlocks_links = _dedupe_schema_link_overrides(self.unlocks_links)[:32]
        dedup: list[ItemFlag] = []
        for f in self.flags:
            if f in VALID_ITEM_FLAGS and f not in dedup:
                dedup.append(f)
        if self.lore_id and "artifact" not in dedup:
            dedup.append("artifact")
        elif not self.lore_id and "artifact" in dedup:
            dedup = [f for f in dedup if f != "artifact"]
        self.flags = dedup
        return self

    def to_item_instance(self) -> ItemInstance:
        """Losslessly convert this tracked location prop into a character/persona inventory ItemInstance."""
        return ItemInstance(
            id=self.id,
            name=self.name,
            note=self.note,
            directives=self.directives,
            flags=list(self.flags),
            lore_id=self.lore_id,
            unlocks_links=[ov.model_copy() for ov in self.unlocks_links],
        )


class LocationNode(BaseModel):
    """Persisted spatial graph node."""

    id: str
    world_id: str = ""
    created_at_turn_id: str | None = None
    superseded_at_turn_id: str | None = None
    container_id: str | None = None
    is_entry_exit: bool = False
    name: str
    summary: str
    description: str
    environmental_tags: list[str] = Field(default_factory=list)
    is_starting_location: bool = False
    is_character_starting_location: bool = False
    starting_message: str = Field(
        default="",
        description="Atmospheric Turn 0 opening scene prose if this room serves as campaign entry.",
    )
    ui_x: float | None = None
    ui_y: float | None = None
    icon: str | None = None
    anchor_location_id: str | None = None
    image_media_id: str | None = None
    image_url: str | None = None
    image_label: str | None = None
    video_url: str | None = None
    video_mime_type: str | None = None
    is_visited: bool = False
    lore_nodes: list[LoreNode] = Field(default_factory=list)
    props: list[LocationProp] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _bind_nested_location_lore(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("lore_nodes"), list):
            loc_id = data.get("id")
            w_id = data.get("world_id") or ""
            if loc_id:
                bound: list[Any] = []
                for idx, entry in enumerate(data["lore_nodes"]):
                    if isinstance(entry, dict):
                        patched = dict(entry)
                        patched["location_id"] = patched.get("location_id") or loc_id
                        patched["container_id"] = None
                        patched["world_id"] = patched.get("world_id") or w_id
                        patched["id"] = patched.get("id") or f"new_loc_lore_{idx}"
                        bound.append(patched)
                    elif isinstance(entry, LoreNode):
                        bound.append(
                            entry.model_copy(update={"location_id": loc_id, "container_id": None})
                        )
                    else:
                        bound.append(entry)
                data = {**data, "lore_nodes": bound}
        return data

    @model_validator(mode="after")
    def _enforce_starting_exclusivity(self) -> LocationNode:
        if self.is_starting_location:
            self.is_character_starting_location = False
        return self


class LocationEdge(BaseModel):
    """Persisted spatial graph edge."""

    id: str
    world_id: str
    from_location_id: str
    to_location_id: str
    direction_label: str
    compass_direction: CompassDirection | None = None
    distance_meters: int = Field(
        default=DEFAULT_FALLBACK_DISTANCE_METERS,
        ge=1,
        le=MAX_EDGE_DISTANCE_METERS,
    )
    speed_modifier: float = Field(
        default=DEFAULT_EDGE_SPEED_MODIFIER,
        ge=MIN_EDGE_SPEED_MODIFIER,
        le=MAX_EDGE_SPEED_MODIFIER,
    )
    travel_mode: str | None = Field(
        default=None,
        max_length=MAX_EDGE_TRAVEL_MODE_LENGTH,
    )
    obstacles: list[str] = Field(default_factory=list)
    is_blocked: bool = False
    is_secret: bool = False
    distance_mode: EdgeDistanceMode = "flexible"
    is_vertical: bool = False
    created_at_turn_id: str | None = None
    superseded_at_turn_id: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_edge_inputs(cls, data: Any) -> Any:
        normalized = resolve_legacy_edge_distance_meters(
            data, fallback=DEFAULT_FALLBACK_DISTANCE_METERS
        )
        return resolve_legacy_edge_flags(normalized)


class NeighborLocationView(BaseModel):
    """1-hop spatial neighbor resolved for the active location."""

    edge_id: str
    direction_label: str
    compass_direction: CompassDirection | None = None
    distance_meters: int = Field(ge=1, le=MAX_EDGE_DISTANCE_METERS)
    speed_modifier: float = Field(
        default=DEFAULT_EDGE_SPEED_MODIFIER,
        ge=MIN_EDGE_SPEED_MODIFIER,
        le=MAX_EDGE_SPEED_MODIFIER,
    )
    travel_mode: str | None = Field(
        default=None,
        max_length=MAX_EDGE_TRAVEL_MODE_LENGTH,
    )
    obstacles: list[str] = Field(default_factory=list)
    is_blocked: bool = False
    is_secret: bool = False
    distance_mode: EdgeDistanceMode = "flexible"
    is_vertical: bool = False
    destination: LocationNode

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_edge_inputs(cls, data: Any) -> Any:
        normalized = resolve_legacy_edge_distance_meters(
            data, fallback=DEFAULT_FALLBACK_DISTANCE_METERS
        )
        return resolve_legacy_edge_flags(normalized)
